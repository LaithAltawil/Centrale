import { Check, X, StopCircle, Send } from "lucide-react";
import type { Task } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";

const STEERABLE_TASK_STATUSES = new Set([
  "queued",
  "running",
  "retrying",
  "pending",
  "awaiting_approval",
  "paused",
]);

export default function HitlTab({
  current,
  busy,
  taskBusy,
  rejectReason,
  setRejectReason,
  steerNote,
  setSteerNote,
  callTaskAction,
}: {
  current: Task;
  busy: boolean;
  taskBusy: boolean;
  rejectReason: string;
  setRejectReason: (value: string) => void;
  steerNote: string;
  setSteerNote: (value: string) => void;
  callTaskAction: (
    taskId: string,
    suffix: string,
    body?: unknown,
    successMsg?: string,
  ) => Promise<void>;
}) {
  return (
    <>
      <div className="flex items-center gap-2">
        <strong>Task: {current.id}</strong>
        <StatusBadge status={current.status} />
      </div>

      {current.status === "awaiting_approval" && (
        <div className="hitl-controls" data-testid="hitl-approval-controls">
          <p>
            This task is paused at a human-in-the-loop gate. Approve to continue
            or reject with an optional reason.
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
                  rejectReason.trim() ? { reason: rejectReason.trim() } : {},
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
            Task is in terminal state "{current.status}". Steering and task
            cancellation are only available for active or waiting tasks.
          </small>
        </p>
      )}
    </>
  );
}
