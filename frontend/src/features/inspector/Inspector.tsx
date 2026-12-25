import { ReactFlow, Background, Controls, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useState, useEffect, useMemo } from "react";
import { Check, X, StopCircle, Play, Trash2, ShieldAlert } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { Log, Run, Task, TraceEvent } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import { ErrorState } from "../../ui/States";
import { Tabs, TabPanel } from "../../ui/Tabs";
import DiffTab from "./DiffTab";
import HitlTab from "./HitlTab";
import OutputTab from "./OutputTab";
import TracesTab from "./TracesTab";
const stamp = (date: string) => new Date(date).toLocaleString();

const ACTIVE_RUN_STATUSES = new Set(["queued", "running"]);
const RESUMABLE_RUN_STATUSES = new Set([
  "paused",
  "failed",
  "cancelled",
  "rejected",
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

  const [rejectReason, setRejectReason] = useState("");
  const [steerNote, setSteerNote] = useState("");
  const [branchName, setBranchName] = useState("");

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
  const diffPatch = current?.patch ?? "";
  const verifiers = current?.verifiers ?? [];
  const copy = (value: string, done: string) =>
    void copyText(value).then((ok) => ok && setNotice(done));

  return (
    <div className="stack" data-testid="inspector">
      <article>
        <div className="toolbar">
          <StatusBadge status={run.status} />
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
        <div
          className="hitl-banner"
          role="region"
          aria-label="Approval required"
          data-testid="hitl-banner"
        >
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

      <ErrorState message={error} />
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

          <Tabs<TabKey>
            id="inspector"
            label="Task inspector tabs"
            active={tab}
            onChange={setTab}
            items={[
              { key: "output", label: "Output" },
              { key: "traces", label: `Live Traces (${mergedTraces.length})` },
              {
                key: "hitl",
                label: awaitingTasks.length
                  ? "HITL & Steering (!)"
                  : "HITL & Steering",
              },
              {
                key: "diff",
                label:
                  diffPatch || verifiers.length
                    ? "Diff & Verifier *"
                    : "Diff & Verifier",
              },
            ]}
          />
          <TabPanel id="inspector" tab="output" active={tab}>
            <OutputTab current={current} copy={copy} />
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
            />
          </TabPanel>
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
