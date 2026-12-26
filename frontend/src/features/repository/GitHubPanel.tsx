import { useEffect, useState } from "react";
import { ExternalLink, Play } from "lucide-react";
import { api } from "../../api/client";
import type { Issue, IssueList } from "../../api/types";
import { ErrorState } from "../../ui/States";
import StatusBadge from "../../ui/StatusBadge";
import { TabPanel, Tabs } from "../../ui/Tabs";
import { ago, isGitHub } from "./format";
import type { Pull, PullList } from "./types";

const reviews: Record<string, [string, string]> = {
  approved: ["completed", "Approved"],
  changes: ["paused", "Changes requested"],
  pending: ["queued", "Waiting for review"],
  none: ["none", "No review"],
};
const checks: Record<string, [string, string]> = {
  passed: ["completed", "Checks passed"],
  failed: ["failed", "Checks failed"],
  running: ["running", "Checks running"],
  none: ["none", "No checks"],
};
// Anything we do not know is never shown as a pass.
const unclearReview: [string, string] = ["none", "Review unclear"];
const unclearChecks: [string, string] = ["awaiting_approval", "Checks unclear"];

function Badge({ look: [status, text] }: { look: [string, string] }) {
  return <StatusBadge status={status}>{text}</StatusBadge>;
}

function Title({ url, children }: { url: string; children: string }) {
  return isGitHub(url) ? (
    <a href={url} target="_blank" rel="noreferrer">
      {children} <ExternalLink aria-label="Opens GitHub" />
    </a>
  ) : (
    <b>{children}</b>
  );
}

type Loaded<T> = { data?: T; error?: string };

/** Loads a list once per project and version. */
function useList<T>(path: string, version: number): Loaded<T> {
  const [state, setState] = useState<Loaded<T> & { key: string }>({ key: "" });
  const key = `${path} ${version}`;
  useEffect(() => {
    let live = true;
    api<T>(path)
      .then((data) => live && setState({ key, data }))
      .catch((e) => live && setState({ key, error: String(e) }));
    return () => {
      live = false;
    };
  }, [path, key]);
  return state.key === key ? state : {};
}

/** Text from GitHub is written by other people: it is only ever shown as text. */
export default function GitHubPanel({
  project,
  version,
  now,
  onMap,
  onShow,
  onOpenRun,
  onStartFromIssue,
}: {
  project: string;
  /** Raise it to load both lists again. */
  version: number;
  now: number;
  /** Is this branch on the map? */
  onMap: (branch: string) => boolean;
  onShow: (branch: string) => void;
  onOpenRun: (runId: string) => void;
  onStartFromIssue: (issue: Issue, projectId: string) => void;
}) {
  const [tab, setTab] = useState<"pulls" | "issues">("pulls");
  const base = `projects/${encodeURIComponent(project)}/`;
  const pulls = useList<PullList>(base + "pulls", version);
  const issues = useList<IssueList>(base + "issues", version);
  const count = (list?: unknown[]) => (list?.length ? ` (${list.length})` : "");

  const pull = (p: Pull) => (
    <li key={p.number}>
      <Title url={p.url}>{`#${p.number} ${p.title}`}</Title>
      <small>
        {p.author && `${p.author} · `}
        <code>{p.branch}</code> into <code>{p.base}</code>
        {p.fork && " · from a fork"} · {ago(p.updated, now)}
      </small>
      <div className="repo-badges">
        {p.draft && <Badge look={["none", "Draft"]} />}
        <Badge look={reviews[p.review] ?? unclearReview} />
        <Badge look={checks[p.checks] ?? unclearChecks} />
      </div>
      {((!p.fork && onMap(p.branch)) || p.run) && (
        <div className="repo-links">
          {!p.fork && onMap(p.branch) && (
            <button type="button" onClick={() => onShow(p.branch)}>
              Show on map
            </button>
          )}
          {p.run && (
            <button type="button" onClick={() => onOpenRun(p.run!.id)}>
              Open run
            </button>
          )}
        </div>
      )}
    </li>
  );
  const issue = (i: Issue) => (
    <li key={i.number}>
      <Title url={i.url}>{`#${i.number} ${i.title}`}</Title>
      {i.labels.length > 0 && <small>{i.labels.join(", ")}</small>}
      <div className="repo-links">
        <button type="button" onClick={() => onStartFromIssue(i, project)}>
          <Play /> Start a run
        </button>
      </div>
    </li>
  );

  return (
    <div className="repo-github" role="region" aria-label="GitHub">
      <Tabs
        id="repo"
        label="GitHub"
        active={tab}
        onChange={setTab}
        items={[
          { key: "pulls", label: "Pull requests" + count(pulls.data?.pulls) },
          { key: "issues", label: "Issues" + count(issues.data?.issues) },
        ]}
      />
      <TabPanel id="repo" tab="pulls" active={tab}>
        <Items
          state={pulls}
          items={pulls.data?.pulls.map(pull)}
          empty="No open pull requests."
        />
      </TabPanel>
      <TabPanel id="repo" tab="issues" active={tab}>
        <Items
          state={issues}
          items={issues.data?.issues.map(issue)}
          empty="No open issues."
        />
      </TabPanel>
    </div>
  );
}

function Items({
  state,
  items,
  empty,
}: {
  state: Loaded<{ available: boolean; reason: string }>;
  items?: React.ReactNode[];
  empty: string;
}) {
  if (state.error) return <ErrorState message={state.error} />;
  if (!state.data) return <p role="status">Asking GitHub…</p>;
  if (!state.data.available) return <p role="status">{state.data.reason}</p>;
  return items?.length ? <ul>{items}</ul> : <p>{empty}</p>;
}
