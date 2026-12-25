import { ArrowUpRight, X } from "lucide-react";
import type { Preview } from "../../api/types";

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
        <h2>Run preview</h2>
        <button
          type="button"
          aria-label="Dismiss preview"
          data-testid="dismiss-preview-btn"
          onClick={onDismiss}
        >
          <X /> Dismiss
        </button>
      </div>
      <p>Token budget · {preview.budget}</p>
      {preview.tasks.map((task) => (
        <details key={task.id}>
          <summary>
            {task.profile} · {task.provider} · {task.model || "CLI default"}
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
        Launch run <ArrowUpRight />
      </button>
    </article>
  );
}
