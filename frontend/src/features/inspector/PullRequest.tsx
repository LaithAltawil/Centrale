import { useState } from "react";
import { GitPullRequest } from "lucide-react";
import { confirmDialog } from "../../api/desktop";
import type { Run, Task } from "../../api/types";
import Dialog from "../../ui/Dialog";
import { ErrorState } from "../../ui/States";
import { verdictLabel } from "../../ui/status";
import { issueFor } from "../composer/issue";
import { postGuarded } from "./guarded";

/** The step and everything it was built on, in run order. */
function chainOf(run: Run, task: Task) {
  const ids = new Set([task.id]);
  for (const id of ids)
    run.tasks.find((t) => t.id === id)?.deps.forEach((d) => ids.add(d));
  return run.tasks.filter((t) => ids.has(t.id));
}

/** Only facts recorded by the run. */
function describe(run: Run, task: Task) {
  const chain = chainOf(run, task);
  const files = [...new Set(chain.flatMap((t) => t.files ?? []))];
  const checks = chain.flatMap((t) =>
    (t.verifiers ?? []).map(
      (v) =>
        `- ${v.argv.join(" ")}: ${v.passed ? "passed" : v.timed_out ? "timed out" : "failed"} (${t.id})`,
    ),
  );
  const review = run.tasks
    .filter((t) => t.is_review && t.deps.includes(task.id))
    .at(-1);
  return [
    "## Goal",
    run.objective.slice(0, 2000),
    "",
    "## Changes",
    ...files.map((f) => `- ${f}`),
    "",
    "## Checks",
    ...(checks.length ? checks : ["No checks ran."]),
    "",
    "## Review",
    review
      ? verdictLabel(review) || "The review did not finish."
      : "This change was not reviewed.",
  ].join("\n");
}

export default function PullRequest({
  run,
  current,
  branchName,
  disabled,
  onOpened,
}: {
  run: Run;
  current: Task;
  branchName: string;
  disabled: boolean;
  onOpened: (url: string) => void;
}) {
  const [form, setForm] = useState<{
    branch: string;
    title: string;
    body: string;
    link: boolean;
  }>();
  const [busy, pending] = useState(false);
  const [error, fail] = useState("");
  const issue = issueFor(run.id);

  function start() {
    fail("");
    setForm({
      branch: branchName.trim() || `centrale/${run.id.slice(0, 8)}`,
      title: run.objective.split("\n")[0].slice(0, 200),
      body: describe(run, current),
      link: !!issue,
    });
  }

  async function submit() {
    if (!form || busy) return;
    const branch = form.branch.trim();
    if (!branch || !form.title.trim()) {
      fail("Enter a branch name and a title.");
      return;
    }
    const ok = await confirmDialog(
      `Push branch "${branch}" and open a draft pull request? This publishes the code to the project's GitHub repository.`,
      "Open draft pull request",
    );
    if (!ok) return;
    pending(true);
    fail("");
    try {
      const done = await postGuarded<{ url: string }>(
        `runs/${encodeURIComponent(run.id)}/tasks/${encodeURIComponent(current.id)}/pull-request`,
        {
          approved: true,
          branch_name: branch,
          title: form.title.trim(),
          body: form.body,
          issue: form.link ? issue : null,
        },
        `Push "${branch}" to GitHub`,
      );
      if (done) {
        setForm(undefined);
        onOpened(done.result.url);
      }
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  return (
    <>
      <button type="button" disabled={disabled} onClick={start}>
        <GitPullRequest /> Open draft pull request
      </button>
      {form && (
        <Dialog
          label="Open draft pull request"
          className="drawer pr-form"
          dirty
          busy={busy}
          onClose={() => setForm(undefined)}
          onSubmit={() => void submit()}
        >
          {(close) => (
            <>
              <h2>Open draft pull request</h2>
              <label>
                Branch
                <input
                  value={form.branch}
                  onChange={(e) => setForm({ ...form, branch: e.target.value })}
                />
              </label>
              <label>
                Title
                <input
                  value={form.title}
                  maxLength={200}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                />
              </label>
              <label>
                Description
                <textarea
                  rows={14}
                  value={form.body}
                  onChange={(e) => setForm({ ...form, body: e.target.value })}
                />
              </label>
              {issue && (
                <label className="consent">
                  <input
                    type="checkbox"
                    checked={form.link}
                    onChange={(e) =>
                      setForm({ ...form, link: e.target.checked })
                    }
                  />
                  <span>Link issue #{issue}</span>
                </label>
              )}
              <p>
                <strong>
                  This pushes the branch and publishes the code to the project's
                  GitHub repository.
                </strong>{" "}
                The pull request is a draft. Nothing is merged.
              </p>
              <ErrorState message={error} />
              <div className="toolbar">
                <button type="button" disabled={busy} onClick={close}>
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busy}>
                  {busy ? "Opening…" : "Push and open draft"}
                </button>
              </div>
            </>
          )}
        </Dialog>
      )}
    </>
  );
}
