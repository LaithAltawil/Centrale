import { Copy } from "lucide-react";
import type { Entry, Task } from "../../api/types";
import Handover from "./Handover";
import { providerName } from "../providers/names";
import { modeLabel, verdictLabel, verdictTone } from "../../ui/status";
import StatusBadge from "../../ui/StatusBadge";
import { EmptyState } from "../../ui/States";

export default function OutputTab({
  current,
  copy,
  project,
  onSaved,
}: {
  current: Task;
  copy: (text: string, notice: string) => void;
  project?: Entry;
  onSaved: () => void;
}) {
  return (
    <>
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-2 flex-wrap">
          <StatusBadge status={current.status} />
          {verdictLabel(current) && (
            <span className={"pill " + verdictTone(current)}>
              {verdictLabel(current)}
            </span>
          )}
          <small>
            {providerName(current.provider)}
            {current.model ? ` / ${current.model}` : ""} ·{" "}
            {modeLabel(current.mode)} · {current.tokens ?? "Unknown"} tokens (
            {current.source || "unreported"})
          </small>
        </div>
        {(current.text || current.error) && (
          <button
            type="button"
            onClick={() =>
              copy(current.error || current.text || "", "Output copied.")
            }
          >
            <Copy /> Copy
          </button>
        )}
      </div>

      {current.error && (
        <div role="alert" data-testid="task-error-banner">
          {current.error}
        </div>
      )}

      {current.handover && (
        <Handover
          handover={current.handover}
          project={project}
          onSaved={onSaved}
        />
      )}

      <div>
        <strong>Skills used</strong>
        {current.manifest && current.manifest.length > 0 ? (
          <ul className="manifest-list">
            {current.manifest.map((item) => (
              <li key={item.id}>
                <span className="pill">{item.id}</span> · v
                {String(item.version)} · {item.mode}
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>
            <small>No skills applied.</small>
          </EmptyState>
        )}
      </div>

      {current.text ? (
        <pre>{current.text}</pre>
      ) : (
        !current.error && (
          <p>
            <small>No output recorded yet.</small>
          </p>
        )
      )}
    </>
  );
}
