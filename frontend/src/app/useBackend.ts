import { useCallback, useEffect, useRef, useState } from "react";
import { api, openSocket } from "../api/client";
import { initDesktop, notify } from "../api/desktop";
import type { AppState, TraceEvent } from "../api/types";

type WsMessage =
  | { type: "refresh" }
  | { type: "trace"; run_id: string; task_id: string; event: TraceEvent }
  | { type: "run_update"; run_id: string; status: string; task_id?: string };

const NOTIFY_STATUSES = new Set(["awaiting_approval", "completed", "failed"]);
const MAX_LIVE_TRACES_PER_RUN = 500;

function parseWsMessage(raw: unknown): WsMessage | null {
  if (typeof raw !== "string") return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (!parsed || typeof parsed.type !== "string") return null;
    if (parsed.type === "refresh") return { type: "refresh" };
    if (
      parsed.type === "trace" &&
      typeof parsed.run_id === "string" &&
      typeof parsed.task_id === "string" &&
      parsed.event &&
      typeof parsed.event === "object"
    ) {
      return {
        type: "trace",
        run_id: parsed.run_id,
        task_id: parsed.task_id,
        event: parsed.event as TraceEvent,
      };
    }
    if (
      parsed.type === "run_update" &&
      typeof parsed.run_id === "string" &&
      typeof parsed.status === "string"
    ) {
      return {
        type: "run_update",
        run_id: parsed.run_id,
        status: parsed.status,
        task_id:
          typeof parsed.task_id === "string" ? parsed.task_id : undefined,
      };
    }
    return null;
  } catch {
    return null;
  }
}

/** Server state for the selected run and session page, kept live over WebSocket. */
export function useBackend() {
  const [state, setState] = useState<AppState>();
  const [offline, disconnect] = useState("");
  const [id, choose] = useState("");
  const [offset, setOffset] = useState(0);
  const [liveTraces, setLiveTraces] = useState<Record<string, TraceEvent[]>>(
    {},
  );

  const latest = useRef(0);
  const reload = useCallback(() => {
    const ticket = ++latest.current;
    api<AppState>(
      "state?compact=true&offset=" +
        offset +
        "&selected=" +
        encodeURIComponent(id),
    )
      .then((s) => {
        if (ticket !== latest.current) return;
        setState(s);
        disconnect("");
      })
      .catch((e) => disconnect(String(e)));
  }, [id, offset]);

  const reloadRef = useRef(reload);
  useEffect(() => {
    reloadRef.current = reload;
  }, [reload]);

  useEffect(() => {
    let active = true;
    void initDesktop().then(() => {
      if (active) reloadRef.current();
    });
    return () => {
      active = false;
    };
  }, [id, offset]);

  // Open WebSocket ONCE for the entire app lifetime.
  useEffect(() => {
    let socket: WebSocket | null = null;
    let closed = false;
    let refreshTimer: number | undefined;
    let reconnectTimer: number | undefined;

    function scheduleRefresh() {
      if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
      refreshTimer = window.setTimeout(() => reloadRef.current(), 90);
    }

    async function connect() {
      await initDesktop();
      if (closed) return;
      socket = openSocket();
      socket.onopen = () => {
        reloadRef.current();
      };
      socket.onmessage = (ev) => {
        const msg = parseWsMessage(ev.data);
        if (!msg) {
          scheduleRefresh();
          return;
        }
        if (msg.type === "trace") {
          setLiveTraces((prev) => {
            const existing = prev[msg.run_id] ?? [];
            if (existing.some((item) => item.seq === msg.event.seq))
              return prev;
            const next = [...existing, msg.event].slice(
              -MAX_LIVE_TRACES_PER_RUN,
            );
            return { ...prev, [msg.run_id]: next };
          });
          return;
        }
        if (msg.type === "run_update") {
          if (NOTIFY_STATUSES.has(msg.status)) {
            const label = msg.task_id
              ? `Task "${msg.task_id}" is ${msg.status.replace("_", " ")}`
              : `Run is ${msg.status.replace("_", " ")}`;
            void notify("Centrale", label);
          }
          scheduleRefresh();
          return;
        }
        scheduleRefresh();
      };
      socket.onclose = () => {
        if (!closed) {
          reconnectTimer = window.setTimeout(() => void connect(), 4000);
        }
      };
    }

    void connect();

    return () => {
      closed = true;
      socket?.close();
      if (refreshTimer !== undefined) window.clearTimeout(refreshTimer);
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
    };
  }, []);

  const dropTraces = useCallback((runId: string) => {
    setLiveTraces((prev) => {
      if (!(runId in prev)) return prev;
      const copy = { ...prev };
      delete copy[runId];
      return copy;
    });
  }, []);

  return {
    state,
    setState,
    offline,
    reload,
    id,
    choose,
    offset,
    setOffset,
    liveTraces,
    dropTraces,
  };
}
