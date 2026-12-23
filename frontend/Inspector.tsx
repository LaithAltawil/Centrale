import { ReactFlow, Background, Controls, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useState, useEffect } from "react";
import { api } from "./registry";
import type { Run, Task, Log } from "./main";
const badge = (status: string) => (
  <span className={"pill " + status}>{status}</span>
);
const stamp = (date: string) => new Date(date).toLocaleString();

export default function Inspector({
  run,
  act,
  busy,
}: {
  run: Run;
  act: (path: string) => void;
  busy: boolean;
}) {
  const [events, set] = useState<Log[]>([]),
    [selected, pick] = useState(""),
    [error, fail] = useState("");
  const current = run.tasks.find((t) => t.id === selected) ?? run.tasks[0];
  useEffect(() => {
    let active = true;
    api("runs/" + run.id + "/events")
      .then((data) => {
        if (active) {
          set(data);
          fail("");
        }
      })
      .catch((e) => active && fail(String(e)));
    return () => {
      active = false;
    };
  }, [run]);
  const depth = (t: Task, seen: string[] = []): number =>
    seen.includes(t.id)
      ? 0
      : Math.max(
          0,
          ...run.tasks
            .filter((x) => t.deps.includes(x.id))
            .map((x) => 1 + depth(x, [...seen, t.id])),
        );
  const counts: Record<number, number> = {};
  const nodes = run.tasks.map((t) => {
    const col = depth(t);
    counts[col] = (counts[col] || 0) + 1;
    return {
      id: t.id,
      data: {
        label: (
          <>
            <b>{t.profile}</b>
            <br />
            {t.provider} · {t.status}
          </>
        ),
      },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: { x: col * 220, y: counts[col] * 100 },
      selected: current === t,
    };
  });
  const edges = run.tasks.flatMap((t) =>
    t.deps.map((d) => ({
      id: d + "-" + t.id,
      source: d,
      target: t.id,
      animated: t.status === "running",
    })),
  );
  return (
    <div className="stack">
      <article>
        <div className="toolbar">
          {badge(run.status)}
          <small className="mr-auto">
            {run.target} · {stamp(run.created)}
          </small>
          {["queued", "running", "paused"].includes(run.status) && (
            <button disabled={busy} onClick={() => act("cancel")}>
              Cancel
            </button>
          )}
          {["completed", "succeeded", "awaiting_approval"].includes(
            run.status,
          ) &&
            ["reject", "approve"].map((action) => (
              <button
                disabled={busy}
                key={action}
                onClick={() => confirm(action + " this result?") && act(action)}
              >
                {action}
              </button>
            ))}
        </div>
        <h2>{run.objective}</h2>
        <small>{run.workspace}</small>
        <pre>{run.result}</pre>
      </article>
      <article>
        <h2>Task graph</h2>
        <div style={{ height: 280 }}>
          <ReactFlow
            key={nodes.length}
            fitView
            fitViewOptions={{ maxZoom: 1 }}
            nodes={nodes}
            edges={edges}
            nodesDraggable={false}
            nodesConnectable={false}
            onNodeClick={(_, n) => pick(n.id)}
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </article>
      {current && (
        <article>
          <h2>Task inspector</h2>
          <select value={current.id} onChange={(e) => pick(e.target.value)}>
            {run.tasks.map((t) => (
              <option key={t.id} value={t.id}>
                {t.id} · {t.profile}
              </option>
            ))}
          </select>
          <p>
            {current.provider} · {current.status} ·{" "}
            {current.tokens ?? "Unknown"} tokens (
            {current.source || "unreported"})
          </p>
          <b>Skill manifest</b>
          <pre>{JSON.stringify(current.manifest ?? [], null, 2)}</pre>
          <pre>{current.error || current.text}</pre>
        </article>
      )}
      <article>
        <h2>Session events</h2>
        {error && <p role="alert">{error}</p>}
        {events.map((e, i) => (
          <details key={i}>
            <summary>
              {stamp(e.created)} · {e.task} · {e.status}
            </summary>
            <pre>{JSON.stringify(e.data, null, 2)}</pre>
          </details>
        ))}
      </article>
    </div>
  );
}
