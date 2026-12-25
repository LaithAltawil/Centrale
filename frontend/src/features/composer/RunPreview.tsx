import { ArrowUpRight, X } from "lucide-react";
import type { Preview } from "../../api/types";
import { providerName } from "../providers/names";

export default function RunPreview({
  preview,
  busy,
  onDismiss,
  onLaunch,
}: {
  preview: Preview;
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
      {preview.tasks.map((task) => (
        <details key={task.id}>
          <summary>
            {task.profile} · {providerName(task.provider)} ·{" "}
            {task.model || "default model"}
          </summary>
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
            <pre>{task.prompt}</pre>
          </details>
        </details>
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
