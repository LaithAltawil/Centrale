import { AlertTriangle, Copy, GitBranch } from "lucide-react";
import type { Run, Task, VerifierResult } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import { EmptyState } from "../../ui/States";
import DiffView from "./DiffView";
import FollowUp, { type Draft } from "./FollowUp";
import PullRequest from "./PullRequest";

function VerifierCard({ v }: { v: VerifierResult }) {
  return (
    <div
      className={"verifier-card " + (v.passed ? "passed" : "failed")}
      data-testid="verifier-card"
    >
      <div className="flex items-center justify-between flex-wrap gap-2">
        <code>{v.argv.join(" ")}</code>
        <div className="flex items-center gap-2">
          <StatusBadge status={v.passed ? "completed" : "failed"}>
            {v.timed_out
              ? "timed out"
              : v.passed
                ? "passed"
                : `exit ${v.exit_code}`}
          </StatusBadge>
          <small>{v.duration_ms} ms</small>
        </div>
      </div>
      {v.stdout && (
        <details open={!v.passed}>
          <summary>stdout</summary>
          <pre>{v.stdout}</pre>
        </details>
      )}
      {v.stderr && (
        <details open={!v.passed}>
          <summary>stderr</summary>
          <pre>{v.stderr}</pre>
        </details>
      )}
    </div>
  );
}

export default function DiffTab({
  run,
  current,
  busy,
  taskBusy,
  branchName,
  setBranchName,
  exportBranch,
  copy,
  canFollow,
  draft,
  setDraft,
  prUrl,
  onPullRequest,
  onFollowUp,
}: {
  run: Run;
  current: Task;
  busy: boolean;
  taskBusy: boolean;
  branchName: string;
  setBranchName: (value: string) => void;
  exportBranch: (taskId: string) => Promise<void>;
  copy: (text: string, notice: string) => void;
  canFollow: boolean;
  draft: Draft;
  setDraft: (next: Draft) => void;
  prUrl?: string;
  onPullRequest: (url: string) => void;
  onFollowUp: () => void;
}) {
  const secretHits = current.secret_hits ?? [];
  const verifiers = current.verifiers ?? [];
  const diffPatch = current.patch ?? "";
  const changedFiles = current.files ?? [];
  return (
    <>
      {secretHits.length > 0 && (
        <div
          role="alert"
          className="flex items-start gap-2"
          data-testid="secret-hits-banner"
        >
          <AlertTriangle />
          <div>
            <strong>These changes may contain secrets</strong>
            <div>{secretHits.join(", ")}</div>
          </div>
        </div>
      )}

      <div>
        <strong>Changed files ({changedFiles.length})</strong>
        {changedFiles.length > 0 ? (
          <ul className="manifest-list">
            {changedFiles.map((f) => (
              <li key={f}>
                <code>{f}</code>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>
            <small>This step changed no files.</small>
          </EmptyState>
        )}
      </div>

      {diffPatch ? (
        <>
          <div className="flex items-center justify-between gap-2">
            <strong>Diff</strong>
            <button
              type="button"
              onClick={() => copy(diffPatch, "Diff copied.")}
            >
              <Copy /> Copy diff
            </button>
          </div>
          <DiffView
            key={current.id}
            patch={diffPatch}
            files={changedFiles}
            comments={draft.comments}
            onComments={
              canFollow
                ? (comments) => setDraft({ ...draft, comments })
                : undefined
            }
          />
          {canFollow && (
            <FollowUp
              key={"follow-" + current.id}
              run={run}
              current={current}
              draft={draft}
              setDraft={setDraft}
              onSent={onFollowUp}
            />
          )}
          {run.workspace && (
            <div className="export-branch-form">
              <label className="flex-1">
                Export to Git branch
                <input
                  value={branchName}
                  placeholder="feat/centrale-task-patch"
                  aria-label="Export branch name"
                  onChange={(e) => setBranchName(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="primary"
                disabled={taskBusy || busy || !branchName.trim()}
                data-testid="export-branch-btn"
                onClick={() => void exportBranch(current.id)}
              >
                <GitBranch /> Export branch
              </button>
              <PullRequest
                key={current.id}
                run={run}
                current={current}
                branchName={branchName}
                disabled={taskBusy || busy}
                onOpened={onPullRequest}
              />
            </div>
          )}
          {prUrl && (
            <p role="status">
              Draft pull request opened:{" "}
              {prUrl.startsWith("https://github.com/") ? (
                <a href={prUrl} target="_blank" rel="noreferrer">
                  {prUrl}
                </a>
              ) : (
                <code>{prUrl}</code>
              )}
            </p>
          )}
        </>
      ) : (
        <EmptyState>
          <small>Nothing to export.</small>
        </EmptyState>
      )}

      {current.setup && (
        <div>
          <strong>Setup</strong>
          <div className="stack mt-2">
            <VerifierCard v={current.setup} />
          </div>
        </div>
      )}

      <div>
        <strong>Checks ({verifiers.length})</strong>
        {verifiers.length > 0 ? (
          <div className="stack mt-2">
            {verifiers.map((v, i) => (
              <VerifierCard key={i} v={v} />
            ))}
          </div>
        ) : (
          <EmptyState>
            <small>No checks ran for this step.</small>
          </EmptyState>
        )}
      </div>
    </>
  );
}
