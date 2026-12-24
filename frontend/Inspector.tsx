import { ReactFlow, Background, Controls, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useState, useEffect, useMemo, useRef } from "react";
import {
  Check,
  X,
  StopCircle,
  Send,
  Copy,
  GitBranch,
  Play,
  Trash2,
  ShieldAlert,
  AlertTriangle,
} from "lucide-react";
import {
  api,
  type Log,
  type Run,
  type Task,
  type TraceEvent,
  type VerifierResult,
} from "./registry";
import { confirmDialog } from "./desktop";

const badge = (status: string) => (
  <span className={"pill " + status}>{status}</span>
);
const stamp = (date: string) => new Date(date).toLocaleString();

const ACTIVE_RUN_STATUSES = new Set(["queued", "running"]);
const RESUMABLE_RUN_STATUSES = new Set([
  "paused",
  "failed",
  "cancelled",
  "rejected",
]);
const STEERABLE_TASK_STATUSES = new Set([
  "queued",
  "running",
  "retrying",
  "pending",
  "awaiting_approval",
  "paused",
]);

type TabKey = "output" | "traces" | "hitl" | "diff";

export type InspectorProps = {
  run: Run;
  act: (path: string, body?: unknown) => void | Promise<void>;
  busy: boolean;
  liveTraces?: TraceEvent[];
  onDelete?: (runId: string) => void | Promise<void>;
  onRefresh?: () => void;
};

