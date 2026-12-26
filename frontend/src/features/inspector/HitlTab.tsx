import { Check, X, StopCircle, Send } from "lucide-react";
import type { Task } from "../../api/types";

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
    successMsg?: string | ((result: unknown) => string),
  ) => Promise<void>;
}) {
  return (
    <>
      {current.status === "awaiting_approval" && (
        <div className="hitl-controls" data-testid="hitl-approval-controls">
          <p>
            This step is waiting for you. Approve it to continue, or reject it
            and say why.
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
              <Check /> Approve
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
              <X /> Reject
            </button>
          </div>
        </div>
      )}

      {STEERABLE_TASK_STATUSES.has(current.status) ? (
        <div className="stack">
          <label>
            Guidance for this step
            <textarea
              rows={3}
              value={steerNote}
              placeholder="Provide corrective guidance for this step…"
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
                  (result) =>
                    (result as { applies_to?: string } | null)?.applies_to ===
                    "next_attempt"
                      ? "This step is already running. It will only see your guidance if it retries."
                      : "Guidance saved. The step will see it when it starts.",
                ).then(() => setSteerNote(""))
              }
            >
              <Send /> Send guidance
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
              <StopCircle /> Cancel step
            </button>
          </div>
        </div>
      ) : (
        <p>
          <small>
            This step has ended. You can only guide or cancel steps that are
            waiting or running.
          </small>
        </p>
      )}
    </>
  );
}
