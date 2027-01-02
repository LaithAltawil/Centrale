import { lazy, Suspense, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { api } from "../api/client";
import { confirmDialog } from "../api/desktop";
import type { AppState, Issue, Kind, Preview } from "../api/types";
// Stylesheet order matters: library.css, then style.css, then component CSS.
import Catalog from "../features/library/Catalog";
import "../styles/style.css";
import { ErrorState } from "../ui/States";
import { useChat } from "../features/chat/useChat";
import Home from "../features/composer/Home";
import { useComposer } from "../features/composer/useComposer";
import { issueObjective, rememberIssue } from "../features/composer/issue";
import { defaults } from "../features/library/defaults";
import type { StrengthDrafts } from "../features/strengths/Strengths";
import ProviderPanel from "../features/providers/ProviderPanel";
import { UpdateNotice, UpdateSettings } from "../features/updates/Updates";
import type { Start } from "../features/setup/start";
import { remember, remembered } from "../features/setup/storage";
import SessionList from "../features/sessions/SessionList";
import ErrorBoundary from "./ErrorBoundary";
import Navigation, { SubNavigation } from "./Navigation";
import { labels, type Page } from "./pages";
import { useBackend } from "./useBackend";
import { useTheme } from "./useTheme";

const Chat = lazy(() => import("../features/chat/Chat"));
const Inspector = lazy(() => import("../features/inspector/Inspector"));
const Projects = lazy(() => import("../features/projects/Projects"));
const Usage = lazy(() => import("../features/usage/Usage"));
const Repository = lazy(() => import("../features/repository/Repository"));
const Setup = lazy(() => import("../features/setup/Setup"));
const Guide = lazy(() => import("../features/setup/Guide"));
const Strengths = lazy(() => import("../features/strengths/Strengths"));

export default function App() {
  const { theme, toggle } = useTheme();
  const backend = useBackend();
  const { state, offline, reload, id, offset, setOffset, liveTraces } = backend;
  const draft = useComposer(state);
  // Unsaved strength edits survive moving between pages.
  const [strengthDrafts, setStrengthDrafts] = useState<StrengthDrafts>({});
  const [page, go] = useState<Page>("command");
  const [error, fail] = useState("");
  const [busy, pending] = useState(false);
  // Decided once, so that adding a project during setup does not end it.
  const [setup, setSetup] = useState<boolean>();
  if (state && setup === undefined)
    setSetup(
      !state.runs.length && !state.projects.length && !remembered("setup-done"),
    );
  const [filter, setFilter] = useState({ query: "", status: "" });

  // The chat to return to, and the chat being shown as a full run.
  const [lastChat, setLastChat] = useState("");
  const [asRun, setAsRun] = useState("");
  if (page === "chat" && id !== lastChat) setLastChat(id);
  const chat = useChat(state, backend, page === "chat");

  function openChat(runId: string) {
    setLastChat(runId);
    navigate("chat", runId);
  }

  function navigate(p: Page, runId = p === "chat" ? lastChat : "") {
    setAsRun("");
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
        return false;
      }
      backend.setState(data);
      draft.openProject(key, selected);
      navigate("command");
      return true;
    } catch (e) {
      fail(String(e));
      return false;
    }
  }

  async function startFromIssue(issue: Issue, projectId: string) {
    if (
      draft.objective.trim() &&
      !(await confirmDialog(
        "Replace your objective with this issue?",
        "Use issue",
      ))
    )
      return;
    if (!(await loadProject(projectId))) return;
    draft.write(issueObjective(issue));
    draft.setIssue({ number: issue.number, url: issue.url });
  }

  /** Prepares a run on Home. The user still reviews the plan and starts it. */
  async function begin(start: Start) {
    if (
      draft.objective.trim() &&
      !(await confirmDialog("Replace your current draft?", "New run"))
    )
      return;
    const key =
      start.project ??
      (draft.project ||
        (state?.projects.length === 1 ? state.projects[0].id : ""));
    if (key && !(await loadProject(key))) return;
    draft.chooseSize(start.size);
    draft.write(start.objective);
    draft.setAllowWrite(!!start.write);
    navigate("command");
  }

  function finishSetup(start?: Start) {
    remember("setup-done");
    setSetup(false);
    fail("");
    if (start) void begin(start);
    else navigate("guide");
  }

  async function post(url: string, body?: unknown) {
    pending(true);
    fail("");
    try {
      const result = await api<{ id?: string } | null>(url, "POST", body);
      if (url === "runs" && result && typeof result.id === "string") {
        rememberIssue(result.id, draft.issue, draft.objective);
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
      if (lastChat === runId) setLastChat("");
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  const run = id && state?.selected?.id === id ? state.selected : undefined;
  // A chat opened from any list is shown as a conversation.
  if (page === "sessions" && run?.chat && asRun !== run.id) {
    setOffset(0);
    go("chat");
  }
  /** The saved name of the agent or team behind a run. */
  const targetName = (id: string) =>
    id === "custom-dag"
      ? "Workflow"
      : String(
          [...(state?.teams ?? []), ...(state?.agents ?? [])].find(
            (x) => x.id === id,
          )?.name ?? id,
        );
  const sessions = (limit?: number) => (
    <SessionList
      targetName={targetName}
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

  if (state && setup)
    return (
      <Suspense fallback={null}>
        <Setup
          state={state}
          busy={busy}
          error={offline || error}
          post={post}
          reload={reload}
          onDone={finishSetup}
        />
      </Suspense>
    );

  return (
    <>
      <Navigation
        page={page}
        navigate={navigate}
        providers={state?.providers ?? []}
        status={offline ? "Disconnected" : state ? "Connected" : "Connecting…"}
        offline={!!offline}
        theme={theme}
        toggleTheme={toggle}
        refresh={reload}
      />
      <main>
        <section className={page === "chat" ? "stack chat-page" : "stack"}>
          <SubNavigation page={page} navigate={navigate} />
          <ErrorState message={offline || error} />
          <UpdateNotice />
          <ErrorBoundary>
            {!state && !offline && <p role="status">Starting Centrale…</p>}
            {state && (
              <>
                {page !== "command" &&
                  page !== "chat" &&
                  page !== "projects" &&
                  page !== "roles" &&
                  !run && <h1>{labels[page]}</h1>}
                {page === "strengths" && (
                  <Suspense fallback="Loading…">
                    <Strengths
                      state={state}
                      drafts={strengthDrafts}
                      setDrafts={setStrengthDrafts}
                      reload={reload}
                    />
                  </Suspense>
                )}
                {page === "projects" && (
                  <Suspense fallback="Loading projects…">
                    <Projects
                      state={state}
                      reload={reload}
                      start={(key) => void loadProject(key)}
                    />
                  </Suspense>
                )}
                {page === "repository" && (
                  <Suspense fallback="Loading…">
                    <Repository
                      projects={state.projects}
                      onStartFromIssue={(issue, projectId) =>
                        void startFromIssue(issue, projectId)
                      }
                      onOpenRun={(runId) => navigate("sessions", runId)}
                    />
                  </Suspense>
                )}
                {page === "chat" && (
                  <Suspense fallback="Loading chat…">
                    <Chat
                      state={state}
                      chat={chat}
                      id={id}
                      run={run}
                      liveTraces={liveTraces[id] ?? []}
                      onOpen={openChat}
                      onOpenAsRun={() => {
                        navigate("sessions", id);
                        setAsRun(id);
                      }}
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
                    <Suspense fallback="Opening run…">
                      {run.chat && (
                        <div>
                          <button type="button" onClick={() => openChat(id)}>
                            <ArrowLeft /> Back to chat
                          </button>
                        </div>
                      )}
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
                        targetName={targetName}
                        project={state.projects.find(
                          (p) => p.id === run.project,
                        )}
                      />
                    </Suspense>
                  ) : (
                    sessions()
                  ))}
                {page === "guide" && (
                  <Suspense fallback="Loading…">
                    <Guide
                      state={state}
                      navigate={navigate}
                      begin={(start) => void begin(start)}
                      openSetup={() => {
                        fail("");
                        setSetup(true);
                      }}
                    />
                  </Suspense>
                )}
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
                  <>
                    <ProviderPanel
                      providers={state.providers}
                      busy={busy}
                      post={post}
                    />
                    <UpdateSettings />
                  </>
                )}
              </>
            )}
          </ErrorBoundary>
        </section>
      </main>
    </>
  );
}
