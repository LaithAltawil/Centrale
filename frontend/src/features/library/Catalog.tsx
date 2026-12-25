import { useState } from "react";
import {
  Plus,
  ArrowDownToLine,
  Pencil,
  Upload,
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
import { api, apiText } from "../../api/client";
import { saveTextFile } from "../../api/desktop";
import type { Entry, Kind, Registry } from "../../api/types";
import { EmptyState, ErrorState } from "../../ui/States";
import CatalogEditor from "./CatalogEditor";
import { defaults, departmentFor, departments } from "./defaults";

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
export default function Catalog({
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
      {!draft && <ErrorState message={error} />}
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
                        await saveTextFile(
                          "SKILL.md",
                          await apiText(
                            "skills/" + encodeURIComponent(item.id) + "/export",
                          ),
                        );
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
        <EmptyState className="library-empty">
          {state[kind].length
            ? "No entries match your search or filter."
            : `No entries yet. Add your first ${singular} above.`}
        </EmptyState>
      )}
      {draft && (
        <CatalogEditor
          kind={kind}
          state={state}
          initial={draft}
          editing={editing}
          busy={busy}
          error={error}
          fail={fail}
          save={save}
          onClose={() => set(undefined)}
        />
      )}
    </div>
  );
}
