import { ArrowUpRight, X } from "lucide-react";
import type { AppState, Preview } from "../../api/types";
import Brief from "./Brief";
import { agentName, modeLabel } from "../../ui/status";
import { providerName } from "../providers/names";
import {
  isStartingPick,
  jobName,
  modelName,
  whyPicked,
} from "../strengths/resolve";

const commands = (list: string[][]) =>
  list.map((argv) => argv.join(" ")).join("; ");

function why(task: Preview["tasks"][number], size: string) {
  if (size === "best" && task.picked)
    return `The ${jobName(task.picked.job)} step.`;
  if (size === "workflow") return "A step in your workflow.";
  if (task.id === "review")
    return size === "full"
      ? "Checks and combines the team's results."
      : "A second agent checks the work and says approve or ask for changes.";
  if (size === "full") return "A team member working on your objective.";
  return task.mode === "workspace-write"
    ? "Does the work, editing a separate copy of the project."
    : "Reads the project and reports back. Changes nothing.";
}

export default function RunPreview({
  preview,
  state,
  size,
  fixRounds,
  busy,
  onDismiss,
  onLaunch,
}: {
  preview: Preview;
  state: AppState;
  size: string;
  fixRounds: number;
  busy: boolean;
  onDismiss: () => void;
  onLaunch: () => void;
}) {
  return (
    <article data-testid="run-preview">
      <div className="flex items-center justify-between gap-2">
        <h2>Review the plan</h2>
        <button
          type="button"
          aria-label="Dismiss preview"
          data-testid="dismiss-preview-btn"
          onClick={onDismiss}
        >
          <X /> Dismiss
        </button>
      </div>
      <p>
        Budget: {preview.budget.toLocaleString()} tokens across{" "}
        {preview.tasks.length} {preview.tasks.length === 1 ? "step" : "steps"}
      </p>
      {fixRounds > 0 && (
        <p>
          If the reviewer asks for changes, one fix step and one more review can
          be added. This uses more tokens.
        </p>
      )}
      <Brief preview={preview} />
      {preview.tasks.map((task) => (
        <div className="plan-step" key={task.id}>
          <b>
            {agentName(task)} · {providerName(task.provider)} ·{" "}
            {task.model || "default model"}
          </b>
          <small>{why(task, size)}</small>
          {task.picked && (
            <div className="picked">
              Model picked automatically:{" "}
              {whyPicked(
                task.picked,
                isStartingPick(
                  state.strengths?.find((s) => s.id === task.picked!.job),
                ),
              )}
              .
              {task.picked.skipped.map((s) => (
                <small key={s.model} className="auto-pick">
                  Skipped {modelName(state, s.model)}: {s.reason}
                </small>
              ))}
            </div>
          )}
          <dl>
            <dt>Mode</dt>
            <dd>{modeLabel(task.mode)}</dd>
            <dt>Setup</dt>
            <dd>
              {task.setup_command?.length
                ? task.setup_command.join(" ")
                : "None"}
            </dd>
            <dt>Checks</dt>
            <dd>
              {task.verify_commands?.length
                ? commands(task.verify_commands)
                : "None"}
            </dd>
            {task.limit !== undefined && (
              <>
                <dt>Token limit</dt>
                <dd>{task.limit.toLocaleString()}</dd>
              </>
            )}
          </dl>
          <details>
            <summary>Skills and instructions</summary>
            <p>Effective skills</p>
            {task.manifest.length ? (
              <ul>
                {task.manifest.map((skill) => (
                  <li key={skill.id}>
                    {skill.id} · v{String(skill.version)} · {skill.mode}
                  </li>
                ))}
              </ul>
            ) : (
              <small>No skills</small>
            )}
            <details>
              <summary>Instructions before dependency results</summary>
              <pre>
                {preview.brief && task.prompt.startsWith(preview.brief)
                  ? task.prompt.slice(preview.brief.length).trimStart()
                  : task.prompt}
              </pre>
            </details>
          </details>
        </div>
      ))}
      <button
        type="button"
        className="primary"
        disabled={busy}
        data-testid="launch-run-btn"
        onClick={onLaunch}
      >
        Start run <ArrowUpRight />
      </button>
    </article>
  );
}
