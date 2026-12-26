import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Task, TaskContext } from "../../api/types";
import { providerName } from "../providers/names";
import { stepName } from "../../ui/status";

/** Exactly what was sent to the model in the step's last attempt. */
export default function ContextTab({
  runId,
  current,
  tasks,
}: {
  runId: string;
  current: Task;
  tasks: Task[];
}) {
  const [data, setData] = useState<TaskContext | null>();

  useEffect(() => {
    let active = true;
    setData(undefined);
    api<TaskContext>(
      `runs/${encodeURIComponent(runId)}/tasks/${encodeURIComponent(current.id)}/context`,
    )
      .then((r) => active && setData(typeof r?.brief === "string" ? r : null))
      .catch(() => active && setData(null));
    return () => {
      active = false;
    };
  }, [runId, current.id, current.status]);

  if (data === undefined) return <p role="status">Loading…</p>;
  if (data === null || !(data.brief || data.direct || data.handovers.length))
    return (
      <p>
        Nothing is recorded for this step. It has not started yet, or the run
        was made before this was kept.
      </p>
    );
  const name = (id: string) => {
    const task = tasks.find((t) => t.id === id);
    return task ? stepName(task) : id;
  };
  return (
    <>
      {data.truncated && (
        <p className="cut" role="status">
          Some of this was cut to fit the size limit. The step saw only what is
          shown here.
        </p>
      )}
      <details>
        <summary>
          Shared brief ({data.brief.length.toLocaleString()} characters)
        </summary>
        <pre>{data.brief}</pre>
      </details>
      <div>
        <strong>Handover notes it received</strong>
        {data.handovers.length ? (
          data.handovers.map((h) => (
            <div className="received" key={h.step}>
              <small>
                From {name(h.step)} · {providerName(h.provider)}
              </small>
              <pre>{h.text}</pre>
            </div>
          ))
        ) : (
          <p>
            <small>None.</small>
          </p>
        )}
      </div>
      <div>
        <strong>Direct output of the steps before it</strong>
        {data.direct ? (
          <pre>{data.direct}</pre>
        ) : (
          <p>
            <small>None.</small>
          </p>
        )}
      </div>
    </>
  );
}
