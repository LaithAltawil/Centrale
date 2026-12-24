import {
  Component,
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ErrorInfo,
  type ReactNode,
} from "react";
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
  FolderOpen,
  ChevronRight,
  Sun,
  Moon,
  Trash2,
  GitFork,
  Search,
  X,
} from "lucide-react";
import {
  api,
  Catalog,
  defaults,
  type DagNode,
  type Entry,
  type Kind,
  type Log,
  type Registry,
  type Run,
  type SkillManifestItem,
  type Task,
  type TraceEvent,
} from "./registry";
import {
  buildWsUrl,
  confirmDialog,
  initDesktop,
  isTauri,
  notify,
  pickFolder,
} from "./desktop";
import "./style.css";
import ProviderPanel, { providerName } from "./ProviderPanel";
import DagEditor, { validateDagNodes } from "./DagEditor";

const Inspector = lazy(() => import("./Inspector"));
const Projects = lazy(() => import("./Projects"));
const TeamAdvisor = lazy(() => import("./TeamAdvisor"));
const Usage = lazy(() => import("./Usage"));

export type { Task, Run, Log };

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
    manifest: SkillManifestItem[];
  }[];
};

type WsMessage =
  | { type: "refresh" }
  | { type: "trace"; run_id: string; task_id: string; event: TraceEvent }
  | { type: "run_update"; run_id: string; status: string; task_id?: string };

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
type Theme = "light" | "dark";

const ACTIVE_RUN_STATUSES = new Set(["queued", "running"]);
const NOTIFY_STATUSES = new Set(["awaiting_approval", "completed", "failed"]);
const MAX_LIVE_TRACES_PER_RUN = 500;

const badge = (status: string) => (
  <span className={"pill " + status}>{status}</span>
);
const stamp = (date: string) => new Date(date).toLocaleString();

function readInitialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem("centrale-theme");
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // ignore storage errors
  }
  return "light";
}

class ErrorBoundary extends Component<
  { children: ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message || "Unexpected UI error" };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is rendered cleanly in fallback UI without crashing shell.
  }

  render() {
    if (this.state.hasError) {
      return (
        <article role="alert" data-testid="error-boundary">
          <h2>Something went wrong</h2>
          <p>{this.state.message}</p>
          <button
            type="button"
            className="primary"
            onClick={() => this.setState({ hasError: false, message: "" })}
          >
            Try again
          </button>
        </article>
      );
    }
    return this.props.children;
  }
}

function parseWsMessage(raw: unknown): WsMessage | null {
  if (typeof raw !== "string") return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (!parsed || typeof parsed.type !== "string") return null;
    if (parsed.type === "refresh") return { type: "refresh" };
    if (
      parsed.type === "trace" &&
      typeof parsed.run_id === "string" &&
      typeof parsed.task_id === "string" &&
      parsed.event &&
      typeof parsed.event === "object"
    ) {
      return {
        type: "trace",
        run_id: parsed.run_id,
        task_id: parsed.task_id,
        event: parsed.event as TraceEvent,
      };
    }
    if (
      parsed.type === "run_update" &&
      typeof parsed.run_id === "string" &&
      typeof parsed.status === "string"
    ) {
      return {
        type: "run_update",
        run_id: parsed.run_id,
        status: parsed.status,
        task_id:
          typeof parsed.task_id === "string" ? parsed.task_id : undefined,
      };
    }
    return null;
  } catch {
    return null;
  }
}

