import type { Run, Task } from "../../api/types";

export const isActive = (status: string) =>
  status === "queued" || status === "running";

export function turnState(run: Run, task: Task) {
  if (task.status === "completed" || task.status === "approved") return "done";
  if (task.status === "failed" || task.status === "blocked") return "failed";
  if (task.status === "cancelled" || task.status === "paused") return "stopped";
  if (isActive(run.status)) return "working";
  return run.status === "failed" ? "failed" : "stopped";
}
