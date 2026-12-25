import { useEffect, useMemo, useRef } from "react";
import { Copy } from "lucide-react";
import type { Run, TraceEvent } from "../../api/types";

export default function TracesTab({
  run,
  traces,
  taskFilter: traceTaskFilter,
  setTaskFilter: setTraceTaskFilter,
  kindFilter: traceKindFilter,
  setKindFilter: setTraceKindFilter,
  autoScroll,
  setAutoScroll,
  copy,
}: {
  run: Run;
  traces: TraceEvent[];
  taskFilter: string;
  setTaskFilter: (value: string) => void;
  kindFilter: string;
  setKindFilter: (value: string) => void;
  autoScroll: boolean;
  setAutoScroll: (value: boolean) => void;
  copy: (text: string, notice: string) => void;
}) {
  const traceEndRef = useRef<HTMLDivElement | null>(null);
  const traceKinds = useMemo(
    () => Array.from(new Set(traces.map((t) => t.kind))).sort(),
    [traces],
  );
  const filteredTraces = useMemo(
    () =>
      traces.filter(
        (t) =>
          (!traceTaskFilter || t.task_id === traceTaskFilter) &&
          (!traceKindFilter || t.kind === traceKindFilter),
      ),
    [traces, traceTaskFilter, traceKindFilter],
  );
  useEffect(() => {
    if (autoScroll && traceEndRef.current) {
      traceEndRef.current.scrollIntoView?.({ behavior: "smooth" });
    }
  }, [filteredTraces.length, autoScroll]);
  const traceText = filteredTraces
    .map(
      (t) =>
        `[#${t.seq}] ${t.created} ${t.task_id || "run"} [${t.kind}] ${JSON.stringify(t.body)}`,
    )
    .join("\n");
  return (
    <>
      <div className="toolbar justify-start">
        <select
          aria-label="Filter traces by task"
          value={traceTaskFilter}
          onChange={(e) => setTraceTaskFilter(e.target.value)}
        >
          <option value="">All tasks</option>
          {run.tasks.map((t) => (
            <option key={t.id} value={t.id}>
              {t.id}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter traces by kind"
          value={traceKindFilter}
          onChange={(e) => setTraceKindFilter(e.target.value)}
        >
          <option value="">All kinds</option>
          {traceKinds.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
        <label className="inline-flex items-center gap-1.5 ml-auto">
          <input
            type="checkbox"
            checked={autoScroll}
            onChange={(e) => setAutoScroll(e.target.checked)}
          />
          <small>Auto-scroll</small>
        </label>
        <button
          type="button"
          disabled={!filteredTraces.length}
          onClick={() => copy(traceText, "Traces copied.")}
        >
          <Copy /> Copy
        </button>
      </div>
      <div className="trace-console" data-testid="trace-console">
        {filteredTraces.length === 0 ? (
          <small>No trace events matching the filter.</small>
        ) : (
          filteredTraces.map((ev) => (
            <div className={"trace-line kind-" + ev.kind} key={ev.seq}>
              <span className="trace-seq">#{ev.seq}</span>
              <span className="pill">{ev.kind}</span>
              <small>{ev.task_id || "run"}</small>
              <small>{new Date(ev.created).toLocaleTimeString()}</small>
              <code>{JSON.stringify(ev.body)}</code>
            </div>
          ))
        )}
        <div ref={traceEndRef} />
      </div>
    </>
  );
}
