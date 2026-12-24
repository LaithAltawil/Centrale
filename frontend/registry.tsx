import { useEffect, useState } from "react";
import {
  Plus,
  ArrowDownToLine,
  Pencil,
  Trash2,
  Upload,
  X,
  Search,
  Copy,
  Layers3,
  Code2,
  ShieldCheck,
  FlaskConical,
  PenTool,
  Settings2,
  UsersRound,
  Compass,
  Database,
  BriefcaseBusiness,
  ChevronDown,
} from "lucide-react";
import "./library.css";
import {
  apiUrl,
  authHeaders,
  confirmDialog,
  initDesktop,
  saveTextFile,
} from "./desktop";

export type DagNode = {
  id: string;
  agent: string;
  deps: string[];
  duty: string;
  mode: "read-only" | "workspace-write";
  allowed_paths: string[];
  verify_commands: string[][];
  require_approval: boolean;
  fallback_model: string;
};

export type VerifierResult = {
  argv: string[];
  exit_code: number;
  stdout: string;
  stderr: string;
  passed: boolean;
  timed_out?: boolean;
  duration_ms: number;
};

export type TraceEvent = {
  seq: number;
  run_id: string;
  task_id: string;
  kind: string;
  body: Record<string, unknown>;
  created: string;
};

export type UsageBucket = {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  entries: number;
};

export type UsageRow = {
  provider?: string;
  model?: string;
  day?: string;
  measured_input_tokens: number;
  measured_output_tokens: number;
  measured_tokens: number;
  measured_entries: number;
  estimated_input_tokens: number;
  estimated_output_tokens: number;
  estimated_tokens: number;
  estimated_entries: number;
  entries: number;
};

export type UsageSummary = {
  days: number;
  since: string;
  measured: UsageBucket;
  estimated: UsageBucket;
  by_provider: (UsageRow & { provider: string })[];
  by_model: (UsageRow & { provider: string; model: string })[];
  by_day: (UsageRow & { day: string })[];
};

export type SkillManifestItem = {
  id: string;
  version: string | number;
  mode: string;
};

export type Task = {
  id: string;
  deps: string[];
  profile: string;
  provider: string;
  model?: string;
  status: string;
  mode?: string;
  text?: string;
  error?: string;
  tokens?: number;
  source?: string;
  patch?: string;
  files?: string[];
  secret_hits?: string[];
  verifiers?: VerifierResult[];
  manifest?: SkillManifestItem[];
  attempts?: number;
};

export type Run = {
  id: string;
  objective: string;
  target: string;
  project?: string;
  status: string;
  workspace: string;
  revision?: string;
  result: string;
  created: string;
  allow_write?: boolean;
  tasks: Task[];
};

export type Log = {
  task: string;
  status: string;
  data: unknown;
  created: string;
};

