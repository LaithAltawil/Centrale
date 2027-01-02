import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { AppState, Preview, Run } from "../../api/types";
import type { useBackend } from "../../app/useBackend";

export const MAX_MESSAGE = 12000;

export type ChatDraft = {
  text: string;
  /** Only used by a chat that has not started. */
  project: string;
  agent: string;
  allowWrite: boolean;
};

const empty: ChatDraft = {
  text: "",
  project: "",
  agent: "",
  allowWrite: false,
};

/** Drafts, errors and sends are kept above the page, so they survive navigation. */
export function useChat(
  state: AppState | undefined,
  backend: ReturnType<typeof useBackend>,
  onScreen: boolean,
) {
  const [drafts, setDrafts] = useState<Record<string, ChatDraft>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<Record<string, boolean>>({});
  // A send can finish after the user has moved on.
  const live = useRef({ backend, onScreen });
  useEffect(() => {
    live.current = { backend, onScreen };
  });

  const draftOf = (id: string) => drafts[id] ?? empty;
  const setDraft = (id: string, next: Partial<ChatDraft>) =>
    setDrafts((all) => ({ ...all, [id]: { ...(all[id] ?? empty), ...next } }));

  async function guarded(id: string, work: () => Promise<void>) {
    setPending((all) => ({ ...all, [id]: true }));
    setErrors((all) => ({ ...all, [id]: "" }));
    try {
      await work();
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      setErrors((all) => ({ ...all, [id]: message }));
    } finally {
      setPending((all) => ({ ...all, [id]: false }));
    }
  }

  const path = (id: string, action: string) =>
    `runs/${encodeURIComponent(id)}/${action}`;

  /** Sends the draft of chat `id`; an empty id starts a new chat. */
  function send(
    id: string,
    agent: string,
    allowWrite: boolean,
    /** The tool that the page names next to Send. */
    provider: string,
  ) {
    const draft = draftOf(id);
    const text = draft.text.trim();
    if (!text || pending[id]) return;
    return guarded(id, async () => {
      if (id) {
        await api(path(id, "messages"), "POST", {
          approved: true,
          text,
          agent,
          allow_write: allowWrite,
          provider,
        });
        // Anything typed while sending stays.
        setDrafts((all) =>
          all[id]?.text === draft.text
            ? { ...all, [id]: { ...all[id], text: "" } }
            : all,
        );
        live.current.backend.reload();
        return;
      }
      const project = state?.projects.find((p) => p.id === draft.project);
      const payload = {
        objective: text,
        chat: true,
        target: agent,
        project: draft.project,
        workspace: String(project?.workspace ?? ""),
        skills: [],
        knowledge: [],
        allow_write: allowWrite,
        reviewer: "",
        fix_rounds: 0,
      };
      const preview = await api<Preview>("preview", "POST", payload);
      if (preview.tasks.some((t) => t.provider !== provider))
        throw new Error(
          "Another tool would answer now. Nothing was sent. Check the agent and send it again.",
        );
      const run = await api<Run>("runs", "POST", {
        ...payload,
        approved: true,
        preview_id: preview.preview_id,
      });
      // The new chat keeps the choices; the empty one starts over.
      setDrafts((all) => {
        const now = all[""] ?? empty;
        const rest = now.text === draft.text ? "" : now.text;
        return {
          ...all,
          "": empty,
          [run.id]: { ...now, text: rest, agent, allowWrite },
        };
      });
      const { backend, onScreen } = live.current;
      if (onScreen && !backend.id) backend.choose(run.id);
      else backend.reload();
    });
  }

  function stop(id: string) {
    return guarded(id, async () => {
      await api(path(id, "cancel"), "POST");
      live.current.backend.reload();
    });
  }

  async function retry(run: Run) {
    const spent = run.spent ?? 0;
    const budget = run.budget ?? 0;
    const planned = run.tasks
      .filter((t) => t.status !== "completed")
      .reduce((sum, t) => sum + (t.limit ?? 0), 0);
    const more = budget ? Math.max(0, planned - (budget - spent)) : 0;
    if (
      more &&
      !(await confirmDialog(
        `This chat has used ${spent.toLocaleString()} of ${budget.toLocaleString()} tokens. Retrying may need up to ${more.toLocaleString()} more than that. Allow it?`,
        "Retry",
      ))
    )
      return;
    await guarded(run.id, async () => {
      // Live output of the failed attempt must not show up again.
      live.current.backend.dropTraces(run.id);
      await api(path(run.id, "resume"), "POST", {
        approved: true,
        add_tokens: more,
      });
      live.current.backend.reload();
    });
  }

  return {
    draftOf,
    setDraft,
    send,
    stop,
    retry,
    error: (id: string) => errors[id] ?? "",
    sending: (id: string) => !!pending[id],
  };
}

export type ChatControls = ReturnType<typeof useChat>;