function App() {
  const [theme, setTheme] = useState<Theme>(readInitialTheme);
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem("centrale-theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const [preview, setPreview] = useState<Preview | null>(null);
  const revision = useRef(0);
  function invalidatePreview() {
    revision.current += 1;
    setPreview(null);
  }

  const [page, go] = useState<Page>("command");
  const [state, set] = useState<State>();
  const [error, fail] = useState("");
  const [offline, disconnect] = useState("");
  const [busy, pending] = useState(false);
  const [id, choose] = useState("");
  const [objective, write] = useState("");
  const [workspace, path] = useState("");
  const [context, attach] = useState<{ skills: string[]; knowledge: string[] }>({
    skills: [],
    knowledge: [],
  });
  const [target, assign] = useState("");
  const [project, setProject] = useState("");
  const [mode, setMode] = useState<"simple" | "dag">("simple");
  const [dagNodes, setDagNodes] = useState<DagNode[]>([]);
  const [allowWrite, setAllowWrite] = useState(false);

  const [sessionQuery, setSessionQuery] = useState("");
  const [sessionStatus, setSessionStatus] = useState("");
  const [liveTraces, setLiveTraces] = useState<Record<string, TraceEvent[]>>(
    {},
  );

  const currentProject = state?.projects.find((x) => x.id === project);
  function agentAllowed(agentId: string) {
    const agent = state?.agents.find((a) => a.id === agentId);
    if (!agent?.enabled) return false;
    if (!currentProject) return true;
    const ids = currentProject.agents as string[],
      roles = currentProject.roles as string[];
    return (
      (!ids.length || ids.includes(agentId)) &&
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
    const data = await api<State>("state?compact=true");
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
    setDagNodes([]);
    setAllowWrite(false);
    navigate("command");
  }

  const [offset, setOffset] = useState(0);
  const latest = useRef(0);
  const reload = useCallback(() => {
    const ticket = ++latest.current;
    api<State>(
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

  const reloadRef = useRef(reload);
  useEffect(() => {
    reloadRef.current = reload;
  }, [reload]);

  useEffect(() => {
    let active = true;
    void initDesktop().then(() => {
      if (active) reloadRef.current();
    });
    return () => {
      active = false;
    };
  }, [id, offset]);

  // Open WebSocket ONCE for the entire app lifetime.
  useEffect(() => {
    let socket: WebSocket | null = null;
    let closed = false;
    let refreshTimer: number | undefined;
    let reconnectTimer: number | undefined;

    function scheduleRefresh() {
      if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
      refreshTimer = window.setTimeout(() => reloadRef.current(), 90);
    }

    async function connect() {
      await initDesktop();
      if (closed) return;
      socket = new WebSocket(buildWsUrl());
      socket.onopen = () => {
        reloadRef.current();
      };
      socket.onmessage = (ev) => {
        const msg = parseWsMessage(ev.data);
        if (!msg) {
          scheduleRefresh();
          return;
        }
        if (msg.type === "trace") {
          setLiveTraces((prev) => {
            const existing = prev[msg.run_id] ?? [];
            if (existing.some((item) => item.seq === msg.event.seq)) return prev;
            const next = [...existing, msg.event].slice(
              -MAX_LIVE_TRACES_PER_RUN,
            );
            return { ...prev, [msg.run_id]: next };
          });
          return;
        }
        if (msg.type === "run_update") {
          if (NOTIFY_STATUSES.has(msg.status)) {
            const label = msg.task_id
              ? `Task "${msg.task_id}" is ${msg.status.replace("_", " ")}`
              : `Run is ${msg.status.replace("_", " ")}`;
            void notify("Centrale", label);
          }
          scheduleRefresh();
          return;
        }
        scheduleRefresh();
      };
      socket.onclose = () => {
        if (!closed) {
          reconnectTimer = window.setTimeout(() => void connect(), 4000);
        }
      };
    }

    void connect();

    return () => {
      closed = true;
      socket?.close();
      if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
    };
  }, []);

  function navigate(p: Page, runId = "") {
    if (p !== "sessions") setOffset(0);
    go(p);
    choose(runId);
    fail("");
    window.scrollTo(0, 0);
  }

  async function post(url: string, body?: unknown) {
    pending(true);
    fail("");
    try {
      const result = await api<{ id?: string } | null>(url, "POST", body);
      if (url === "runs" && result && typeof result.id === "string") {
        write("");
        attach({ skills: [], knowledge: [] });
        setDagNodes([]);
        setAllowWrite(false);
        navigate("sessions", result.id);
      }
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  async function deleteRun(runId: string) {
    pending(true);
    fail("");
    try {
      await api(`runs/${encodeURIComponent(runId)}`, "DELETE");
      setLiveTraces((prev) => {
        if (!(runId in prev)) return prev;
        const copy = { ...prev };
        delete copy[runId];
        return copy;
      });
      if (id === runId) choose("");
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  async function browseWorkspace() {
    const chosen = await pickFolder("Select Git repository root");
    if (chosen) {
      invalidatePreview();
      path(chosen);
    }
  }

  const runs = useMemo(
    () =>
      state
        ? [...state.runs].sort((a, b) => b.created.localeCompare(a.created))
        : [],
    [state],
  );
  const filteredRuns = useMemo(() => {
    const q = sessionQuery.trim().toLowerCase();
    return runs.filter(
      (r) =>
        (!sessionStatus || r.status === sessionStatus) &&
        (!q ||
          r.objective.toLowerCase().includes(q) ||
          r.target.toLowerCase().includes(q) ||
          r.id.toLowerCase().includes(q)),
    );
  }, [runs, sessionQuery, sessionStatus]);

  const dagWarnings = useMemo(
    () => (mode === "dag" ? validateDagNodes(dagNodes, workspace) : []),
    [mode, dagNodes, workspace],
  );
  const dagHasWrite =
    mode === "dag" && dagNodes.some((n) => n.mode === "workspace-write");
  const canPreview =
    !!objective.trim() &&
    (mode === "dag"
      ? dagWarnings.length === 0 && (!dagHasWrite || allowWrite)
      : !!target);

  function buildRunPayload() {
    const base: Record<string, unknown> = {
      objective: objective.trim(),
      workspace: workspace.trim(),
      project,
      target: mode === "dag" ? target || "custom-dag" : target,
      skills: context.skills,
      knowledge: context.knowledge,
      allow_write: mode === "dag" ? allowWrite : false,
    };
    if (mode === "dag") {
      base.dag = dagNodes;
    }
    return base;
  }

  const run = id && state?.selected?.id === id ? state.selected : undefined;
  const list = (limit?: number) => {
    const shown = limit ? runs.slice(0, limit) : filteredRuns;
    return (
      <article>
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <h2>{limit ? "Recent sessions" : "All sessions"}</h2>
          {limit && (
            <button onClick={() => navigate("sessions")}>
              View all
              <ChevronRight />
            </button>
          )}
        </div>
        {!limit && (
          <div className="toolbar justify-start mt-3">
            <div className="library-search">
              <Search />
              <input
                type="search"
                aria-label="Search sessions"
                placeholder="Search sessions…"
                value={sessionQuery}
                onChange={(e) => setSessionQuery(e.target.value)}
              />
            </div>
            <select
              aria-label="Filter sessions by status"
              value={sessionStatus}
              onChange={(e) => setSessionStatus(e.target.value)}
            >
              <option value="">All statuses</option>
              {[
                "queued",
                "running",
                "awaiting_approval",
                "completed",
                "approved",
                "failed",
                "paused",
                "cancelled",
                "rejected",
                "blocked",
              ].map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
        )}
        {!limit && (offset > 0 || runs.length === 50) && (
          <div className="toolbar mt-2">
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
        {!shown.length && (
          <p>
            {sessionQuery || sessionStatus
              ? "No sessions match the current filter."
              : offset
                ? "No older sessions."
                : "Your first session will appear here."}
          </p>
        )}
        {shown.map((r) => (
          <div className="row items-center" key={r.id}>
            <button
              type="button"
              className="row-main flex-1 flex items-center gap-3 text-left"
              onClick={() => navigate("sessions", r.id)}
            >
              <span className="truncate flex-1">{r.objective}</span>
              {badge(r.status)}
              <small>
                {r.target} · {stamp(r.created)}
              </small>
              <ChevronRight />
            </button>
            {!limit && !ACTIVE_RUN_STATUSES.has(r.status) && (
              <button
                type="button"
                title="Delete session"
                aria-label={`Delete session ${r.objective}`}
                disabled={busy}
                onClick={() => {
                  void (async () => {
                    if (
                      await confirmDialog(
                        "Permanently delete this session and its traces?",
                        "Delete session",
                      )
                    ) {
                      await deleteRun(r.id);
                    }
                  })();
                }}
              >
                <Trash2 />
              </button>
            )}
          </div>
        ))}
      </article>
    );
  };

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
          <button
            type="button"
            title={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
            aria-label="Toggle theme"
            data-testid="theme-toggle"
            onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
          >
            {theme === "light" ? <Moon /> : <Sun />}
          </button>
          <button type="button" title="Refresh" onClick={reload}>
            <RefreshCw />
          </button>
        </header>
        <section className="stack">
          {(offline || error) && <p role="alert">{offline || error}</p>}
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
                          const nextProject = e.target.value;
                          void (async () => {
                            if (
                              !objective ||
                              (await confirmDialog(
                                "Switch projects and replace this draft?",
                                "Switch project",
                              ))
                            ) {
                              await loadProject(nextProject).catch((err) =>
                                fail(String(err)),
                              );
                            }
                          })();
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
                              setMode("simple");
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
                        if (!canPreview || preview) return;
                        const requested = revision.current;
                        pending(true);
                        fail("");
                        void api<Preview>("preview", "POST", buildRunPayload())
                          .then((result) => {
                            if (revision.current === requested)
                              setPreview(result);
                          })
                          .catch((err) => fail(String(err)))
                          .finally(() => pending(false));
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

                      <div className="mode-toggle" role="group" aria-label="Execution mode">
                        <button
                          type="button"
                          className={mode === "simple" ? "selected" : ""}
                          aria-pressed={mode === "simple"}
                          onClick={() => {
                            invalidatePreview();
                            setMode("simple");
                          }}
                        >
                          Quick / Team
                        </button>
                        <button
                          type="button"
                          className={mode === "dag" ? "selected" : ""}
                          aria-pressed={mode === "dag"}
                          data-testid="mode-dag-btn"
                          onClick={() => {
                            invalidatePreview();
                            setMode("dag");
                          }}
                        >
                          <GitFork /> Multi-Stage DAG
                        </button>
                      </div>

                      {mode === "simple" && (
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
                      )}

                      {mode === "dag" && (
                        <DagEditor
                          nodes={dagNodes}
                          onChange={(next) => {
                            invalidatePreview();
                            setDagNodes(next);
                          }}
                          agents={state.agents.filter((a) =>
                            agentAllowed(a.id),
                          )}
                          models={state.models}
                          workspace={workspace}
                          allowWrite={allowWrite}
                          onAllowWriteChange={(next) => {
                            invalidatePreview();
                            setAllowWrite(next);
                          }}
                        />
                      )}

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
                                    context[k].includes(item.id)
                                      ? "selected"
                                      : ""
                                  }
                                  aria-pressed={context[k].includes(item.id)}
                                  onClick={() => {
                                    invalidatePreview();
                                    attach({
                                      ...context,
                                      [k]: context[k].includes(item.id)
                                        ? context[k].filter(
                                            (x) => x !== item.id,
                                          )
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
                        {isTauri() && !currentProject?.workspace && (
                          <button
                            type="button"
                            data-testid="browse-workspace-btn"
                            onClick={() => void browseWorkspace()}
                          >
                            <FolderOpen /> Browse
                          </button>
                        )}
                      </div>
                      <div className="toolbar">
                        {mode === "simple" && (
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
                        )}
                        {!preview && (
                          <button
                            className="primary ml-auto"
                            disabled={busy || !canPreview}
                            data-testid="preview-run-btn"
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
                        <article data-testid="run-preview">
                          <div className="flex items-center justify-between gap-2">
                            <h2>Run preview</h2>
                            <button
                              type="button"
                              aria-label="Dismiss preview"
                              data-testid="dismiss-preview-btn"
                              onClick={invalidatePreview}
                            >
                              <X /> Dismiss
                            </button>
                          </div>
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
                                      {skill.id} · v{String(skill.version)} ·{" "}
                                      {skill.mode}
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
                            data-testid="launch-run-btn"
                            onClick={() => {
                              void (async () => {
                                if (
                                  await confirmDialog(
                                    "Share this objective, applicable instructions and workspace context with the selected CLI providers? They may send data to remote services.",
                                    "Launch run",
                                  )
                                ) {
                                  const payload = {
                                    ...buildRunPayload(),
                                    approved: true,
                                    preview_id: preview.preview_id,
                                  };
                                  invalidatePreview();
                                  await post("runs", payload);
                                }
                              })();
                            }}
                          >
                            Launch run <ArrowUpRight />
                          </button>
                        </article>
                      )}
                    </form>
                    <div className="flex justify-center flex-wrap gap-2">
                      {state.providers.map((p) => (
                        <button
                          key={p.id}
                          onClick={() => navigate("providers")}
                        >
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
                        liveTraces={liveTraces[id] ?? []}
                        act={(action, body) =>
                          post("runs/" + id + "/" + action, body)
                        }
                        onDelete={deleteRun}
                        onRefresh={reload}
                      />
                    </Suspense>
                  ) : (
                    list()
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

createRoot(document.getElementById("root")!).render(<App />);
