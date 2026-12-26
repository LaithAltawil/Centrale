import { useMemo } from "react";
import { ChevronRight, Search, Trash2 } from "lucide-react";
import { confirmDialog } from "../../api/desktop";
import type { Run } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import { statusLabel } from "../../ui/status";
import { EmptyState } from "../../ui/States";

const ACTIVE_RUN_STATUSES = new Set(["queued", "running"]);
const stamp = (date: string) => new Date(date).toLocaleString();

export type SessionFilter = { query: string; status: string };

export default function SessionList({
  runs: all,
  targetName,
  limit,
  busy,
  offset,
  setOffset,
  filter,
  setFilter,
  onOpen,
  onViewAll,
  onDelete,
}: {
  runs: Run[];
  targetName: (id: string) => string;
  limit?: number;
  busy: boolean;
  offset: number;
  setOffset: (offset: number) => void;
  filter: SessionFilter;
  setFilter: (filter: SessionFilter) => void;
  onOpen: (runId: string) => void;
  onViewAll: () => void;
  onDelete: (runId: string) => Promise<void>;
}) {
  const sessionQuery = filter.query,
    sessionStatus = filter.status;
  const setSessionQuery = (query: string) => setFilter({ ...filter, query });
  const setSessionStatus = (status: string) => setFilter({ ...filter, status });
  const runs = useMemo(
    () => [...all].sort((a, b) => b.created.localeCompare(a.created)),
    [all],
  );
  const filteredRuns = useMemo(() => {
    const q = sessionQuery.trim().toLowerCase();
    return runs.filter(
      (r) =>
        (!sessionStatus || r.status === sessionStatus) &&
        (!q ||
          r.objective.toLowerCase().includes(q) ||
          targetName(r.target).toLowerCase().includes(q) ||
          r.id.toLowerCase().includes(q)),
    );
  }, [runs, sessionQuery, sessionStatus, targetName]);

  const shown = limit ? runs.slice(0, limit) : filteredRuns;
  return (
    <article>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h2>{limit ? "Recent runs" : "All runs"}</h2>
        {limit && (
          <button onClick={onViewAll}>
            View all
            <ChevronRight />
          </button>
        )}
      </div>
      {!limit && (
        <div className="toolbar justify-start mt-3">
          <div className="library-search">
            <Search />
            <input
              type="search"
              aria-label="Search runs"
              placeholder="Search runs…"
              value={sessionQuery}
              onChange={(e) => setSessionQuery(e.target.value)}
            />
          </div>
          <select
            aria-label="Filter runs by status"
            value={sessionStatus}
            onChange={(e) => setSessionStatus(e.target.value)}
          >
            <option value="">All statuses</option>
            {[
              "queued",
              "running",
              "awaiting_approval",
              "completed",
              "approved",
              "failed",
              "paused",
              "cancelled",
              "rejected",
              "blocked",
            ].map((st) => (
              <option key={st} value={st}>
                {statusLabel(st)}
              </option>
            ))}
          </select>
        </div>
      )}
      {!limit && (offset > 0 || runs.length === 50) && (
        <div className="toolbar mt-2">
          <button disabled={!offset} onClick={() => setOffset(offset - 50)}>
            Newer
          </button>
          <span>Page {1 + offset / 50}</span>
          <button
            disabled={runs.length < 50}
            onClick={() => setOffset(offset + 50)}
          >
            Older
          </button>
        </div>
      )}
      {!shown.length && (
        <EmptyState>
          {sessionQuery || sessionStatus
            ? "No runs match this filter."
            : offset
              ? "No older runs."
              : "Your first run will appear here."}
        </EmptyState>
      )}
      {shown.map((r) => (
        <div className="row items-center" key={r.id}>
          <button
            type="button"
            className="row-main flex-1 flex items-center gap-3 text-left"
            onClick={() => onOpen(r.id)}
          >
            <span className="truncate flex-1">{r.objective}</span>
            <StatusBadge status={r.status} />
            <small>
              {targetName(r.target)} · {stamp(r.created)}
            </small>
            <ChevronRight />
          </button>
          {!limit && !ACTIVE_RUN_STATUSES.has(r.status) && (
            <button
              type="button"
              title="Delete run"
              aria-label={`Delete run ${r.objective}`}
              disabled={busy}
              onClick={() => {
                void (async () => {
                  if (
                    await confirmDialog(
                      "Permanently delete this run and its activity log?",
                      "Delete run",
                    )
                  ) {
                    await onDelete(r.id);
                  }
                })();
              }}
            >
              <Trash2 />
            </button>
          )}
        </div>
      ))}
    </article>
  );
}
