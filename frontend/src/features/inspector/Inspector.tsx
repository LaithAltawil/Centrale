import { useState, useEffect, useMemo } from "react";
import { Check, X, StopCircle, Play, Trash2, ShieldAlert } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { Entry, Log, Run, Task, TraceEvent } from "../../api/types";
import { providerName } from "../providers/names";
import StatusBadge, { statusIcon } from "../../ui/StatusBadge";
import {
  statusLabel,
  stepName,
  verdictLabel,
  verdictTone,
} from "../../ui/status";
import LineMapView from "../dag/LineMapView";
import { ErrorState } from "../../ui/States";
import { Tabs, TabPanel } from "../../ui/Tabs";
import ContextTab from "./ContextTab";
import DiffTab from "./DiffTab";
import HitlTab from "./HitlTab";
import OutputTab from "./OutputTab";
import TracesTab from "./TracesTab";
import { emptyDraft, type Draft } from "./FollowUp";
import { postGuarded } from "./guarded";
const stamp = (date: string) => new Date(date).toLocaleString();

const ACTIVE_RUN_STATUSES = new Set(["queued", "running"]);
const RESUMABLE_RUN_STATUSES = new Set([
  "paused",
  "failed",
  "cancelled",
  "rejected",
]);

const FOLLOWABLE_RUN_STATUSES = new Set([
  "completed",
  "approved",
  "rejected",
  "failed",
  "cancelled",
  "paused",
]);

type TabKey = "output" | "traces" | "hitl" | "diff" | "context";

export type InspectorProps = {
  run: Run;
  act: (path: string, body?: unknown) => void | Promise<void>;
  busy: boolean;
  liveTraces?: TraceEvent[];
  onDelete?: (runId: string) => void | Promise<void>;
  onRefresh?: () => void;
  /** The run's project, where handover notes can be saved. */
  project?: Entry;
  targetName?: (id: string) => string;
};

