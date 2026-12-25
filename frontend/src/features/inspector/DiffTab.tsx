import { AlertTriangle, Copy, GitBranch } from "lucide-react";
import type { Run, Task, VerifierResult } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import { EmptyState } from "../../ui/States";

function renderUnifiedDiff(patch: string) {
  const lines = patch.split(/\r?\n/);
  return (
    <pre className="diff-view" data-testid="diff-view">
      {lines.map((line, i) => {
        let cls = "diff-line";
        if (line.startsWith("+++") || line.startsWith("---")) {
          cls += " diff-meta";
        } else if (line.startsWith("@@")) {
          cls += " diff-hunk";
        } else if (line.startsWith("+")) {
          cls += " diff-add";
        } else if (line.startsWith("-")) {
          cls += " diff-del";
        }
        return (
          <div key={i} className={cls}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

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
}: {
  run: Run;
  current: Task;
  busy: boolean;
  taskBusy: boolean;
  branchName: string;
  setBranchName: (value: string) => void;
  exportBranch: (taskId: string) => Promise<void>;
  copy: (text: string, notice: string) => void;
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
            <strong>Potential secrets detected in diff</strong>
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
            <small>No file changes recorded for this task.</small>
          </EmptyState>
        )}
      </div>

      {diffPatch ? (
        <>
          <div className="flex items-center justify-between gap-2">
            <strong>Unified diff</strong>
            <button
              type="button"
              onClick={() => copy(diffPatch, "Diff copied.")}
            >
              <Copy /> Copy diff
            </button>
          </div>
          {renderUnifiedDiff(diffPatch)}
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
                <GitBranch /> Export Branch
              </button>
            </div>
          )}
        </>
      ) : (
        <EmptyState>
          <small>No patch captured for this task.</small>
        </EmptyState>
      )}

      <div>
        <strong>Verifier results ({verifiers.length})</strong>
        {verifiers.length > 0 ? (
          <div className="stack mt-2">
            {verifiers.map((v, i) => (
              <VerifierCard key={i} v={v} />
            ))}
          </div>
        ) : (
          <EmptyState>
            <small>No verifier commands ran for this task.</small>
          </EmptyState>
        )}
      </div>
    </>
  );
}