function renderUnifiedDiff(patch: string) {
  const lines = patch.split(/\r?\n/);
  return (
    <pre className="diff-view" data-testid="diff-view">
      {lines.map((line, i) => {
        let cls = "diff-line";
        if (line.startsWith("+++") || line.startsWith("---")) {
          cls += " diff-meta";
        } else if (line.startsWith("@@")) {
          cls += " diff-hunk";
        } else if (line.startsWith("+")) {
          cls += " diff-add";
        } else if (line.startsWith("-")) {
          cls += " diff-del";
        }
        return (
          <div key={i} className={cls}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

function VerifierCard({ v }: { v: VerifierResult }) {
  return (
    <div
      className={"verifier-card " + (v.passed ? "passed" : "failed")}
      data-testid="verifier-card"
    >
      <div className="flex items-center justify-between flex-wrap gap-2">
        <code>{v.argv.join(" ")}</code>
        <div className="flex items-center gap-2">
          <span className={"pill " + (v.passed ? "completed" : "failed")}>
            {v.timed_out
              ? "timed out"
              : v.passed
                ? "passed"
                : `exit ${v.exit_code}`}
          </span>
          <small>{v.duration_ms} ms</small>
        </div>
      </div>
      {v.stdout && (
        <details open={!v.passed}>
          <summary>stdout</summary>
          <pre>{v.stdout}</pre>
        </details>
      )}
      {v.stderr && (
        <details open={!v.passed}>
          <summary>stderr</summary>
          <pre>{v.stderr}</pre>
        </details>
      )}
    </div>
  );
}

async function copyText(text: string): Promise<boolean> {
  if (!navigator.clipboard) return false;
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export default function Inspector({
  run,
  act,
  busy,
  liveTraces = [],
  onDelete,
  onRefresh,
}: InspectorProps) {
  const [events, setEvents] = useState<Log[]>([]);
  const [storedTraces, setStoredTraces] = useState<TraceEvent[]>([]);
  const [selected, pick] = useState("");
  const [tab, setTab] = useState<TabKey>("output");
  const [error, fail] = useState("");
  const [notice, setNotice] = useState("");
  const [taskBusy, setTaskBusy] = useState(false);

  const [traceTaskFilter, setTraceTaskFilter] = useState("");
  const [traceKindFilter, setTraceKindFilter] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const traceEndRef = useRef<HTMLDivElement | null>(null);

  const [rejectReason, setRejectReason] = useState("");
  const [steerNote, setSteerNote] = useState("");
  const [branchName, setBranchName] = useState("");

  const current = run.tasks.find((t) => t.id === selected) ?? run.tasks[0];
  const awaitingTasks = run.tasks.filter((t) => t.status === "awaiting_approval");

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

  const traceKinds = useMemo(
    () => Array.from(new Set(mergedTraces.map((t) => t.kind))).sort(),
    [mergedTraces],
  );

  const filteredTraces = useMemo(
    () =>
      mergedTraces.filter(
        (t) =>
          (!traceTaskFilter || t.task_id === traceTaskFilter) &&
          (!traceKindFilter || t.kind === traceKindFilter),
      ),
    [mergedTraces, traceTaskFilter, traceKindFilter],
  );

  useEffect(() => {
    if (tab === "traces" && autoScroll && traceEndRef.current) {
      traceEndRef.current.scrollIntoView?.({ behavior: "smooth" });
    }
  }, [filteredTraces.length, tab, autoScroll]);

  const depth = (t: Task, seen: string[] = []): number =>
    seen.includes(t.id)
      ? 0
      : Math.max(
          0,
          ...run.tasks
            .filter((x) => t.deps.includes(x.id))
            .map((x) => 1 + depth(x, [...seen, t.id])),
        );
  const counts: Record<number, number> = {};
  const nodes = run.tasks.map((t) => {
    const col = depth(t);
    counts[col] = (counts[col] || 0) + 1;
    return {
      id: t.id,
      data: {
        label: (
          <>
            <b>{t.profile}</b>
            <br />
            {t.provider} · {t.status}
          </>
        ),
      },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: { x: col * 220, y: (counts[col] - 1) * 100 },
      selected: current === t,
    };
  });
  const edges = run.tasks.flatMap((t) =>
    t.deps.map((d) => ({
      id: d + "-" + t.id,
      source: d,
      target: t.id,
      animated: t.status === "running",
    })),
  );

  async function callTaskAction(
    taskId: string,
    suffix: string,
    body?: unknown,
    successMsg?: string,
  ) {
    setTaskBusy(true);
    fail("");
    setNotice("");
    try {
      await api(
        `runs/${encodeURIComponent(run.id)}/tasks/${encodeURIComponent(taskId)}/${suffix}`,
        "POST",
        body,
      );
      if (successMsg) setNotice(successMsg);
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
    await callTaskAction(
      taskId,
      "export-branch",
      { approved: true, branch_name: trimmed },
      `Exported patch to branch "${trimmed}".`,
    );
    setBranchName("");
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
    const ok = await confirmDialog(
      "Resume this run from its last saved checkpoints? Incomplete tasks will execute using provider quota.",
      "Resume run",
    );
    if (!ok) return;
    await act("resume", { approved: true });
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
  const traceText = filteredTraces
    .map(
      (t) =>
        `[#${t.seq}] ${t.created} ${t.task_id || "run"} [${t.kind}] ${JSON.stringify(t.body)}`,
    )
    .join("\n");

  const secretHits = current?.secret_hits ?? [];
  const verifiers = current?.verifiers ?? [];
  const diffPatch = current?.patch ?? "";
  const changedFiles = current?.files ?? [];

  return (
    <div className="stack" data-testid="inspector">
      <article>
        <div className="toolbar">
          {badge(run.status)}
          <small className="mr-auto">
            {run.target} · {stamp(run.created)}
          </small>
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
              <Play /> Resume Run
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
        <h2>{run.objective}</h2>
        {run.workspace && <small>{run.workspace}</small>}
        {run.result && <pre>{run.result}</pre>}
      </article>

      {awaitingTasks.length > 0 && (
        <div className="hitl-banner" role="region" aria-label="Approval required" data-testid="hitl-banner">
          <div className="flex items-center gap-2">
            <ShieldAlert />
            <strong>
              {awaitingTasks.length} task
              {awaitingTasks.length === 1 ? "" : "s"} awaiting human approval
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
                Review {t.id}
              </button>
            ))}
          </div>
        </div>
      )}

      {error && <p role="alert">{error}</p>}
      {notice && (
        <p className="project-notice" role="status">
          {notice}
        </p>
      )}

      <article>
        <h2>Task graph</h2>
        <div style={{ height: 280 }}>
          <ReactFlow
            fitView
            fitViewOptions={{ maxZoom: 1 }}
            nodes={nodes}
            edges={edges}
            nodesDraggable={false}
            nodesConnectable={false}
            onNodeClick={(_, n) => pick(n.id)}
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </article>

      {current && (
        <article className="harness-console">
          <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
            <h2>Harness console</h2>
            <select
              aria-label="Selected task"
              value={current.id}
              onChange={(e) => pick(e.target.value)}
            >
              {run.tasks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.id} · {t.profile} ({t.status})
                </option>
              ))}
            </select>
          </div>

          <div className="inspector-tabs" role="tablist" aria-label="Task inspector tabs">
            {(
              [
                ["output", "Output"],
                ["traces", `Live Traces (${mergedTraces.length})`],
                ["hitl", awaitingTasks.length ? "HITL & Steering (!)" : "HITL & Steering"],
                ["diff", diffPatch || verifiers.length ? "Diff & Verifier *" : "Diff & Verifier"],
              ] as const
            ).map(([key, label]) => (
              <button
                type="button"
                role="tab"
                key={key}
                aria-selected={tab === key}
                className={tab === key ? "tab active" : "tab"}
                data-testid={`inspector-tab-${key}`}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          {tab === "output" && (
            <div className="stack" role="tabpanel" data-testid="panel-output">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2 flex-wrap">
                  {badge(current.status)}
                  <small>
                    {current.provider}
                    {current.model ? ` / ${current.model}` : ""} ·{" "}
                    {current.mode || "read-only"} ·{" "}
                    {current.tokens ?? "Unknown"} tokens (
                    {current.source || "unreported"})
                  </small>
                </div>
                {(current.text || current.error) && (
                  <button
                    type="button"
                    onClick={() => {
                      void copyText(current.error || current.text || "").then(
                        (ok) => ok && setNotice("Output copied."),
                      );
                    }}
                  >
                    <Copy /> Copy
                  </button>
                )}
              </div>

              {current.error && (
                <div role="alert" data-testid="task-error-banner">
                  {current.error}
                </div>
              )}

              <div>
                <strong>Skill manifest</strong>
                {current.manifest && current.manifest.length > 0 ? (
                  <ul className="manifest-list">
                    {current.manifest.map((item) => (
                      <li key={item.id}>
                        <span className="pill">{item.id}</span> · v
                        {String(item.version)} · {item.mode}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>
                    <small>No skills applied.</small>
                  </p>
                )}
              </div>

              {current.text ? (
                <pre>{current.text}</pre>
              ) : (
                !current.error && (
                  <p>
                    <small>No output recorded yet.</small>
                  </p>
                )
              )}
            </div>
          )}

          {tab === "traces" && (
            <div className="stack" role="tabpanel" data-testid="panel-traces">
              <div className="toolbar justify-start">
                <select
                  aria-label="Filter traces by task"
                  value={traceTaskFilter}
                  onChange={(e) => setTraceTaskFilter(e.target.value)}
                >
                  <option value="">All tasks</option>
                  {run.tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter traces by kind"
                  value={traceKindFilter}
                  onChange={(e) => setTraceKindFilter(e.target.value)}
                >
                  <option value="">All kinds</option>
                  {traceKinds.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
                <label className="inline-flex items-center gap-1.5 ml-auto">
                  <input
                    type="checkbox"
                    checked={autoScroll}
                    onChange={(e) => setAutoScroll(e.target.checked)}
                  />
                  <small>Auto-scroll</small>
                </label>
                <button
                  type="button"
                  disabled={!filteredTraces.length}
                  onClick={() => {
                    void copyText(traceText).then(
                      (ok) => ok && setNotice("Traces copied."),
                    );
                  }}
                >
                  <Copy /> Copy
                </button>
              </div>
              <div className="trace-console" data-testid="trace-console">
                {filteredTraces.length === 0 ? (
                  <small>No trace events matching the filter.</small>
                ) : (
                  filteredTraces.map((ev) => (
                    <div className={"trace-line kind-" + ev.kind} key={ev.seq}>
                      <span className="trace-seq">#{ev.seq}</span>
                      <span className="pill">{ev.kind}</span>
                      <small>{ev.task_id || "run"}</small>
                      <small>{new Date(ev.created).toLocaleTimeString()}</small>
                      <code>{JSON.stringify(ev.body)}</code>
                    </div>
                  ))
                )}
                <div ref={traceEndRef} />
              </div>
            </div>
          )}

          {tab === "hitl" && (
            <div className="stack" role="tabpanel" data-testid="panel-hitl">
              <div className="flex items-center gap-2">
                <strong>Task: {current.id}</strong>
                {badge(current.status)}
              </div>

              {current.status === "awaiting_approval" && (
                <div className="hitl-controls" data-testid="hitl-approval-controls">
                  <p>
                    This task is paused at a human-in-the-loop gate. Approve to
                    continue or reject with an optional reason.
                  </p>
                  <label>
                    Rejection reason (optional)
                    <input
                      value={rejectReason}
                      placeholder="Explain what should be changed…"
                      onChange={(e) => setRejectReason(e.target.value)}
                    />
                  </label>
                  <div className="toolbar justify-start">
                    <button
                      type="button"
                      className="primary"
                      disabled={taskBusy || busy}
                      data-testid="task-approve-btn"
                      onClick={() =>
                        void callTaskAction(
                          current.id,
                          "approve",
                          undefined,
                          `Approved task "${current.id}".`,
                        )
                      }
                    >
                      <Check /> Approve Task
                    </button>
                    <button
                      type="button"
                      disabled={taskBusy || busy}
                      data-testid="task-reject-btn"
                      onClick={() =>
                        void callTaskAction(
                          current.id,
                          "reject",
                          rejectReason.trim()
                            ? { reason: rejectReason.trim() }
                            : {},
                          `Rejected task "${current.id}".`,
                        ).then(() => setRejectReason(""))
                      }
                    >
                      <X /> Reject Task
                    </button>
                  </div>
                </div>
              )}

              {STEERABLE_TASK_STATUSES.has(current.status) ? (
                <div className="stack">
                  <label>
                    Steering note
                    <textarea
                      rows={3}
                      value={steerNote}
                      placeholder="Provide corrective guidance for this task…"
                      onChange={(e) => setSteerNote(e.target.value)}
                    />
                  </label>
                  <div className="toolbar justify-start">
                    <button
                      type="button"
                      className="primary"
                      disabled={taskBusy || busy || !steerNote.trim()}
                      data-testid="task-steer-btn"
                      onClick={() =>
                        void callTaskAction(
                          current.id,
                          "steer",
                          { note: steerNote.trim() },
                          `Steering note sent to "${current.id}".`,
                        ).then(() => setSteerNote(""))
                      }
                    >
                      <Send /> Send Steering Note
                    </button>
                    <button
                      type="button"
                      disabled={taskBusy || busy}
                      data-testid="task-cancel-btn"
                      onClick={() =>
                        void callTaskAction(
                          current.id,
                          "cancel",
                          undefined,
                          `Cancelled task "${current.id}".`,
                        )
                      }
                    >
                      <StopCircle /> Cancel Task
                    </button>
                  </div>
                </div>
              ) : (
                <p>
                  <small>
                    Task is in terminal state "{current.status}". Steering and
                    task cancellation are only available for active or waiting
                    tasks.
                  </small>
                </p>
              )}
            </div>
          )}

          {tab === "diff" && (
            <div className="stack" role="tabpanel" data-testid="panel-diff">
              {secretHits.length > 0 && (
                <div role="alert" className="flex items-start gap-2" data-testid="secret-hits-banner">
                  <AlertTriangle />
                  <div>
                    <strong>Potential secrets detected in diff</strong>
                    <div>{secretHits.join(", ")}</div>
                  </div>
                </div>
              )}

              <div>
                <strong>Changed files ({changedFiles.length})</strong>
                {changedFiles.length > 0 ? (
                  <ul className="manifest-list">
                    {changedFiles.map((f) => (
                      <li key={f}>
                        <code>{f}</code>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>
                    <small>No file changes recorded for this task.</small>
                  </p>
                )}
              </div>

              {diffPatch ? (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <strong>Unified diff</strong>
                    <button
                      type="button"
                      onClick={() => {
                        void copyText(diffPatch).then(
                          (ok) => ok && setNotice("Diff copied."),
                        );
                      }}
                    >
                      <Copy /> Copy diff
                    </button>
                  </div>
                  {renderUnifiedDiff(diffPatch)}
                  {run.workspace && (
                    <div className="export-branch-form">
                      <label className="flex-1">
                        Export to Git branch
                        <input
                          value={branchName}
                          placeholder="feat/centrale-task-patch"
                          aria-label="Export branch name"
                          onChange={(e) => setBranchName(e.target.value)}
                        />
                      </label>
                      <button
                        type="button"
                        className="primary"
                        disabled={taskBusy || busy || !branchName.trim()}
                        data-testid="export-branch-btn"
                        onClick={() => void handleExportBranch(current.id)}
                      >
                        <GitBranch /> Export Branch
                      </button>
                    </div>
                  )}
                </>
              ) : (
                <p>
                  <small>No patch captured for this task.</small>
                </p>
              )}

              <div>
                <strong>Verifier results ({verifiers.length})</strong>
                {verifiers.length > 0 ? (
                  <div className="stack mt-2">
                    {verifiers.map((v, i) => (
                      <VerifierCard key={i} v={v} />
                    ))}
                  </div>
                ) : (
                  <p>
                    <small>No verifier commands ran for this task.</small>
                  </p>
                )}
              </div>
            </div>
          )}
        </article>
      )}

      <article>
        <details>
          <summary>Session events ({events.length})</summary>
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