async function copyText(text: string): Promise<boolean> {
  if (!navigator.clipboard) return false;
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** A step as a station. A finished review shows its verdict, not "Finished". */
function mapStation(t: Task) {
  const verdict = verdictLabel(t);
  const tone = verdict ? verdictTone(t) : t.status;
  const icon = !verdict
    ? t.status
    : t.verdict === "approve"
      ? "completed"
      : t.verdict === "changes"
        ? "awaiting_approval"
        : "unclear";
  return {
    id: t.id,
    deps: t.deps,
    name: stepName(t),
    detail: [providerName(t.provider), t.model].filter(Boolean).join(" · "),
    testId: `map-station-${t.id}`,
    state: {
      tone,
      label: verdict || statusLabel(t.status),
      Icon: statusIcon(icon),
    },
  };
}

export default function Inspector({
  run,
  act,
  busy,
  liveTraces = [],
  onDelete,
  onRefresh,
  project,
  targetName = (id) => id,
}: InspectorProps) {
  const [events, setEvents] = useState<Log[]>([]);
  const [storedTraces, setStoredTraces] = useState<TraceEvent[]>([]);
  const [selected, pick] = useState("");
  const [tab, setTab] = useState<TabKey>("output");
  const [error, fail] = useState("");
  const [notice, setNotice] = useState("");
  // Open from the start where there is room for it.
  const [graph, setGraph] = useState(
    () => run.tasks.length > 1 && window.innerWidth > 1000,
  );
  const [taskBusy, setTaskBusy] = useState(false);

  const [traceTaskFilter, setTraceTaskFilter] = useState("");
  const [traceKindFilter, setTraceKindFilter] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);

  const [rejectReason, setRejectReason] = useState("");
  const [steerNote, setSteerNote] = useState("");
  const [branchName, setBranchName] = useState("");
  const [followUps, setFollowUps] = useState<Record<string, Draft>>({});
  const [pullRequests, setPullRequests] = useState<Record<string, string>>({});

  const current = run.tasks.find((t) => t.id === selected) ?? run.tasks[0];
  const awaitingTasks = run.tasks.filter(
    (t) => t.status === "awaiting_approval",
  );

  useEffect(() => {
    let active = true;
    Promise.all([
      api(`runs/${encodeURIComponent(run.id)}/events`),
      api(`runs/${encodeURIComponent(run.id)}/traces?after_seq=0&limit=500`),
    ])
      .then(([evData, trData]) => {
        if (!active) return;
        setEvents(Array.isArray(evData) ? evData : []);
        setStoredTraces(Array.isArray(trData) ? trData : []);
        fail("");
      })
      .catch((e) => {
        if (active) fail(String(e));
      });
    return () => {
      active = false;
    };
  }, [run.id, run.status]);

  const mergedTraces = useMemo(() => {
    const bySeq = new Map<number, TraceEvent>();
    for (const ev of storedTraces) bySeq.set(ev.seq, ev);
    for (const ev of liveTraces) {
      if (ev.run_id === run.id) bySeq.set(ev.seq, ev);
    }
    return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
  }, [storedTraces, liveTraces, run.id]);

  const depth = (t: Task, seen: string[] = []): number =>
    seen.includes(t.id)
      ? 0
      : Math.max(
          0,
          ...run.tasks
            .filter((x) => t.deps.includes(x.id))
            .map((x) => 1 + depth(x, [...seen, t.id])),
        );
  async function callTaskAction(
    taskId: string,
    suffix: string,
    body?: unknown,
    successMsg?: string | ((result: unknown) => string),
  ) {
    setTaskBusy(true);
    fail("");
    setNotice("");
    try {
      const result = await api(
        `runs/${encodeURIComponent(run.id)}/tasks/${encodeURIComponent(taskId)}/${suffix}`,
        "POST",
        body,
      );
      if (successMsg)
        setNotice(
          typeof successMsg === "string" ? successMsg : successMsg(result),
        );
      onRefresh?.();
    } catch (e) {
      fail(String(e));
    } finally {
      setTaskBusy(false);
    }
  }

  async function handleExportBranch(taskId: string) {
    const trimmed = branchName.trim();
    if (!trimmed) {
      fail("Enter a Git branch name before exporting.");
      return;
    }
    const ok = await confirmDialog(
      `Export patch from task "${taskId}" onto a new Git branch "${trimmed}"?`,
      "Export to Git branch",
    );
    if (!ok) return;
    const url = `runs/${encodeURIComponent(run.id)}/tasks/${encodeURIComponent(taskId)}/export-branch`;
    setTaskBusy(true);
    fail("");
    setNotice("");
    try {
      const done = await postGuarded(
        url,
        { approved: true, branch_name: trimmed },
        `Export them to "${trimmed}"`,
      );
      if (!done) return;
      setNotice(`Exported changes to branch "${trimmed}".`);
      setBranchName("");
      onRefresh?.();
    } catch (e) {
      fail(String(e));
    } finally {
      setTaskBusy(false);
    }
  }

  async function handleRunDecision(action: "approve" | "reject") {
    const ok = await confirmDialog(
      `${action === "approve" ? "Approve" : "Reject"} this run result?`,
      "Confirm decision",
    );
    if (!ok) return;
    await act(action);
  }

  async function handleResume() {
    const spent = run.spent ?? 0;
    const budget = run.budget ?? 0;
    const planned = run.tasks
      .filter((t) => t.status !== "completed")
      .reduce((sum, t) => sum + (t.limit ?? 0), 0);
    const more = run.budget ? Math.max(0, planned - (budget - spent)) : 0;
    const ok = await confirmDialog(
      more
        ? `Resume this run? It has used ${spent.toLocaleString()} of ${budget.toLocaleString()} tokens. The remaining steps need up to ${more.toLocaleString()} more than its budget. Resuming allows that.`
        : "Resume this run from its last saved checkpoints? Incomplete tasks will execute using provider quota.",
      "Resume run",
    );
    if (!ok) return;
    await act("resume", { approved: true, add_tokens: more });
  }

  async function handleDelete() {
    if (!onDelete) return;
    const ok = await confirmDialog(
      "Permanently delete this run and its traces from local history?",
      "Delete run",
    );
    if (!ok) return;
    await onDelete(run.id);
  }

  const isActive = ACTIVE_RUN_STATUSES.has(run.status);
  const canResume = RESUMABLE_RUN_STATUSES.has(run.status);
  const ordered = [...run.tasks].sort((a, b) => depth(a) - depth(b));
  const followable = FOLLOWABLE_RUN_STATUSES.has(run.status)
    ? ordered.filter((t) => t.patch)
    : [];
  const copy = (value: string, done: string) =>
    void copyText(value).then((ok) => ok && setNotice(done));

  return (
    <div className="stack" data-testid="inspector">
      <div className="run-head">
        <div>
          <h1>{run.objective}</h1>
          <div className="run-meta">
            <StatusBadge status={run.status} />
            <span>{targetName(run.target)}</span>
            <span>{stamp(run.created)}</span>
            {run.workspace && <span>{run.workspace}</span>}
          </div>
        </div>
        <div className="toolbar">
          {followable.length > 0 && (
            <button
              type="button"
              onClick={() => {
                if (!current?.patch) pick(followable.at(-1)!.id);
                setTab("diff");
                setTimeout(() =>
                  document.getElementById("follow-note")?.focus(),
                );
              }}
            >
              Follow up
            </button>
          )}
          {["queued", "running", "paused"].includes(run.status) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void act("cancel")}
            >
              <StopCircle /> Cancel
            </button>
          )}
          {canResume && (
            <button
              type="button"
              className="primary"
              disabled={busy}
              data-testid="resume-run-btn"
              onClick={() => void handleResume()}
            >
              <Play /> Resume
            </button>
          )}
          {run.status === "completed" && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleRunDecision("reject")}
              >
                <X /> Reject
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void handleRunDecision("approve")}
              >
                <Check /> Approve
              </button>
            </>
          )}
          {!isActive && onDelete && (
            <button
              type="button"
              disabled={busy}
              data-testid="delete-run-btn"
              onClick={() => void handleDelete()}
            >
              <Trash2 /> Delete
            </button>
          )}
        </div>
      </div>

      {awaitingTasks.length > 0 && (
        <div
          className="hitl-banner"
          role="region"
          aria-label="Approval required"
          data-testid="hitl-banner"
        >
          <div className="flex items-center gap-2">
            <ShieldAlert />
            <strong>
              {awaitingTasks.length === 1
                ? "A step needs your approval"
                : `${awaitingTasks.length} steps need your approval`}
            </strong>
          </div>
          <div className="flex flex-wrap gap-2">
            {awaitingTasks.map((t) => (
              <button
                type="button"
                key={t.id}
                onClick={() => {
                  pick(t.id);
                  setTab("hitl");
                }}
              >
                Open {stepName(t)}
              </button>
            ))}
          </div>
        </div>
      )}

      <ErrorState message={error} />
      {notice && (
        <p className="project-notice" role="status">
          {notice}
        </p>
      )}

      {run.result && (
        <article>
          <h2>Result</h2>
          <pre>{run.result}</pre>
        </article>
      )}

      {run.tasks.length > 1 && (
        <article>
          <details
            className="run-map"
            open={graph}
            onToggle={(e) => setGraph(e.currentTarget.open)}
          >
            <summary>How steps connect</summary>
            {graph && (
              <LineMapView
                label="Steps in run order"
                selected={run.tasks.indexOf(current)}
                onPick={(i) => pick(run.tasks[i].id)}
                steps={run.tasks.map(mapStation)}
              />
            )}
          </details>
        </article>
      )}

      <div className="run-grid">
        <article className="stages">
          <h2>Steps</h2>
          <ol>
            {ordered.map((t) => {
              const Icon = statusIcon(t.status);
              return (
                <li key={t.id}>
                  <button
                    type="button"
                    className={t === current ? "stage selected" : "stage"}
                    aria-current={t === current ? "step" : undefined}
                    onClick={() => pick(t.id)}
                  >
                    <span className={"stage-dot " + t.status}>
                      <Icon aria-hidden="true" />
                    </span>
                    <span>
                      <b>{stepName(t)}</b>
                      <small>
                        {verdictLabel(t) || statusLabel(t.status)} ·{" "}
                        {providerName(t.provider)}
                        {t.model && ` · ${t.model}`}
                      </small>
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </article>

        {current && (
          <article className="harness-console">
            <h2 className="mb-3">{stepName(current)}</h2>
            <Tabs<TabKey>
              id="inspector"
              label="Step details"
              active={tab}
              onChange={setTab}
              items={[
                { key: "output", label: "Output" },
                {
                  key: "diff",
                  label: current.files?.length
                    ? `Changes (${current.files.length})`
                    : "Changes",
                },
                {
                  key: "hitl",
                  label:
                    current.status === "awaiting_approval"
                      ? "Approve"
                      : "Add note",
                },
                { key: "context", label: "What it was told" },
                { key: "traces", label: `Activity (${mergedTraces.length})` },
              ]}
            />
            <TabPanel id="inspector" tab="output" active={tab}>
              <OutputTab
                key={current.id}
                current={current}
                copy={copy}
                project={project}
                onSaved={() => onRefresh?.()}
              />
            </TabPanel>
            <TabPanel id="inspector" tab="context" active={tab}>
              <ContextTab runId={run.id} current={current} tasks={run.tasks} />
            </TabPanel>
            <TabPanel id="inspector" tab="traces" active={tab}>
              <TracesTab
                run={run}
                traces={mergedTraces}
                taskFilter={traceTaskFilter}
                setTaskFilter={setTraceTaskFilter}
                kindFilter={traceKindFilter}
                setKindFilter={setTraceKindFilter}
                autoScroll={autoScroll}
                setAutoScroll={setAutoScroll}
                copy={copy}
              />
            </TabPanel>
            <TabPanel id="inspector" tab="hitl" active={tab}>
              <HitlTab
                current={current}
                busy={busy}
                taskBusy={taskBusy}
                rejectReason={rejectReason}
                setRejectReason={setRejectReason}
                steerNote={steerNote}
                setSteerNote={setSteerNote}
                callTaskAction={callTaskAction}
              />
            </TabPanel>
            <TabPanel id="inspector" tab="diff" active={tab}>
              <DiffTab
                run={run}
                current={current}
                busy={busy}
                taskBusy={taskBusy}
                branchName={branchName}
                setBranchName={setBranchName}
                exportBranch={handleExportBranch}
                copy={copy}
                canFollow={followable.includes(current)}
                draft={followUps[current.id] ?? emptyDraft}
                setDraft={(next) =>
                  setFollowUps((all) => ({ ...all, [current.id]: next }))
                }
                prUrl={pullRequests[current.id]}
                onPullRequest={(url) => {
                  setPullRequests((all) => ({ ...all, [current.id]: url }));
                  onRefresh?.();
                }}
                onFollowUp={() => {
                  setNotice("Follow-up sent.");
                  onRefresh?.();
                }}
              />
            </TabPanel>
          </article>
        )}
      </div>

      <article>
        <details>
          <summary>Run events ({events.length})</summary>
          {events.map((e, i) => (
            <details key={i}>
              <summary>
                {stamp(e.created)} · {e.task} · {e.status}
              </summary>
              <pre>{JSON.stringify(e.data, null, 2)}</pre>
            </details>
          ))}
        </details>
      </article>
    </div>
  );
}
