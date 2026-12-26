import { useMemo, useState } from "react";
import {
  FolderKanban,
  FolderOpen,
  Plus,
  Search,
  Pencil,
  Play,
  Settings2,
  SlidersHorizontal,
  X,
  Save,
  ChevronDown,
  Check,
  Layers3,
  Trash2,
} from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog, isTauri, pickFolder } from "../../api/desktop";
import type { Entry, Registry } from "../../api/types";
import Dialog from "../../ui/Dialog";
import { EmptyState, ErrorState } from "../../ui/States";
import "./projects.css";
import "./projects-files.css";
import {
  formatCommands,
  hasOpenQuote,
  parseCommands,
  splitCommandLine,
} from "../dag/DagEditor";
import WorkflowFiles from "./WorkflowFiles";
import Notes from "./Notes";

type ProjectState = Registry & { projects: Entry[]; policies: Entry[] };
type Project = {
  id: string;
  name: string;
  instructions: string;
  skills: string[];
  agents: string[];
  roles: string[];
  workspace: string;
  objective: string;
  setup: string;
  checks: string;
  use_guide: boolean;
};
const list = (value: unknown): string[] =>
  Array.isArray(value)
    ? value.filter((x): x is string => typeof x === "string")
    : [];
const text = (value: unknown) => (typeof value === "string" ? value : "");
const blank = (): Project => ({
  id: "",
  name: "",
  instructions: "",
  skills: [],
  agents: [],
  roles: [],
  workspace: "",
  objective: "",
  setup: "",
  checks: "",
  use_guide: true,
});
function fromEntry(item: Entry): Project {
  return {
    id: item.id,
    name: item.name,
    instructions: text(item.instructions),
    skills: list(item.skills),
    agents: list(item.agents),
    roles: list(item.roles),
    workspace: text(item.workspace),
    objective: text(item.objective),
    setup: formatCommands(
      list(item.setup_command).length ? [list(item.setup_command)] : [],
    ),
    checks: formatCommands(commandsOf(item)),
    use_guide: item.use_guide !== false,
  };
}
/** Saved checks are argument lists, one per command. */
const commandsOf = (item: Entry) =>
  (Array.isArray(item.checks) ? (item.checks as unknown[]) : [])
    .map(list)
    .filter((argv) => argv.length);

/** Shows how each typed command is split before it is saved. */
function Split({ raw, label }: { raw: string; label: string }) {
  const lines = raw.split(/\r?\n/).filter((line) => line.trim());
  if (!lines.length) return null;
  return (
    <ul className="split-preview" aria-label={label} aria-live="polite">
      {lines.map((line, i) =>
        hasOpenQuote(line) ? (
          <li key={i} className="split-bad">
            A quote is not closed: {line}
          </li>
        ) : (
          <li key={i}>
            {splitCommandLine(line.trim()).map((arg, j) => (
              <code key={j}>{arg}</code>
            ))}
          </li>
        ),
      )}
    </ul>
  );
}
function makeId(name: string, existing: Entry[]) {
  const base =
    name
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 75) || "project";
  let id = base;
  for (let i = 2; existing.some((entry) => entry.id === id); i++)
    id = `${base}-${i}`;
  return id;
}

