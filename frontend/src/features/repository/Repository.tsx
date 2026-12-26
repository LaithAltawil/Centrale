import { useEffect, useMemo, useRef, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import "./repository.css";
import { api } from "../../api/client";
import type { Entry, Issue } from "../../api/types";
import { EmptyState, ErrorState } from "../../ui/States";
import CommitPanel from "./CommitPanel";
import { isGitHub } from "./format";
import GitHubPanel from "./GitHubPanel";
import { layout, published } from "./layout";
import TrackMap, { MapKey, type MapHandle } from "./TrackMap";
import type { GitGraph } from "./types";

const PAGE = 200;
const MOST = 500;

type Loaded = {
  project: string;
  graph?: GitGraph;
  error?: string;
  now: number;
};

export type RepositoryProps = {
  projects: Entry[];
  onStartFromIssue: (issue: Issue, projectId: string) => void;
  onOpenRun: (runId: string) => void;
};

export default function Repository({
  projects,
  onStartFromIssue,
  onOpenRun,
}: RepositoryProps) {
  const choices = projects.filter((p) => p.workspace);
  const [picked, pick] = useState("");
  const project = choices.some((p) => p.id === picked)
    ? picked
    : (choices[0]?.id ?? "");
  const [limit, setLimit] = useState(PAGE);
  const [version, setVersion] = useState(0);
  const [loaded, setLoaded] = useState<Loaded>();
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  const [selected, select] = useState("");
  const map = useRef<MapHandle>(null);
  const live = useRef(project);
  const path = `projects/${encodeURIComponent(project)}/git`;

  useEffect(() => {
    live.current = project;
    if (!project) return;
    let current = true;
    api<GitGraph>(`${path}?limit=${limit}`)
      .then((graph) => {
        if (current) setLoaded({ project, graph, now: Date.now() });
      })
      .catch((e) => {
        if (current) setLoaded({ project, error: String(e), now: Date.now() });
      });
    return () => {
      current = false;
    };
  }, [project, path, limit]);

  const view = loaded?.project === project ? loaded : undefined;
  const graph = view?.graph;
  const plan = useMemo(
    () => graph && layout(graph.commits, graph.default_branch),
    [graph],
  );
  const known = useMemo(
    () => new Set(graph?.commits.map((c) => c.sha)),
    [graph],
  );
  const online = useMemo(() => published(graph?.commits ?? []), [graph]);

  if (!choices.length)
    return (
      <EmptyState>
        Add a project with a folder first. Its history will show here.
      </EmptyState>
    );

  function change(id: string) {
    pick(id);
    setLimit(PAGE);
    select("");
    fail("");
  }

  async function fetchOrigin() {
    setBusy(true);
    fail("");
    try {
      const fresh = await api<GitGraph>(
        `${path}/fetch?limit=${limit}`,
        "POST",
        { approved: true },
      );
      if (live.current !== project) return;
      setLoaded({ project, graph: fresh, now: Date.now() });
      setVersion((v) => v + 1);
    } catch (e) {
      if (live.current === project) fail(String(e));
    } finally {
      setBusy(false);
    }
  }

  const commits = graph?.commits ?? [];
  const goTo = (row: number) => {
    if (row >= 0) map.current?.goTo(row);
  };
  const rowOf = (sha: string) => commits.findIndex((c) => c.sha === sha);
  const branchRow = (name: string) => {
    const find = (kind: string, ref: string) =>
      commits.findIndex((c) =>
        c.refs.some((r) => r.kind === kind && r.name === ref),
      );
    const remote = find("remote", "origin/" + name);
    return remote >= 0 ? remote : find("branch", name);
  };
  const places = commits.flatMap((c, row) =>
    c.refs
      .filter((r) => r.kind !== "head")
      .map((r) => ({
        row,
        key: `${r.kind} ${r.name}`,
        name: r.name,
        tag: r.kind === "tag",
      })),
  );
  const chosen = commits[rowOf(selected)];
  const repository = graph?.repository ?? "";

  return (
    <div className="repo-page stack">
      <div className="repo-bar">
        <select
          aria-label="Project"
          value={project}
          onChange={(e) => change(e.target.value)}
        >
          {choices.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        {graph?.available && (
          <p className="repo-state">
            {graph.head.branch ? (
              <>
                On <b>{graph.head.branch}</b>
              </>
            ) : (
              "Not on a branch"
            )}
            {graph.dirty !== null &&
              (graph.dirty === 0
                ? ", nothing uncommitted"
                : `, ${graph.dirty} uncommitted ${graph.dirty === 1 ? "file" : "files"}`)}
          </p>
        )}
        <div className="repo-actions">
          {graph && commits.length > 0 && (
            <select
              aria-label="Go to a branch or tag"
              value=""
              onChange={(e) => goTo(Number(e.target.value))}
            >
              <option value="" disabled>
                Go to…
              </option>
              {known.has(graph.head.sha) && (
                <option value={rowOf(graph.head.sha)}>You are here</option>
              )}
              {[false, true].map((tag) => {
                const list = places.filter((p) => p.tag === tag);
                return (
                  list.length > 0 && (
                    <optgroup
                      key={String(tag)}
                      label={tag ? "Tags" : "Branches"}
                    >
                      {list.map((p) => (
                        <option key={p.key} value={p.row}>
                          {p.name}
                        </option>
                      ))}
                    </optgroup>
                  )
                );
              })}
            </select>
          )}
          {graph && isGitHub(graph.web_url) && (
            <a
              className="btn"
              href={graph.web_url}
              target="_blank"
              rel="noreferrer"
            >
              <ExternalLink /> {repository}
            </a>
          )}
          {repository && (
            <button
              type="button"
              disabled={busy}
              title="Gets new commits from GitHub. Your files and branches stay as they are."
              onClick={() => void fetchOrigin()}
            >
              <RefreshCw /> {busy ? "Fetching…" : "Fetch from GitHub"}
            </button>
          )}
        </div>
      </div>
      <ErrorState message={error || view?.error} />
      {!view && <p role="status">Reading the history…</p>}
      {graph && !graph.available && <p role="status">{graph.reason}</p>}
      {graph?.available && (
        <div className="repo-grid">
          {plan && commits.length > 0 ? (
            <div className="repo-panel">
              <MapKey />
              <TrackMap
                key={project}
                handle={map}
                graph={graph}
                plan={plan}
                now={view!.now}
                selected={selected}
                onSelect={select}
                onOpenRun={onOpenRun}
              />
              {(graph.more || graph.shallow) && (
                <div className="repo-more">
                  {graph.more && limit < MOST && (
                    <button
                      type="button"
                      onClick={() => setLimit(Math.min(MOST, limit + PAGE))}
                    >
                      Show older commits
                    </button>
                  )}
                  <small>
                    {graph.more
                      ? `Showing the newest ${commits.length} commits.`
                      : "This copy of the repository has no older history."}
                  </small>
                </div>
              )}
            </div>
          ) : (
            <EmptyState className="repo-panel repo-empty">
              {graph.reason}
            </EmptyState>
          )}
          <div className="repo-side">
            {selected && (
              <CommitPanel
                key={selected}
                project={project}
                sha={selected}
                run={chosen?.run ?? chosen?.refs.find((r) => r.run)?.run}
                webUrl={online.has(selected) ? graph.web_url : ""}
                known={known}
                onGo={(sha) => {
                  goTo(rowOf(sha));
                  select(sha);
                }}
                onOpenRun={onOpenRun}
                onClose={() => {
                  goTo(rowOf(selected));
                  select("");
                }}
              />
            )}
            <div hidden={!!selected}>
              <GitHubPanel
                key={project}
                project={project}
                version={version}
                now={view!.now}
                onMap={(branch) => branchRow(branch) >= 0}
                onShow={(branch) => goTo(branchRow(branch))}
                onOpenRun={onOpenRun}
                onStartFromIssue={onStartFromIssue}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