export type ProviderCapabilities = {
  read_only?: boolean;
  workspace_write?: boolean;
  streaming?: boolean;
  reasoning_effort?: boolean;
  measured_usage?: boolean;
};
export const defaults = {
  models: { provider: "", model: "", skills: [], enabled: true },
  roles: {
    department: "Engineering",
    description: "",
    responsibilities: "",
    limitations: "",
    outputs: "",
    criteria: "",
    instructions: "",
    skills: [],
    enabled: true,
  },
  agents: {
    model: "",
    role: "",
    instructions: "",
    skills: [],
    reasoning: "",
    limit: 8000,
    timeout: 600,
    concurrency: 1,
    retries: 0,
    enabled: true,
  },
  teams: {
    members: [],
    reviewer: "",
    skills: [],
    budget: 40000,
    enabled: true,
  },
  skills: {
    instructions: "",
    global: false,
    mode: "on-demand",
    keywords: [],
    project: "",
    provider: "",
    dependencies: [],
    conflicts: [],
  },
  knowledge: { instructions: "" },
};
export type Kind = keyof typeof defaults;
export type Entry = {
  id: string;
  name: string;
  [key: string]: string | number | boolean | string[];
};
export type Provider = {
  id: string;
  installed: boolean;
  managed?: boolean;
  available: boolean;
  auth: string;
  details: string;
  models: string[];
  capabilities?: ProviderCapabilities;
};
export type Registry = Record<Kind, Entry[]> & {
  providers: Provider[];
  projects?: Entry[];
};
export async function api<T = unknown>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  await initDesktop();
  const headers: Record<string, string> = { ...authHeaders() };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const r = await fetch(apiUrl(path), {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!r.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : null;
    throw Error(
      typeof detail === "string"
        ? detail
        : detail != null
          ? JSON.stringify(detail)
          : text.trim().slice(0, 300) || r.statusText,
    );
  }
  return data as T;
}
const labels: Record<string, string> = {
  limit: "Token limit",
  timeout: "Timeout (seconds)",
  budget: "Token budget",
  global: "Apply to every run",
  instructions: "Instructions",
  dependencies: "Required skills",
  conflicts: "Conflicting skills",
  criteria: "Review criteria",
  outputs: "Expected outputs",
  enabled: "Enabled",
};
const departments = [
  "Delivery",
  "Engineering",
  "Data",
  "Security",
  "Operations",
  "Documentation",
  "Product",
  "Quality",
  "Research",
  "General",
];
function departmentFor(item: Entry) {
  if (item.department) return String(item.department);
  const name = item.name.toLowerCase();
  if (/orchestrat|manager|architect/.test(name)) return "Leadership";
  if (/security|review|test/.test(name)) return "Quality & security";
  if (/data|research|machine learning|analyst/.test(name))
    return "Data & research";
  if (/devops|release/.test(name)) return "Operations";
  if (/writer|document/.test(name)) return "Documentation";
  if (/develop|engineer|frontend|backend/.test(name)) return "Engineering";
  return "General";
}
const departmentIcons = [
  Compass,
  Code2,
  FlaskConical,
  ShieldCheck,
  Settings2,
  PenTool,
  BriefcaseBusiness,
  ShieldCheck,
  FlaskConical,
  Layers3,
];
const relation: Record<string, keyof Registry> = {
  provider: "providers",
  project: "projects",
  role: "roles",
  members: "agents",
  reviewer: "agents",
  skills: "skills",
  dependencies: "skills",
  conflicts: "skills",
};
export function Catalog({
  kind,
  state,
  reload,
}: {
  kind: Kind;
  state: Registry;
  reload: () => void;
}) {
  const [draft, set] = useState<Entry>(),
    [query, search] = useState(""),
    [department, setDepartment] = useState("All departments"),
    [editing, edit] = useState(false),
    [error, fail] = useState(""),
    [busy, pending] = useState(false);
  const singular = kind.replace(/s$/, "");
  const drawerOpen = !!draft;
  useEffect(() => {
    if (!drawerOpen) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) set(undefined);
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [drawerOpen, busy]);
  function open(entry?: Entry) {
    edit(!!entry);
    fail("");
    set({
      id: "",
      name: "",
      ...defaults[kind],
      ...entry,
      ...(kind === "roles" && entry
        ? { department: departmentFor(entry) }
        : {}),
    });
  }
  function duplicate(entry: Entry) {
    edit(false);
    fail("");
    const used = (id: string) =>
      state[kind].some((x) => x.id === id) ||
      (kind === "agents" && state.teams.some((x) => x.id === id)) ||
      (kind === "teams" && state.agents.some((x) => x.id === id));
    let id = entry.id.slice(0, 95) + "-copy";
    for (let n = 2; used(id); n++)
      id = entry.id.slice(0, 93 - String(n).length) + "-copy-" + n;
    set({
      ...defaults[kind],
      ...entry,
      id,
      name: entry.name + " (copy)",
      ...(kind === "roles" ? { department: departmentFor(entry) } : {}),
    });
  }
  async function save(fn: () => Promise<unknown>) {
    pending(true);
    fail("");
    try {
      await fn();
      set(undefined);
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }
  function field(key: string) {
    if (!draft) return;
    const value = draft[key],
      label = labels[key] ?? key[0].toUpperCase() + key.slice(1);
    const change = (v: Entry[string]) => set({ ...draft, [key]: v });
    const source =
      key === "model" && kind === "agents" ? "models" : relation[key];
    const sourceItems = source ? (state[source] ?? []) : [];
    const options = source
      ? sourceItems.filter((x) => kind !== source || x.id !== draft.id)
      : [];
    const choices = options.map((x) => (
      <option key={x.id} value={x.id}>
        {"name" in x ? x.name : x.id}
      </option>
    ));
    if (kind === "roles" && key === "department")
      return (
        <label key={key}>
          {label}
          <input
            value={String(value)}
            list="departments"
            required
            onChange={(e) => change(e.target.value)}
          />
          <datalist id="departments">
            {departments.map((d) => (
              <option key={d} value={d} />
            ))}
          </datalist>
        </label>
      );
    if (key === "mode")
      return (
        <label key={key}>
          Activation
          <select
            value={String(value)}
            onChange={(e) => change(e.target.value)}
          >
            {["required", "automatic", "on-demand", "disabled"].map((mode) => (
              <option key={mode}>{mode}</option>
            ))}
          </select>
        </label>
      );
    if (key === "keywords" && Array.isArray(value))
      return (
        <label key={key}>
          Keywords (comma separated)
          <input
            value={value.join(", ")}
            onChange={(e) =>
              change(
                e.target.value
                  .split(",")
                  .map((v) => v.trim())
                  .filter(Boolean),
              )
            }
          />
        </label>
      );
    if (Array.isArray(value))
      return (
        <fieldset key={key}>
          <legend>{label}</legend>
          <div className="flex flex-wrap gap-2">
            {options.map((x) => (
              <button
                type="button"
                key={x.id}
                aria-pressed={value.includes(x.id)}
                className={value.includes(x.id) ? "selected" : ""}
                onClick={() =>
                  change(
                    value.includes(x.id)
                      ? value.filter((v) => v !== x.id)
                      : [...value, x.id],
                  )
                }
              >
                {"name" in x ? x.name : x.id}
              </button>
            ))}
            {!options.length && <small>No other {source} available</small>}
          </div>
        </fieldset>
      );
    if (typeof value === "boolean")
      return (
        <label key={key}>
          <input
            type="checkbox"
            checked={value}
            onChange={(e) => change(e.target.checked)}
          />{" "}
          {label}
        </label>
      );
    return (
      <label key={key}>
        {key === "id" ? "ID" : label}
        {source ? (
          <select
            value={String(value ?? "")}
            required={key !== "reviewer" && kind !== "skills"}
            onChange={(e) => change(e.target.value)}
          >
            <option value="">
              {key === "project"
                ? "All projects"
                : kind === "skills"
                  ? "All providers"
                  : key === "reviewer"
                    ? "None"
                    : "Choose…"}
            </option>
            {choices}
          </select>
        ) : [
            "instructions",
            "criteria",
            "description",
            "responsibilities",
            "limitations",
            "outputs",
          ].includes(key) ? (
          <textarea
            rows={key === "instructions" ? 5 : 3}
            value={value}
            onChange={(e) => change(e.target.value)}
          />
        ) : (
          <input
            value={value ?? ""}
            autoFocus={key === "name"}
            disabled={editing && key === "id"}
            required={
              ["id", "name"].includes(key) ||
              typeof (defaults[kind] as Record<string, unknown>)[key] ===
                "number"
            }
            type={
              typeof (defaults[kind] as Record<string, unknown>)[key] ===
              "number"
                ? "number"
                : "text"
            }
            min={0}
            pattern={key === "id" ? "[a-zA-Z0-9_\\-]+" : undefined}
            placeholder={
              key === "model" ? "CLI default" : key === "id" ? "short-id" : ""
            }
            list={key === "model" ? "models" : undefined}
            onChange={(e) =>
              change(
                e.target.type === "number" && e.target.value !== ""
                  ? Number(e.target.value)
                  : e.target.value,
              )
            }
          />
        )}
      </label>
    );
  }
  const availableDepartments = Array.from(
    new Set(state.roles.map(departmentFor)),
  ).sort();
  const visible = state[kind].filter(
    (x) =>
      (kind !== "roles" ||
        department === "All departments" ||
        departmentFor(x) === department) &&
      Object.values(x)
        .flat()
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const displayName = (collection: Kind, id: string) =>
    state[collection].find((x) => x.id === id)?.name ?? id;
  return (
    <div className="catalog-library">
      {kind === "roles" && (
        <div className="library-intro">
          <div className="library-intro-icon">
            <Layers3 />
          </div>
          <div>
            <div className="library-eyebrow">Role library</div>
            <h2>Specialist roles</h2>
            <p>
              Browse responsibilities, boundaries and expected outputs for your
              agents.
            </p>
          </div>
        </div>
      )}
      <div className="library-toolbar">
        <div className="library-search">
          <Search />
          <input
            type="search"
            className="flex-1"
            placeholder={"Search " + kind}
            aria-label={"Search " + kind}
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </div>
        {kind === "roles" && (
          <select
            aria-label="Filter by department"
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
          >
            <option>All departments</option>
            {availableDepartments.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
        )}
        {kind === "skills" && (
          <label className="btn">
            <Upload />
            Import SKILL.md
            <input
              hidden
              type="file"
              accept=".md"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file)
                  void save(async () =>
                    api("skills/import", "POST", {
                      content: await file.text(),
                    }),
                  );
                e.target.value = "";
              }}
            />
          </label>
        )}
        <button className="primary" onClick={() => open()}>
          <Plus />
          New {singular}
        </button>
      </div>
      {error && !draft && <p role="alert">{error}</p>}
      <div className="library-count">
        {visible.length} {kind === "knowledge" ? "entries" : kind}{" "}
        <span>·</span>{" "}
        {query || department !== "All departments"
          ? "Filtered results"
          : "Library"}
      </div>
      <div className="library-grid">
        {visible.map((item) => {
          const dept = departmentFor(item);
          const Icon =
            kind === "roles"
              ? departmentIcons[Math.max(0, departments.indexOf(dept))]
              : kind === "teams"
                ? UsersRound
                : kind === "agents"
                  ? BriefcaseBusiness
                  : Database;
          return (
            <article className="library-card" key={item.id}>
              <div className="library-card-top">
                <div className="library-icon">
                  <Icon />
                </div>
                <div className="library-actions">
                  <button
                    type="button"
                    title="Duplicate"
                    aria-label={"Duplicate " + item.name}
                    onClick={() => duplicate(item)}
                  >
                    <Copy />
                  </button>
                  <button
                    type="button"
                    title="Edit"
                    aria-label={"Edit " + item.name}
                    onClick={() => open(item)}
                  >
                    <Pencil />
                  </button>
                </div>
              </div>
              {kind === "roles" && <span className="library-dept">{dept}</span>}
              <h2>{item.name}</h2>
              <small className="library-id">
                {item.id} {kind === "skills" && String(item.mode || "")}{" "}
                {kind === "models" && String(item.model || "CLI default")}
              </small>
              {kind === "agents" && (
                <p className="library-meta">
                  Role ·{" "}
                  {displayName("roles", String(item.role || "Unassigned"))}
                  <br />
                  Model ·{" "}
                  {displayName("models", String(item.model || "Unassigned"))}
                </p>
              )}
              {kind === "teams" && (
                <p className="library-meta">
                  {Array.isArray(item.members) ? item.members.length : 0}{" "}
                  members
                  {item.reviewer
                    ? " · Reviewer: " +
                      displayName("agents", String(item.reviewer))
                    : ""}
                </p>
              )}
              <p className="library-description">
                {String(item.description || item.instructions || "")}
              </p>
              <div className="library-tags">
                {["members", "skills", "dependencies", "conflicts"].map(
                  (key) =>
                    Array.isArray(item[key]) &&
                    item[key].map((id) => (
                      <span className="pill" key={key + id}>
                        {key === "members"
                          ? displayName("agents", id)
                          : displayName("skills", id)}
                      </span>
                    )),
                )}
                {item.global && <span className="pill">Global</span>}
              </div>
              {kind === "roles" &&
                [
                  "responsibilities",
                  "limitations",
                  "outputs",
                  "criteria",
                  "instructions",
                ].some((k) => item[k]) && (
                  <details className="library-details">
                    <summary>
                      Role details <ChevronDown />
                    </summary>
                    {(
                      [
                        ["responsibilities", "Responsibilities"],
                        ["limitations", "Limitations"],
                        ["outputs", "Expected outputs"],
                        ["criteria", "Review criteria"],
                        ["instructions", "Instructions"],
                      ] as const
                    ).map(([key, label]) =>
                      item[key] ? (
                        <div key={key}>
                          <strong>{label}</strong>
                          <p>{String(item[key])}</p>
                        </div>
                      ) : null,
                    )}
                  </details>
                )}
              {kind === "skills" && (
                <button
                  type="button"
                  className="btn mt-4"
                  onClick={() => {
                    void (async () => {
                      try {
                        await initDesktop();
                        const res = await fetch(
                          apiUrl(
                            "skills/" + encodeURIComponent(item.id) + "/export",
                          ),
                          { headers: authHeaders() },
                        );
                        if (!res.ok) throw Error(res.statusText);
                        await saveTextFile("SKILL.md", await res.text());
                      } catch (e) {
                        fail(String(e));
                      }
                    })();
                  }}
                >
                  <ArrowDownToLine />
                  Export
                </button>
              )}
            </article>
          );
        })}
      </div>
      {!visible.length && (
        <div className="library-empty">
          {state[kind].length
            ? "No entries match your search or filter."
            : `No entries yet. Add your first ${singular} above.`}
        </div>
      )}
      {draft && (
        <div className="shade">
          <form
            className="drawer"
            role="dialog"
            aria-modal="true"
            aria-label={`${editing ? "Edit" : "New"} ${singular}`}
            onSubmit={(e) => {
              e.preventDefault();
              if (!editing && state[kind].some((x) => x.id === draft.id)) {
                fail(
                  "This ID already exists. Choose a different ID or edit the existing entry.",
                );
                return;
              }
              void save(() =>
                api(kind + "/" + encodeURIComponent(draft.id), "PUT", draft),
              );
            }}
          >
            <div className="flex items-center justify-between">
              <h2>
                {editing ? "Edit" : "New"} {singular}
              </h2>
              <button
                type="button"
                aria-label="Close editor"
                disabled={busy}
                onClick={() => set(undefined)}
              >
                <X />
              </button>
            </div>
            <datalist id="models">
              {state.providers
                .find((p) => p.id === draft.provider)
                ?.models.map((m) => (
                  <option key={m}>{m}</option>
                ))}
            </datalist>
            {["name", "id", ...Object.keys(defaults[kind])].map(field)}
            {kind === "teams" &&
              Array.isArray(draft.members) &&
              [...new Set([...draft.members, String(draft.reviewer || "")])]
                .filter(Boolean)
                .map((id) => {
                  const overrides = (draft.assignments ??
                    {}) as unknown as Record<string, string>;
                  const duties = (draft.duties ?? {}) as unknown as Record<
                    string,
                    string
                  >;
                  const profile = state.agents.find((a) => a.id === id);
                  return (
                    <fieldset className="stack" key={id}>
                      <legend>
                        {profile?.name || id}
                        {id === draft.reviewer ? " (reviewer)" : ""}
                      </legend>
                      <label>
                        Assigned model
                        <select
                          value={overrides[id] || ""}
                          onChange={(e) => {
                            const values = { ...overrides };
                            if (e.target.value) values[id] = e.target.value;
                            else delete values[id];
                            set({
                              ...draft,
                              assignments: values,
                            } as unknown as Entry);
                          }}
                        >
                          <option value="">Use profile model</option>
                          {state.models
                            .filter((m) => m.enabled)
                            .map((m) => (
                              <option value={m.id} key={m.id}>
                                {m.name}
                              </option>
                            ))}
                        </select>
                      </label>
                      <label>
                        Team responsibility
                        <textarea
                          rows={2}
                          value={duties[id] || ""}
                          onChange={(e) =>
                            set({
                              ...draft,
                              duties: { ...duties, [id]: e.target.value },
                            } as unknown as Entry)
                          }
                        />
                      </label>
                    </fieldset>
                  );
                })}
            {error && <p role="alert">{error}</p>}
            <div className="toolbar">
              {editing && (
                <button
                  disabled={busy}
                  type="button"
                  data-testid="catalog-delete-btn"
                  onClick={() => {
                    void (async () => {
                      if (await confirmDialog("Delete " + draft.name + "?", "Confirm deletion")) {
                        void save(() =>
                          api(
                            kind + "/" + encodeURIComponent(draft.id),
                            "DELETE",
                          ),
                        );
                      }
                    })();
                  }}
                >
                  <Trash2 />
                  Delete
                </button>
              )}
              <button disabled={busy} className="primary">
                Save {singular}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
