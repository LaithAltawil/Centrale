import { lazy, Suspense, useState } from "react";
import { ChevronRight, Moon, RefreshCw, Sun } from "lucide-react";
import { api } from "../api/client";
import { confirmDialog } from "../api/desktop";
import type { AppState, Kind, Preview } from "../api/types";
// Stylesheet order matters: library.css, then style.css, then component CSS.
import Catalog from "../features/library/Catalog";
import "../styles/style.css";
import { ErrorState } from "../ui/States";
import Home from "../features/composer/Home";
import { useComposer } from "../features/composer/useComposer";
import { defaults } from "../features/library/defaults";
import ProviderPanel from "../features/providers/ProviderPanel";
import SessionList from "../features/sessions/SessionList";
import ErrorBoundary from "./ErrorBoundary";
import Navigation from "./Navigation";
import type { Page } from "./pages";
import { useBackend } from "./useBackend";
import { useTheme } from "./useTheme";

const Inspector = lazy(() => import("../features/inspector/Inspector"));
const Projects = lazy(() => import("../features/projects/Projects"));
const Usage = lazy(() => import("../features/usage/Usage"));

export default function App() {
  const { theme, toggle } = useTheme();
  const backend = useBackend();
  const { state, offline, reload, id, offset, setOffset, liveTraces } = backend;
  const draft = useComposer(state);
  const [page, go] = useState<Page>("command");
  const [error, fail] = useState("");
  const [busy, pending] = useState(false);
  const [filter, setFilter] = useState({ query: "", status: "" });

  function navigate(p: Page, runId = "") {
    if (p !== "sessions") setOffset(0);
    go(p);
    backend.choose(runId);
    fail("");
    window.scrollTo(0, 0);
  }

  async function loadProject(key: string) {
    try {
      const data = await api<AppState>("state?compact=true");
      const selected = data.projects.find((p) => p.id === key);
      if (key && !selected) {
        fail("Project no longer exists");
        return;
      }
      backend.setState(data);
      draft.openProject(key, selected);
      navigate("command");
    } catch (e) {
      fail(String(e));
    }
  }

  async function post(url: string, body?: unknown) {
    pending(true);
    fail("");
    try {
      const result = await api<{ id?: string } | null>(url, "POST", body);
      if (url === "runs" && result && typeof result.id === "string") {
        draft.reset();
        navigate("sessions", result.id);
      }
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  function preview() {
    const requested = draft.revision.current;
    pending(true);
    fail("");
    void api<Preview>("preview", "POST", draft.buildRunPayload())
      .then((result) => {
        if (draft.revision.current === requested) draft.setPreview(result);
      })
      .catch((err) => fail(String(err)))
      .finally(() => pending(false));
  }

  async function launch() {
    const current = draft.preview;
    if (!current) return;
    const ok = await confirmDialog(
      "Share this objective, applicable instructions and workspace context with the selected CLI providers? They may send data to remote services.",
      "Launch run",
    );
    if (!ok) return;
    const payload = {
      ...draft.buildRunPayload(),
      approved: true,
      preview_id: current.preview_id,
    };
    draft.invalidatePreview();
    await post("runs", payload);
  }

  async function deleteRun(runId: string) {
    pending(true);
    fail("");
    try {
      await api(`runs/${encodeURIComponent(runId)}`, "DELETE");
      backend.dropTraces(runId);
      if (id === runId) backend.choose("");
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  const run = id && state?.selected?.id === id ? state.selected : undefined;
  const sessions = (limit?: number) => (
    <SessionList
      runs={state?.runs ?? []}
      limit={limit}
      busy={busy}
      offset={offset}
      setOffset={setOffset}
      filter={filter}
      setFilter={setFilter}
      onOpen={(runId) => navigate("sessions", runId)}
      onViewAll={() => navigate("sessions")}
      onDelete={deleteRun}
    />
  );

  return (
    <>
      <Navigation page={page} navigate={navigate} />
      <main>
        <header>
          <span>Workspace</span>
          <ChevronRight />
          <b className="capitalize">{page}</b>
          <span className="ml-auto">
            {offline ? "Disconnected" : state ? "Local server" : "Connecting…"}
          </span>
          <button
            type="button"
            title={
              theme === "light"
                ? "Switch to dark theme"
                : "Switch to light theme"
            }
            aria-label="Toggle theme"
            data-testid="theme-toggle"
            onClick={toggle}
          >
            {theme === "light" ? <Moon /> : <Sun />}
          </button>
          <button type="button" title="Refresh" onClick={reload}>
            <RefreshCw />
          </button>
        </header>
        <section className="stack">
          <ErrorState message={offline || error} />
          <ErrorBoundary>
            {state && (
              <>
                {page !== "command" &&
                  page !== "projects" &&
                  page !== "roles" && (
                    <h1 className="capitalize">
                      {run ? "Session details" : page}
                    </h1>
                  )}
                {page === "projects" && (
                  <Suspense fallback="Loading projects...">
                    <Projects
                      state={state}
                      reload={reload}
                      start={(key) => void loadProject(key)}
                    />
                  </Suspense>
                )}
                {page === "command" && (
                  <>
                    <Home
                      state={state}
                      draft={draft}
                      busy={busy}
                      reload={reload}
                      navigate={navigate}
                      loadProject={loadProject}
                      onPreview={preview}
                      onLaunch={() => void launch()}
                    />
                    {sessions(5)}
                  </>
                )}
                {page === "sessions" &&
                  (run ? (
                    <Suspense fallback="Opening session...">
                      <Inspector
                        key={id}
                        run={run}
                        busy={busy}
                        liveTraces={liveTraces[id] ?? []}
                        act={(action, body) =>
                          post("runs/" + id + "/" + action, body)
                        }
                        onDelete={deleteRun}
                        onRefresh={reload}
                      />
                    </Suspense>
                  ) : (
                    sessions()
                  ))}
                {page === "usage" && (
                  <Suspense fallback="Loading…">
                    <Usage
                      projects={state.projects}
                      providers={state.providers}
                    />
                  </Suspense>
                )}
                {page in defaults && (
                  <Catalog
                    key={page}
                    kind={page as Kind}
                    state={state}
                    reload={reload}
                  />
                )}
                {page === "providers" && (
                  <ProviderPanel
                    providers={state.providers}
                    busy={busy}
                    post={post}
                  />
                )}
              </>
            )}
          </ErrorBoundary>
        </section>
      </main>
    </>
  );
}
