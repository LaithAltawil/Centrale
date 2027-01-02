import { Send, Square } from "lucide-react";
import type { AppState, Run } from "../../api/types";
import { ErrorState } from "../../ui/States";
import {
  agentAllowedIn,
  providerOfAgent,
  writerScore,
} from "../composer/useComposer";
import { providerName } from "../providers/names";
import { isActive } from "./state";
import { MAX_MESSAGE, type ChatControls } from "./useChat";

export default function Composer({
  state,
  chat,
  id,
  run,
  onSend,
}: {
  state: AppState;
  chat: ChatControls;
  /** Empty for a chat that has not started. */
  id: string;
  run?: Run;
  onSend: () => void;
}) {
  const draft = chat.draftOf(id);
  const projectId = id ? (run?.project ?? "") : draft.project;
  const project = state.projects.find((p) => p.id === projectId);
  const workspace = id ? run?.workspace : String(project?.workspace ?? "");

  const agents = state.agents.filter((a) =>
    agentAllowedIn(state, project, a.id),
  );
  const canWrite = (providerId: string) =>
    state.providers.find((p) => p.id === providerId)?.capabilities
      ?.workspace_write !== false;
  /** As the engine decides it: an "auto" agent stays on its tool in a chat. */
  const toolOf = (agentId: string, write = false) => {
    const auto = state.agents.find((a) => a.id === agentId)?.model === "auto";
    const used = run?.tasks.filter((t) => t.profile === agentId).at(-1);
    return auto &&
      used &&
      state.providers.some((p) => p.id === used.provider && p.available) &&
      (!write || canWrite(used.provider))
      ? used.provider
      : providerOfAgent(state, agentId, write);
  };
  const providerOf = (agentId: string, write = false) =>
    state.providers.find((p) => p.id === toolOf(agentId, write));
  const connected = (agentId: string) => !!providerOf(agentId)?.available;
  const usable = agents.filter((a) => connected(a.id));
  const writers = usable.filter((a) => canWrite(toolOf(a.id, true)));
  const preferred = [...(writers.length ? writers : usable)].sort(
    (a, b) => writerScore(b) - writerScore(a),
  )[0];
  const last = run?.tasks.at(-1);
  const agent =
    [draft.agent, last?.profile, preferred?.id, agents[0]?.id].find(
      (x) => x && agents.some((a) => a.id === x),
    ) ?? "";

  const canEdit =
    !!workspace &&
    !!providerOf(agent, true)?.available &&
    canWrite(toolOf(agent, true));
  const allowWrite = canEdit && draft.allowWrite;
  const provider = toolOf(agent, allowWrite);
  const tool = providerName(provider);
  const busy = !!run && isActive(run.status);
  const sending = chat.sending(id);
  const ready =
    !!draft.text.trim() &&
    connected(agent) &&
    !busy &&
    !sending &&
    (!id || !!run);
  const switched =
    !!last && !!agent && (agent !== last.profile || provider !== last.provider);

  function send() {
    if (!ready) return;
    onSend();
    void chat.send(id, agent, allowWrite, provider);
  }

  return (
    <form
      className="chat-composer"
      aria-label="Send a message"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <ErrorState message={chat.error(id)} />
      <textarea
        aria-label="Message"
        placeholder="Message the agent…"
        rows={3}
        maxLength={MAX_MESSAGE}
        value={draft.text}
        onChange={(e) => chat.setDraft(id, { text: e.target.value })}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey) return;
          // Enter also confirms text being composed with an input method.
          if (e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          send();
        }}
      />
      <div className="chat-controls">
        <select
          aria-label="Project"
          value={projectId}
          disabled={!!id}
          onChange={(e) =>
            chat.setDraft(id, { project: e.target.value, allowWrite: false })
          }
        >
          <option value="">No project</option>
          {state.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Agent"
          value={agent}
          onChange={(e) => chat.setDraft(id, { agent: e.target.value })}
        >
          {!agents.length && <option value="">No agents allowed</option>}
          {agents.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({providerName(toolOf(a.id, allowWrite))})
              {connected(a.id) ? "" : ", not connected"}
            </option>
          ))}
        </select>
        <label className="consent">
          <input
            type="checkbox"
            checked={allowWrite}
            disabled={!canEdit}
            onChange={(e) =>
              chat.setDraft(id, { allowWrite: e.target.checked })
            }
          />
          <span>Allow editing files</span>
        </label>
        <span className="chat-actions">
          {busy && (
            <button type="button" onClick={() => void chat.stop(id)}>
              <Square /> Stop
            </button>
          )}
          <button type="submit" className="primary" disabled={!ready}>
            <Send /> {sending ? "Sending…" : "Send"}
          </button>
        </span>
      </div>
      <small>
        {!agent
          ? "No agent can take this message."
          : !connected(agent)
            ? `${tool || "This agent's tool"} is not connected.`
            : `Send shares your message${workspace || project ? " and project context" : ""}${switched ? " and the written history" : ""} with ${tool}, which may pass it to a remote service.`}
      </small>
      {!id && (
        <small>
          To remember the conversation, the tool keeps its own copy of it in its
          history on this computer.
        </small>
      )}
    </form>
  );
}
