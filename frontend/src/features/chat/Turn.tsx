import { useState } from "react";
import { RotateCcw } from "lucide-react";
import type { Run, Task, TraceEvent } from "../../api/types";
import { agentName } from "../../ui/status";
import DiffView from "../inspector/DiffView";
import { providerName } from "../providers/names";
import { liveOutput } from "./live";
import Reply from "./Reply";
import { turnState } from "./state";

function Changes({ task }: { task: Task }) {
  const [open, setOpen] = useState(false);
  const files = task.files ?? [];
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Changed {files.length} {files.length === 1 ? "file" : "files"}
      </summary>
      {open && (
        <DiffView patch={task.patch ?? ""} files={files} comments={[]} />
      )}
    </details>
  );
}

function Checks({ task }: { task: Task }) {
  const all = task.verifiers ?? [];
  const failed = all.filter((v) => !v.passed).length;
  return (
    <details>
      <summary className={failed ? "chat-bad" : "chat-ok"}>
        {failed
          ? `${failed} of ${all.length} checks failed`
          : `Checks passed (${all.length})`}
      </summary>
      <ul>
        {all.map((v, i) => (
          <li key={i}>
            <code>{v.argv.join(" ")}</code> {v.passed ? "passed" : "failed"}
            {!v.passed && (v.stderr || v.stdout) && (
              <pre>{v.stderr || v.stdout}</pre>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function Turn({
  run,
  task,
  first,
  traces,
  onRetry,
}: {
  run: Run;
  task: Task;
  first: boolean;
  traces: TraceEvent[];
  /** Given for the latest turn only. */
  onRetry?: () => void;
}) {
  const state = turnState(run, task);
  const live =
    state === "working" ? liveOutput(traces, task.id) : { text: "", tool: "" };
  const text = live.text || task.text || "";
  const message = task.message ?? (first ? run.objective : "");
  return (
    <div className="chat-turn">
      {message && (
        <div className="chat-message">
          <span className="sr-only">You: </span>
          {message}
        </div>
      )}
      {!first && task.continued === "history" && (
        <small>New session: it received the written history.</small>
      )}
      <div className="chat-answer">
        <small>
          <b>{agentName(task)}</b> · {providerName(task.provider)}
        </small>
        {text && <Reply text={text} />}
        {state === "working" && (
          <small>
            Working…
            {live.tool && (
              <>
                {" "}
                Latest tool: <code>{live.tool}</code>
              </>
            )}
          </small>
        )}
        {state === "failed" && <p className="chat-bad">Failed. {task.error}</p>}
        {state === "stopped" && (
          <small>Stopped.{task.error ? ` ${task.error}` : ""}</small>
        )}
        {(state === "failed" || state === "stopped") && onRetry && (
          <button type="button" onClick={onRetry}>
            <RotateCcw /> Retry
          </button>
        )}
        {!!task.files?.length && <Changes task={task} />}
        {!!task.verifiers?.length && <Checks task={task} />}
        {task.source === "measured" && !!task.tokens && (
          <small>{task.tokens.toLocaleString()} tokens</small>
        )}
      </div>
    </div>
  );
}
