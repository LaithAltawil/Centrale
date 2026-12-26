import { useEffect, useRef, useState } from "react";
import { Copy, ExternalLink, X } from "lucide-react";
import { api } from "../../api/client";
import { ErrorState } from "../../ui/States";
import DiffView from "../inspector/DiffView";
import { fullDate, isGitHub, shortSha } from "./format";
import { splitPatch } from "./patch";
import type { CommitDetail, CommitFile, RunLink } from "./types";

/** The file name is already above the changes. Renames have only a header. */
function withoutHeader(patch: string) {
  const at = patch.search(/^@@ /m);
  return patch.slice(Math.max(0, at)).trimEnd();
}

function File({
  file,
  patch,
  start,
}: {
  file: CommitFile;
  patch: string;
  start: boolean;
}) {
  const [open, setOpen] = useState(start);
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <code>
          {file.old_path && file.old_path !== file.path
            ? `${file.old_path} → ${file.path}`
            : file.path}
        </code>
        <small>{file.status}</small>
        {file.added === null || file.removed === null ? (
          <small>binary</small>
        ) : (
          <span className="repo-counts">
            <b className="added" aria-label={`${file.added} lines added`}>
              +{file.added}
            </b>
            <b className="removed" aria-label={`${file.removed} lines removed`}>
              −{file.removed}
            </b>
          </span>
        )}
      </summary>
      {open &&
        (patch ? (
          <DiffView patch={withoutHeader(patch)} files={[]} comments={[]} />
        ) : (
          <p>
            {file.hidden
              ? "This looks like a credential file, so its content is not shown."
              : "These changes are not shown here."}
          </p>
        ))}
    </details>
  );
}

export default function CommitPanel({
  project,
  sha,
  run,
  webUrl,
  known,
  onGo,
  onOpenRun,
  onClose,
}: {
  project: string;
  sha: string;
  run?: RunLink;
  /** Empty when the commit is not on GitHub. */
  webUrl: string;
  /** Commits that are on the map. */
  known: Set<string>;
  onGo: (sha: string) => void;
  onOpenRun: (runId: string) => void;
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<CommitDetail>();
  const [error, fail] = useState("");
  const [copied, setCopied] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    let live = true;
    api<CommitDetail>(
      `projects/${encodeURIComponent(project)}/git/commits/${encodeURIComponent(sha)}`,
    )
      .then((result) => {
        if (live) setDetail(result);
      })
      .catch((e) => {
        if (live) fail(String(e));
      });
    return () => {
      live = false;
    };
  }, [project, sha]);

  useEffect(() => heading.current?.focus(), []);

  const sections = detail ? splitPatch(detail.patch, detail.files) : [];
  const first = sections.findIndex(Boolean);
  const link = webUrl && `${webUrl}/commit/${sha}`;
  return (
    <div
      className="repo-detail"
      role="region"
      aria-label="Commit details"
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div className="repo-detail-head">
        <h2 ref={heading} tabIndex={-1}>
          {detail
            ? detail.subject || "(no message)"
            : "Commit " + shortSha(sha)}
        </h2>
        <button type="button" aria-label="Close details" onClick={onClose}>
          <X />
        </button>
      </div>
      <ErrorState message={error} />
      {!detail && !error && <p role="status">Loading commit…</p>}
      {detail && (
        <>
          <p className="repo-facts">
            {detail.author}, {fullDate(detail.date)}
          </p>
          <div className="repo-links">
            <button
              type="button"
              title="Copy the full commit id"
              onClick={() =>
                void navigator.clipboard
                  ?.writeText(sha)
                  .then(() => setCopied(true))
                  .catch(() => fail("Could not copy. Select the id instead."))
              }
            >
              <Copy /> {copied ? "Copied" : <code>{shortSha(sha)}</code>}
            </button>
            {run && (
              <button type="button" onClick={() => onOpenRun(run.id)}>
                Open run
              </button>
            )}
            {isGitHub(link) && (
              <a className="btn" href={link} target="_blank" rel="noreferrer">
                <ExternalLink /> GitHub
              </a>
            )}
          </div>
          {detail.body && <p className="repo-body">{detail.body}</p>}
          {detail.parents.length > 0 && (
            <div className="repo-links">
              <small>
                {detail.parents.length > 1 ? "Merges" : "Comes after"}
              </small>
              {detail.parents.map((parent) =>
                known.has(parent) ? (
                  <button
                    type="button"
                    key={parent}
                    onClick={() => onGo(parent)}
                  >
                    <code>{shortSha(parent)}</code>
                  </button>
                ) : (
                  <code key={parent}>{shortSha(parent)}</code>
                ),
              )}
            </div>
          )}
          {detail.note && <p>{detail.note}</p>}
          {!detail.note && (
            <div className="repo-files">
              <strong>
                {detail.files.length === 1
                  ? "1 file changed"
                  : `${detail.files.length} files changed`}
              </strong>
              {detail.parents.length > 1 && (
                <small>Compared with the first commit it merges.</small>
              )}
              {detail.files.map((file, i) => (
                <File
                  key={file.path}
                  file={file}
                  patch={sections[i]}
                  start={i === first}
                />
              ))}
              {detail.truncated && (
                <p>This commit is large. Only the first part is shown.</p>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
