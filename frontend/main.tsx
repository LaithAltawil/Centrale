import { useState, useEffect, useCallback, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  MessageSquare,
  History,
  Cpu,
  Users,
  UserRound,
  Cable,
  BookOpen,
  Layers,
  Blocks,
  ChartColumn,
  ArrowUpRight,
  RefreshCw,
  Folder,
  ChevronRight,
} from "lucide-react";
const Inspector = lazy(() => import("./Inspector"));
import { lazy, Suspense } from "react";
const Projects = lazy(() => import("./Projects"));
const TeamAdvisor = lazy(() => import("./TeamAdvisor"));
const Usage = lazy(() => import("./Usage"));
import {
  api,
  Catalog,
  defaults,
  type Registry,
  type Kind,
  type Entry,
} from "./registry";
import "./style.css";
import ProviderPanel, { providerName } from "./ProviderPanel";

export type Task = {
  id: string;
  deps: string[];
  profile: string;
  provider: string;
  status: string;
  text?: string;
  error?: string;
  tokens?: number;
  source?: string;
  manifest?: { id: string; version: string; mode: string }[];
};
export type Run = {
  id: string;
  objective: string;
  target: string;
  status: string;
  workspace: string;
  result: string;
  created: string;
  tasks: Task[];
};
type State = Registry & {
  projects: Entry[];
  policies: Entry[];
  runs: Run[];
  selected?: Run;
};
type Preview = {
  preview_id: string;
  revision: string;
  budget: number;
  tasks: {
    id: string;
    profile: string;
    provider: string;
    model: string;
    prompt: string;
    manifest: { id: string; version: number; mode: string }[];
  }[];
};
export type Log = {
  task: string;
  status: string;
  data: unknown;
  created: string;
};
const pages = {
  command: MessageSquare,
  projects: Folder,
  sessions: History,
  usage: ChartColumn,
  agents: UserRound,
  teams: Users,
  skills: Blocks,
  roles: Layers,
  models: Cpu,
  knowledge: BookOpen,
  providers: Cable,
};
type Page = keyof typeof pages;
const badge = (status: string) => (
  <span className={"pill " + status}>{status}</span>
);
const stamp = (date: string) => new Date(date).toLocaleString();

