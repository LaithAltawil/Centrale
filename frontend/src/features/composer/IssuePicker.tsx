import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { api } from "../../api/client";
import type { Issue, IssueList } from "../../api/types";
import Dialog from "../../ui/Dialog";
import { ErrorState } from "../../ui/States";

/** Issue text comes from GitHub and is untrusted: it is only ever shown as text. */
export default function IssuePicker({
  project,
  onPick,
  onClose,
}: {
  project: string;
  onPick: (issue: Issue) => void;
  onClose: () => void;
}) {
  const [list, setList] = useState<IssueList>();
  const [error, fail] = useState("");
  const [query, search] = useState("");

  useEffect(() => {
    if (!project) return;
    let active = true;
    api<IssueList>(`projects/${encodeURIComponent(project)}/issues`)
      .then((result) => {
        if (active) setList(result);
      })
      .catch((e) => {
        if (active) fail(String(e));
      });
    return () => {
      active = false;
    };
  }, [project]);

  const q = query.trim().toLowerCase();
  const shown = (list?.issues ?? []).filter(
    (i) =>
      !q ||
      `#${i.number} ${i.title} ${i.labels.join(" ")}`.toLowerCase().includes(q),
  );

  return (
    <Dialog
      label="Start from a GitHub issue"
      className="drawer"
      onClose={onClose}
      onSubmit={() => {}}
    >
      {(close) => (
        <>
          <div className="flex items-center justify-between gap-2">
            <h2>Start from a GitHub issue</h2>
            <button type="button" onClick={close}>
              <X /> Close
            </button>
          </div>
          {!project ? (
            <p>Choose a project first, then pick one of its issues.</p>
          ) : (
            <>
              <input
                type="search"
                aria-label="Search issues"
                placeholder="Search open issues…"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
              <ErrorState message={error} />
              {!list && !error && <p role="status">Loading issues…</p>}
              {list && !list.available && <p role="status">{list.reason}</p>}
              {list?.available && !shown.length && (
                <p>{q ? "No issue matches." : "No open issues."}</p>
              )}
              {list?.available &&
                shown.map((issue) => (
                  <button
                    type="button"
                    className="issue-row"
                    key={issue.number}
                    onClick={() => onPick(issue)}
                  >
                    <b>
                      #{issue.number} {issue.title}
                    </b>
                    {issue.labels.length > 0 && (
                      <small>{issue.labels.join(", ")}</small>
                    )}
                  </button>
                ))}
            </>
          )}
        </>
      )}
    </Dialog>
  );
}
