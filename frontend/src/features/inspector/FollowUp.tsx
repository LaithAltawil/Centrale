import { useState } from "react";
import { Send } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { LineComment, Run, Task } from "../../api/types";
import { providerName } from "../providers/names";
import { agentName } from "../../ui/status";
import { ErrorState } from "../../ui/States";

export type Draft = {
  note: string;
  comments: LineComment[];
  review: boolean;
};

export const emptyDraft: Draft = { note: "", comments: [], review: true };

const limitOf = (task?: Task) =>
  (task as (Task & { limit?: number }) | undefined)?.limit ?? 0;

export default function FollowUp({
  run,
  current,
  draft,
  setDraft,
  onSent,
}: {
  run: Run;
  current: Task;
  draft: Draft;
  setDraft: (next: Draft) => void;
  onSent: () => void;
}) {
  const [busy, pending] = useState(false);
  const [error, fail] = useState("");
  const reviewStep = run.tasks.filter((t) => t.is_review).at(-1);
  const review = !!reviewStep && draft.review;
  const extra = limitOf(current) + (review ? limitOf(reviewStep) : 0);
  const agent = `${agentName(current)} (${providerName(current.provider)})`;
  const cost = extra
    ? `up to ${extra.toLocaleString()} more tokens`
    : "more tokens";
  const count = draft.comments.length;

  async function send() {
    const ok = await confirmDialog(
      `Send this follow-up to ${agent}? It shares your notes and the changes with that tool and may use ${cost}.`,
      "Send follow-up",
    );
    if (!ok) return;
    pending(true);
    fail("");
    try {
      await api(`runs/${encodeURIComponent(run.id)}/follow-up`, "POST", {
        approved: true,
        task_id: current.id,
        note: draft.note.trim(),
        comments: draft.comments,
        review,
      });
      setDraft(emptyDraft);
      onSent();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  return (
    <div className="follow-up" data-testid="follow-up">
      <label htmlFor="follow-note">
        <strong>Follow up</strong>
      </label>
      <textarea
        id="follow-note"
        rows={3}
        maxLength={4000}
        placeholder="What should be different?"
        value={draft.note}
        onChange={(e) => setDraft({ ...draft, note: e.target.value })}
      />
      <small>
        {count
          ? `${count} line ${count === 1 ? "comment" : "comments"} will be sent.`
          : "You can also select a changed line above to comment on it."}
      </small>
      {reviewStep && (
        <label className="consent">
          <input
            type="checkbox"
            checked={draft.review}
            onChange={(e) => setDraft({ ...draft, review: e.target.checked })}
          />
          <span>Review the result again ({agentName(reviewStep)})</span>
        </label>
      )}
      <p>
        {agent} continues this work and may use {cost}.
      </p>
      <ErrorState message={error} />
      <button
        type="button"
        className="primary"
        disabled={busy || (!draft.note.trim() && !count)}
        onClick={() => void send()}
      >
        <Send /> Send follow-up
      </button>
    </div>
  );
}