function Picker({
  label,
  hint,
  entries,
  value,
  onChange,
}: {
  label: string;
  hint: string;
  entries: Entry[];
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const [open, setOpen] = useState(false),
    [query, setQuery] = useState("");
  const names = new Map(entries.map((entry) => [entry.id, entry.name]));
  const filtered = entries.filter((entry) =>
    `${entry.name} ${entry.id}`
      .toLowerCase()
      .includes(query.toLowerCase().trim()),
  );
  function toggle(id: string) {
    onChange(
      value.includes(id) ? value.filter((v) => v !== id) : [...value, id],
    );
  }
  return (
    <div className="project-picker">
      <div className="project-field-title">{label}</div>
      <p>{hint}</p>
      <button
        type="button"
        className="project-picker-trigger"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span>
          {value.length
            ? `${value.length} selected`
            : "Select " + label.toLowerCase()}
        </span>
        <ChevronDown />
      </button>
      {!!value.length && (
        <div className="project-chips">
          {value.map((id) => (
            <button
              type="button"
              key={id}
              onClick={() => toggle(id)}
              aria-label={`Remove ${names.get(id) ?? id}`}
              className="project-chip"
            >
              {names.get(id) ?? id}
              <X />
            </button>
          ))}
        </div>
      )}
      {open && (
        <div className="project-picker-panel">
          <div className="project-search">
            <Search />
            <input
              type="search"
              aria-label={`Search ${label.toLowerCase()}`}
              placeholder="Search…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              autoFocus
            />
          </div>
          <div className="project-options">
            {filtered.map((entry) => (
              <button
                type="button"
                key={entry.id}
                className={value.includes(entry.id) ? "chosen" : ""}
                onClick={() => toggle(entry.id)}
                aria-pressed={value.includes(entry.id)}
              >
                <span>
                  {entry.name}
                  <small>{entry.id}</small>
                </span>
                {value.includes(entry.id) && <Check />}
              </button>
            ))}
            {!filtered.length && <p>No matching entries.</p>}
          </div>
        </div>
      )}
    </div>
  );
}

export default function Projects({
  state,
  reload,
  start,
}: {
  state: ProjectState;
  reload: () => void;
  start: (id: string) => void;
}) {
  const [query, setQuery] = useState(""),
    [draft, setDraft] = useState<Project | null>(null),
    [editing, setEditing] = useState(false),
    [opened, setOpened] = useState("");
  const [defaultsOpen, setDefaultsOpen] = useState(false),
    [policyText, setPolicyText] = useState(""),
    [policySkills, setPolicySkills] = useState<string[]>([]);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const policy = state.policies?.find((item) => item.id === "default");
  const projects = useMemo(() => state.projects ?? [], [state.projects]);
  const visible = useMemo(
    () =>
      projects.filter((item) =>
        [item.name, item.id, item.objective, item.workspace]
          .join(" ")
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
      ),
    [projects, query],
  );
  function openProject(item?: Entry) {
    const next = item ? fromEntry(item) : blank();
    setDraft(next);
    setOpened(JSON.stringify(next));
    setEditing(!!item);
    setError("");
    setNotice("");
  }
  function openDefaults() {
    if (!defaultsOpen) {
      setPolicyText(text(policy?.instructions));
      setPolicySkills(list(policy?.skills));
    }
    setDefaultsOpen(!defaultsOpen);
    setError("");
    setNotice("");
  }
  async function saveProject(startAfter: boolean) {
    if (!draft || !draft.name.trim()) return;
    const { setup, checks, ...fields } = draft;
    if ([...setup.split("\n"), ...checks.split("\n")].some(hasOpenQuote)) {
      setError("A command has a quote that is not closed. Close it and save.");
      return;
    }
    setBusy(true);
    setError("");
    const id = editing ? draft.id : makeId(draft.name, projects);
    try {
      await api(`projects/${encodeURIComponent(id)}`, "PUT", {
        ...fields,
        id,
        name: draft.name.trim(),
        setup_command: splitCommandLine(setup.trim()),
        checks: parseCommands(checks),
      });
      setDraft(null);
      setNotice("Project saved.");
      reload();
      if (startAfter) start(id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function saveDefaults() {
    setBusy(true);
    setError("");
    try {
      await api("policies/default", "PUT", {
        id: "default",
        name: "App defaults",
        instructions: policyText,
        skills: policySkills,
      });
      setDefaultsOpen(false);
      setNotice("App defaults saved.");
      reload();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function deleteProject(id: string, name: string) {
    const ok = await confirmDialog(
      `Delete project "${name}"? Runs referencing it will remain in history.`,
      "Delete project",
    );
    if (!ok) return;
    setBusy(true);
    setError("");
    try {
      await api(`projects/${encodeURIComponent(id)}`, "DELETE");
      setDraft(null);
      setNotice("Project deleted.");
      reload();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function browseWorkspace() {
    const chosen = await pickFolder("Select project repository root");
    if (chosen) update("workspace", chosen);
  }
  const update = <K extends keyof Project>(key: K, value: Project[K]) =>
    setDraft((current) => (current ? { ...current, [key]: value } : current));
  return (
    <div className="projects-page">
      <div className="projects-heading">
        <div>
          <h1>Projects</h1>
          <p>A project saves the repository, rules and checks for your runs.</p>
        </div>
        <button className="primary" onClick={() => openProject()}>
          <Plus /> New project
        </button>
      </div>
      <div className="project-defaults">
        <button
          type="button"
          className="project-default-header"
          onClick={openDefaults}
          aria-expanded={defaultsOpen}
        >
          <span className="project-icon">
            <Settings2 />
          </span>
          <span>
            <strong>App-wide defaults</strong>
            <small>Instructions and skills shared across projects</small>
          </span>
          <ChevronDown className={defaultsOpen ? "rotated" : ""} />
        </button>
        {defaultsOpen && (
          <div className="project-default-body">
            <label>
              Default instructions
              <textarea
                rows={4}
                value={policyText}
                onChange={(e) => setPolicyText(e.target.value)}
                placeholder="Guidance that applies across projects"
              />
            </label>
            <Picker
              label="Skills"
              hint="Skills available through the app defaults."
              entries={state.skills}
              value={policySkills}
              onChange={setPolicySkills}
            />
            <div className="project-button-row">
              <button type="button" onClick={openDefaults}>
                Cancel
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void saveDefaults()}
              >
                <Save /> Save defaults
              </button>
            </div>
          </div>
        )}
      </div>
      {!draft && <ErrorState message={error} />}
      {notice && (
        <p className="project-notice" role="status">
          {notice}
        </p>
      )}
      <div className="projects-list-head">
        <small>
          {visible.length} {visible.length === 1 ? "project" : "projects"}
        </small>
        <div className="project-search">
          <Search />
          <input
            type="search"
            aria-label="Search projects"
            placeholder="Search projects"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>
      <div className="projects-grid">
        {visible.map((item) => (
          <article className="project-card" key={item.id}>
            <div className="project-card-head">
              <span className="project-icon">
                <FolderKanban />
              </span>
              <h2>{item.name}</h2>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label={`Edit ${item.name}`}
                  title="Edit project"
                  onClick={() => openProject(item)}
                >
                  <Pencil />
                </button>
                <button
                  type="button"
                  aria-label={`Delete ${item.name}`}
                  title="Delete project"
                  disabled={busy}
                  onClick={() => void deleteProject(item.id, item.name)}
                >
                  <Trash2 />
                </button>
              </div>
            </div>
            <p className="project-objective">
              {text(item.objective) || "No objective defined yet."}
            </p>
            <div className="project-location">
              <FolderOpen />{" "}
              <span>{text(item.workspace) || "No workspace selected"}</span>
            </div>
            <div className="project-card-meta">
              <Layers3 /> {list(item.roles).length || "All"} roles ·{" "}
              {list(item.agents).length || "All"} agents ·{" "}
              {list(item.skills).length} skills · {commandsOf(item).length}{" "}
              {commandsOf(item).length === 1 ? "check" : "checks"}
            </div>
            <div className="project-card-footer">
              <button type="button" onClick={() => openProject(item)}>
                <SlidersHorizontal /> Configure
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => start(item.id)}
              >
                <Play /> Start
              </button>
            </div>
          </article>
        ))}
      </div>
      {!visible.length && (
        <EmptyState className="project-empty">
          {query
            ? "No projects match your search."
            : "No projects yet. Create a project to configure your workspace."}
        </EmptyState>
      )}
      {draft && (
        <Dialog
          label={editing ? "Edit project" : "New project"}
          className="drawer project-drawer"
          busy={busy}
          dirty={JSON.stringify(draft) !== opened}
          onClose={() => {
            setDraft(null);
            setError("");
          }}
          onSubmit={() => void saveProject(false)}
        >
          {(close) => (
            <>
              <div className="project-drawer-header">
                <h2>{editing ? "Edit project" : "New project"}</h2>
                <button
                  type="button"
                  aria-label="Close editor"
                  disabled={busy}
                  onClick={close}
                >
                  <X />
                </button>
              </div>
              <label>
                Project name
                <input
                  autoFocus
                  required
                  value={draft.name}
                  onChange={(e) => update("name", e.target.value)}
                  placeholder="e.g. Customer portal"
                />
              </label>
              <label>
                Repository folder
                <div className="flex items-center gap-2 mt-1.5">
                  <input
                    className="flex-1"
                    style={{ marginTop: 0 }}
                    value={draft.workspace}
                    onChange={(e) => update("workspace", e.target.value)}
                    placeholder="C:/Projects/workspace"
                  />
                  {isTauri() && (
                    <button
                      type="button"
                      onClick={() => void browseWorkspace()}
                      data-testid="project-browse-folder"
                    >
                      <FolderOpen /> Browse
                    </button>
                  )}
                </div>
              </label>
              <label>
                Project objective
                <textarea
                  rows={3}
                  value={draft.objective}
                  onChange={(e) => update("objective", e.target.value)}
                  placeholder="Describe the outcome for this project"
                />
              </label>
              <label>
                Project rules
                <textarea
                  rows={5}
                  value={draft.instructions}
                  onChange={(e) => update("instructions", e.target.value)}
                  placeholder="Add project-specific instructions and constraints"
                />
              </label>
              <label className="consent">
                <input
                  type="checkbox"
                  checked={draft.use_guide}
                  aria-describedby="guide-help"
                  onChange={(e) => update("use_guide", e.target.checked)}
                />
                <span>Share the project guide with every model</span>
              </label>
              <small id="guide-help" className="project-help">
                The repository’s AGENTS.md (or else CLAUDE.md or GEMINI.md) is
                given to every step, so all models follow the same rules.
              </small>
              {editing && (
                <>
                  <h3 className="project-section-heading">Saved notes</h3>
                  <Notes
                    notes={state.knowledge.filter(
                      (k) => k.project === draft.id,
                    )}
                    reload={reload}
                  />
                </>
              )}
              <h3 className="project-section-heading">Setup and checks</h3>
              <div>
                <label>
                  Setup command
                  <input
                    className="mono"
                    value={draft.setup}
                    onChange={(e) => update("setup", e.target.value)}
                    placeholder="npm ci"
                    aria-describedby="setup-help"
                    spellCheck={false}
                  />
                </label>
                <small id="setup-help" className="project-help">
                  Optional, for example npm ci. Runs in each step’s private copy
                  before the agent starts.
                </small>
                <Split raw={draft.setup} label="Setup command split" />
              </div>
              <div>
                <label>
                  Checks
                  <textarea
                    className="mono"
                    rows={3}
                    value={draft.checks}
                    onChange={(e) => update("checks", e.target.value)}
                    placeholder={"pytest -q\nnpm run typecheck"}
                    aria-describedby="checks-help"
                    spellCheck={false}
                  />
                </label>
                <small id="checks-help" className="project-help">
                  One command per line, for example pytest -q. They run after
                  each step that edits files and has no checks of its own. Each
                  box below is one argument; use quotes to keep spaces together.
                </small>
                <Split raw={draft.checks} label="Checks split" />
              </div>
              <h3 className="project-section-heading">Specialist access</h3>
              <Picker
                label="Roles"
                hint="Leave empty to allow all roles."
                entries={state.roles}
                value={draft.roles}
                onChange={(v) => update("roles", v)}
              />
              <Picker
                label="Agents"
                hint="Leave empty to allow all agents."
                entries={state.agents}
                value={draft.agents}
                onChange={(v) => update("agents", v)}
              />
              <Picker
                label="Skills"
                hint="Additional skills for this project."
                entries={state.skills}
                value={draft.skills}
                onChange={(v) => update("skills", v)}
              />
              <h3 className="project-section-heading">Workflow files</h3>
              {editing &&
              draft.workspace &&
              draft.workspace ===
                text(projects.find((p) => p.id === draft.id)?.workspace) ? (
                <WorkflowFiles
                  project={draft.id}
                  teams={state.teams}
                  reload={reload}
                />
              ) : (
                <p>Save the project with a repository folder to use these.</p>
              )}
              <ErrorState message={error} />
              <div className="project-button-row project-drawer-foot">
                {editing && (
                  <button
                    type="button"
                    disabled={busy}
                    className="mr-auto"
                    data-testid="project-delete-btn"
                    onClick={() => void deleteProject(draft.id, draft.name)}
                  >
                    <Trash2 /> Delete
                  </button>
                )}
                <button type="button" disabled={busy} onClick={close}>
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busy}>
                  <Save /> Save
                </button>
                <button
                  type="button"
                  disabled={busy || !draft.name.trim()}
                  onClick={() => void saveProject(true)}
                >
                  <Play /> Save and start
                </button>
              </div>
            </>
          )}
        </Dialog>
      )}
    </div>
  );
}
