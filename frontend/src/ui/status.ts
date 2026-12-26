const names: Record<string, string> = {
  queued: "Queued",
  pending: "Waiting",
  running: "Running",
  retrying: "Retrying",
  awaiting_approval: "Needs approval",
  paused: "Paused",
  completed: "Finished",
  approved: "Approved",
  failed: "Failed",
  rejected: "Rejected",
  cancelled: "Cancelled",
  blocked: "Blocked",
};
export const statusLabel = (status: string) => names[status] ?? status;

export const modeLabel = (mode?: string) =>
  mode === "workspace-write" ? "Can edit files" : "Read only";

type Step = {
  name?: string;
  profile: string;
  status: string;
  origin?: string;
  round?: number;
  is_review?: boolean;
  verdict?: string;
};

/** Runs saved by older versions have no name. */
export const agentName = (step: { profile: string; name?: string }) =>
  step.name || step.profile;

/** Fix and follow-up steps are named after their round, not their agent. */
export function stepName(step: Step) {
  const kind =
    step.origin === "fix"
      ? "Fix"
      : step.origin === "follow_up"
        ? "Follow-up"
        : "";
  if (!kind) return agentName(step);
  return `${kind} ${step.round ?? 1}${step.is_review ? " review" : ""}`;
}

/** Empty unless a review finished. Anything but a clear verdict is not approval. */
export function verdictLabel(step: Step) {
  if (!step.is_review || step.status !== "completed") return "";
  if (step.verdict === "approve") return "Approved";
  return step.verdict === "changes" ? "Changes requested" : "No clear verdict";
}

export const verdictTone = (step: Step) =>
  step.verdict === "approve"
    ? "completed"
    : step.verdict === "changes"
      ? "paused"
      : "queued";
