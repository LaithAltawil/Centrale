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
