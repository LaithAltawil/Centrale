import { useLayoutEffect, useRef, useState } from "react";
import { ExternalLink, Plus } from "lucide-react";
import type { AppState, Run, TraceEvent } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import Composer from "./Composer";
import Turn from "./Turn";
import type { ChatControls } from "./useChat";
import "./chat.css";

export default function Chat({
  state,
  chat,
  id,
  run,
  liveTraces,
  onOpen,
  onOpenAsRun,
}: {
  state: AppState;
  chat: ChatControls;
  id: string;
  run?: Run;
  liveTraces: TraceEvent[];
  onOpen: (runId: string) => void;
  onOpenAsRun: () => void;
}) {
  const [listOpen, setListOpen] = useState(false);
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const chats = state.runs
    .filter((r) => r.chat)
    .sort((a, b) => b.created.localeCompare(a.created));

  useLayoutEffect(() => {
    follow.current = true;
  }, [id]);
  // Stay at the newest message unless the user has scrolled up.
  useLayoutEffect(() => {
    const el = log.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  });

  function open(runId: string) {
    setListOpen(false);
    onOpen(runId);
  }

  return (
    <div className="chat">
      <div className="chat-head">
        <h1>Chat</h1>
        <div className="toolbar">
          <button
            type="button"
            className="chat-list-toggle"
            aria-expanded={listOpen}
            aria-controls="chat-list"
            onClick={() => setListOpen(!listOpen)}
          >
            Recent chats
          </button>
          {id && (
            <button type="button" onClick={onOpenAsRun}>
              <ExternalLink /> Open as run
            </button>
          )}
          <button type="button" onClick={() => open("")}>
            <Plus /> New chat
          </button>
        </div>
      </div>
      <nav
        id="chat-list"
        className={listOpen ? "chat-list open" : "chat-list"}
        aria-label="Recent chats"
      >
        {!chats.length && <small>No chats yet.</small>}
        {chats.map((r) => (
          <button
            key={r.id}
            type="button"
            className={r.id === id ? "selected" : ""}
            aria-current={r.id === id ? "true" : undefined}
            onClick={() => open(r.id)}
          >
            <span className="truncate">{r.objective}</span>
            {r.status === "completed" || r.status === "approved" ? (
              <small>{new Date(r.created).toLocaleDateString()}</small>
            ) : (
              <StatusBadge status={r.status} />
            )}
          </button>
        ))}
      </nav>
      <div className="chat-main">
        <div
          ref={log}
          className="chat-log"
          role="log"
          aria-label="Conversation"
          tabIndex={0}
          onScroll={(e) => {
            const el = e.currentTarget;
            follow.current =
              el.scrollHeight - el.scrollTop - el.clientHeight < 40;
          }}
        >
          {!id && (
            <p>
              Ask about a project, then keep going. Pick a project to let the
              agent read its folder.
            </p>
          )}
          {id && !run && <p role="status">Opening chat…</p>}
          {run?.tasks.map((task, i) => (
            <Turn
              key={task.id}
              run={run}
              task={task}
              first={i === 0}
              traces={liveTraces}
              onRetry={
                i === run.tasks.length - 1
                  ? () => void chat.retry(run)
                  : undefined
              }
            />
          ))}
        </div>
        <Composer
          key={id}
          state={state}
          chat={chat}
          id={id}
          run={run}
          onSend={() => (follow.current = true)}
        />
      </div>
    </div>
  );
}
