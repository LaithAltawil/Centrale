import type { TraceEvent } from "../../api/types";

/** The reply so far and the latest tool call, from a turn's live traces. */
export function liveOutput(traces: TraceEvent[], taskId: string) {
  // Some tools report one message several times as it grows: keep the latest.
  const parts = new Map<string, string>();
  let tool = "";
  let joined = "";
  for (const trace of traces) {
    if (trace.task_id !== taskId) continue;
    const { text, data } = trace.body as {
      text?: unknown;
      data?: { id?: unknown; event?: unknown };
    };
    if (typeof text !== "string" || !text) continue;
    if (trace.kind === "tool_call") tool = text;
    if (trace.kind !== "message") continue;
    if (data?.event === "delta") joined += text;
    // A final result repeats the whole answer.
    else if (data?.event === "result") {
      parts.clear();
      joined = "";
      parts.set("result", text);
    } else parts.set(String(data?.id ?? trace.seq), text);
  }
  const text = joined || [...parts.values()].join("\n\n");
  // Links into the private copy. The finished answer has them removed as well.
  return {
    tool,
    text: text.replace(/\[([^\]\n]+)\]\(file:[^)\n]*\)?/g, "$1"),
  };
}