function App() {
  const [preview, setPreview] = useState<Preview | null>(null);
  const revision = useRef(0);
  function invalidatePreview() {
    revision.current += 1;
    setPreview(null);
  }
  const [page, go] = useState<Page>("command"),
    [state, set] = useState<State>(),
    [error, fail] = useState(""),
    [offline, disconnect] = useState(""),
    [busy, pending] = useState(false),
    [id, choose] = useState(""),
    [objective, write] = useState(""),
    [workspace, path] = useState(""),
    [context, attach] = useState<{ skills: string[]; knowledge: string[] }>({
      skills: [],
      knowledge: [],
    }),
    [target, assign] = useState("");
  const [project, setProject] = useState("");
  const currentProject = state?.projects.find((x) => x.id === project);
  function agentAllowed(id: string) {
    const agent = state?.agents.find((a) => a.id === id);
    if (!agent?.enabled) return false;
    if (!currentProject) return true;
    const ids = currentProject.agents as string[],
      roles = currentProject.roles as string[];
    return (
      (!ids.length || ids.includes(id)) &&
      (!roles.length || roles.includes(String(agent.role)))
    );
  }
  function allowed(item: Entry) {
    if (!item.enabled) return false;
    if (!Array.isArray(item.members)) return agentAllowed(item.id);
    return (
      item.members.every(agentAllowed) &&
      (!item.reviewer || agentAllowed(String(item.reviewer)))
    );
  }
  async function loadProject(key: string) {
    const data: State = await api("state?compact=true");
    const selected = data.projects.find((p) => p.id === key);
    if (key && !selected) {
      fail("Project no longer exists");
      return;
    }
    invalidatePreview();
    set(data);
    setProject(key);
    path(String(selected?.workspace ?? ""));
    assign("");
    write(String(selected?.objective ?? ""));
    attach({ skills: [], knowledge: [] });
    navigate("command");
  }
  const [offset, setOffset] = useState(0);
  const latest = useRef(0);
  const reload = useCallback(() => {
    const ticket = ++latest.current;
    api(
      "state?compact=true&offset=" +
        offset +
        "&selected=" +
        encodeURIComponent(id),
    )
      .then((s) => {
        if (ticket !== latest.current) return;
        set(s);
        disconnect("");
      })
      .catch((e) => disconnect(String(e)));
  }, [id, offset]);
  useEffect(() => {
    let socket: WebSocket,
      closed = false,
      timer: number;
    function connect() {
      socket = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/ws",
      );
      socket.onmessage = () => {
        clearTimeout(timer);
        timer = window.setTimeout(reload, 90);
      };
      socket.onopen = reload;
      socket.onclose = () => {
        if (!closed) timer = window.setTimeout(connect, 4000);
      };
    }
    connect();

    return () => {
      closed = true;
      socket.close();
      clearTimeout(timer);
    };
  }, [reload]);
  function navigate(p: Page, run = "") {
    if (p !== "sessions") setOffset(0);
    go(p);
    choose(run);
    fail("");
    window.scrollTo(0, 0);
  }
  async function post(url: string, body?: unknown) {
    pending(true);
    fail("");
    try {
      const result = await api(url, "POST", body);
      if (url === "runs") {
        write("");
        attach({ skills: [], knowledge: [] });
        navigate("sessions", result.id);
      }
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }
  const runs = state
    ? [...state.runs].sort((a, b) => b.created.localeCompare(a.created))
    : [];
  const run = id && state?.selected?.id === id ? state.selected : undefined;
  const list = (limit?: number) => (
    <article>
      <div className="flex items-center justify-between">
        <h2>{limit ? "Recent sessions" : "All sessions"}</h2>
        {limit && (
          <button onClick={() => navigate("sessions")}>
            View all
            <ChevronRight />
          </button>
        )}
      </div>
      {!limit && (offset > 0 || runs.length === 50) && (
        <div className="toolbar">
          <button disabled={!offset} onClick={() => setOffset(offset - 50)}>
            Newer
          </button>
          <span>Page {1 + offset / 50}</span>
          <button
            disabled={runs.length < 50}
            onClick={() => setOffset(offset + 50)}
          >
            Older
          </button>
        </div>
      )}
      {!runs.length && (
        <p>
          {offset
            ? "No older sessions."
            : "Your first session will appear here."}
        </p>
      )}
      {runs.slice(0, limit).map((r) => (
        <button
          className="row"
          key={r.id}
          onClick={() => navigate("sessions", r.id)}
        >
          <span className="truncate text-left flex-1">{r.objective}</span>
          {badge(r.status)}
          <small>
            {r.target} · {stamp(r.created)}
          </small>
          <ChevronRight />
        </button>
      ))}
    </article>
  );
  return (
    <>
      <aside>
        <div className="brand">
          <img src="/centrale.png" alt="" width="36" height="36" />
          Centrale
        </div>
        {Object.entries(pages).map(([key, Icon]) => (
          <div key={key}>
            {key === "agents" && <small>Configuration</small>}
            <button
              className={page === key ? "active" : ""}
              onClick={() => navigate(key as Page)}
            >
              <Icon />
              {key}
            </button>
          </div>
        ))}
      </aside>
      <main>
        <header>
          <span>Workspace</span>
          <ChevronRight />
          <b className="capitalize">{page}</b>
          <span className="ml-auto">
            {offline ? "Disconnected" : state ? "Local server" : "Connecting…"}
          </span>
          <button title="Refresh" onClick={reload}>
            <RefreshCw />
          </button>
        </header>
        <section className="stack">
          {(offline || error) && <p role="alert">{offline || error}</p>}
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
                    start={(key) =>
                      void loadProject(key).catch((e) => fail(String(e)))
                    }
                  />
                </Suspense>
              )}
              {page === "command" && (
                <>
                  <div className="project-bar">
                    <Folder />
                    <select
                      aria-label="Active project"
                      value={project}
                      onChange={(e) => {
                        if (
                          !objective ||
                          confirm("Switch projects and replace this draft?")
                        )
                          void loadProject(e.target.value).catch((e) =>
                            fail(String(e)),
                          );
                      }}
                    >
                      <option value="">Quick session</option>
                      {state.projects.map((p) => (
                        <option value={p.id} key={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                    <button onClick={() => navigate("projects")}>
                      {project ? "Manage projects" : "Set up a project"}
                    </button>
                  </div>
                  <div className="hero">
                    <img src="/centrale.png" alt="" width="36" height="36" />
                    <h1>What should we work on?</h1>
                    <p>Choose a specialist or bring a team together.</p>
                  </div>
                  <div className="starters">
                    {[
                      [
                        "architecture",
                        "Review architecture",
                        "Trace the main execution path. Identify the most consequential design tradeoff and recommend one improvement.",
                      ],
                      [
                        "quality",
                        "Find test gaps",
                        "Identify the most important missing test. Include the scenario, expected behavior and verification steps.",
                      ],
                      [
                        "product",
                        "Explore a feature",
                        "Turn this idea into a short feature brief with acceptance criteria and unresolved questions. ",
                      ],
                    ]
                      .filter(([key]) =>
                        state.teams.some((t) => t.id === key && allowed(t)),
                      )
                      .map(([key, label, prompt]) => (
                        <button
                          key={key}
                          className={target === key ? "selected" : ""}
                          onClick={() => {
                            invalidatePreview();
                            assign(key);
                            if (!objective.trim()) write(prompt);
                            document.querySelector("textarea")?.focus();
                          }}
                        >
                          {label}
                        </button>
                      ))}
                  </div>
                  <form
                    className="composer"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const payload = {
                        objective: objective.trim(),
                        workspace: workspace.trim(),
                        project,
                        target,
                        ...context,
                      };
                      if (!preview) {
                        const requested = revision.current;
                        pending(true);
                        fail("");
                        void api("preview", "POST", payload)
                          .then((result: Preview) => {
                            if (revision.current === requested)
                              setPreview(result);
                          })
                          .catch((err) => fail(String(err)))
                          .finally(() => pending(false));
                        return;
                      }
                    }}
                  >
                    <textarea
                      aria-label="Objective"
                      required
                      placeholder="Describe your objective…"
                      value={objective}
                      onChange={(e) => {
                        invalidatePreview();
                        write(e.target.value);
                      }}
                    />
                    <Suspense fallback={null}>
                      <TeamAdvisor
                        state={state}
                        key={project + objective}
                        objective={objective}
                        project={project}
                        accept={(key) => {
                          invalidatePreview();
                          reload();
                          assign(key);
                        }}
                      />
                    </Suspense>
                    <details>
                      <summary>
                        Attach skills and knowledge (
                        {context.skills.length + context.knowledge.length})
                      </summary>
                      {(["skills", "knowledge"] as const).map((k) => (
                        <fieldset key={k} className="py-2">
                          <legend className="capitalize">{k}</legend>
                          <div className="flex flex-wrap gap-2">
                            {state[k].map((item) => (
                              <button
                                type="button"
                                key={item.id}
                                className={
                                  context[k].includes(item.id) ? "selected" : ""
                                }
                                aria-pressed={context[k].includes(item.id)}
                                onClick={() => {
                                  invalidatePreview();
                                  attach({
                                    ...context,
                                    [k]: context[k].includes(item.id)
                                      ? context[k].filter((x) => x !== item.id)
                                      : [...context[k], item.id],
                                  });
                                }}
                              >
                                {item.name}
                              </button>
                            ))}
                            {!state[k].length && <small>No entries</small>}
                          </div>
                        </fieldset>
                      ))}
                    </details>
                    <div className="toolbar">
                      <Folder />
                      <input
                        aria-label="Workspace"
                        readOnly={!!currentProject?.workspace}
                        className="flex-1"
                        placeholder="Absolute Git repository path (optional)"
                        value={workspace}
                        onChange={(e) => {
                          invalidatePreview();
                          path(e.target.value);
                        }}
                      />
                    </div>
                    <div className="toolbar">
                      <select
                        aria-label="Target"
                        required
                        value={target}
                        onChange={(e) => {
                          invalidatePreview();
                          assign(e.target.value);
                        }}
                      >
                        <option value="">Select agent or team</option>
                        {(["agents", "teams"] as const).map((k) => (
                          <optgroup key={k} label={k}>
                            {state[k].filter(allowed).map((x) => (
                              <option key={x.id} value={x.id}>
                                {x.name}
                              </option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                      {!preview && (
                        <button
                          className="primary ml-auto"
                          disabled={busy || !objective.trim() || !target}
                        >
                          Preview run
                          <ArrowUpRight />
                        </button>
                      )}
                    </div>
                    <small>
                      Use trusted, nonsensitive repositories only. Native CLIs
                      may read outside the checkout.
                    </small>
                    {preview && (
                      <article>
                        <h2>Run preview</h2>
                        <p>Token budget · {preview.budget}</p>
                        {preview.tasks.map((task) => (
                          <details key={task.id}>
                            <summary>
                              {task.profile} · {task.provider} ·{" "}
                              {task.model || "CLI default"}
                            </summary>
                            <p>Effective skills</p>
                            {task.manifest.length ? (
                              <ul>
                                {task.manifest.map((skill) => (
                                  <li key={skill.id}>
                                    {skill.id} · v{skill.version} · {skill.mode}
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <small>No skills</small>
                            )}
                            <details>
                              <summary>
                                Instructions before dependency results
                              </summary>
                              <pre>{task.prompt}</pre>
                            </details>
                          </details>
                        ))}
                        <button
                          type="button"
                          className="primary"
                          disabled={busy}
                          onClick={() => {
                            if (
                              confirm(
                                "Share this objective, applicable instructions and workspace context with the selected CLI providers? They may send data to remote services.",
                              )
                            ) {
                              invalidatePreview();
                              void post("runs", {
                                objective: objective.trim(),
                                workspace: workspace.trim(),
                                project,
                                target,
                                ...context,
                                approved: true,
                                preview_id: preview.preview_id,
                              });
                            }
                          }}
                        >
                          Launch run <ArrowUpRight />
                        </button>
                      </article>
                    )}
                  </form>
                  <div className="flex justify-center flex-wrap gap-2">
                    {state.providers.map((p) => (
                      <button key={p.id} onClick={() => navigate("providers")}>
                        <i className={p.available ? "ready" : ""} />
                        {providerName(p.id)}
                      </button>
                    ))}
                  </div>
                  {list(5)}
                </>
              )}
              {page === "sessions" &&
                (run ? (
                  <Suspense fallback="Opening session...">
                    <Inspector
                      key={id}
                      run={run}
                      busy={busy}
                      act={(action) => post("runs/" + id + "/" + action)}
                    />
                  </Suspense>
                ) : (
                  list()
                ))}
              {page === "usage" && (
                <Suspense fallback="Loading…">
                  <p>Latest {runs.length} sessions - up to 50</p>
                  <Usage runs={runs} />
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
        </section>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
