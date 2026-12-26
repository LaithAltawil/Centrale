import { vi } from "vitest";

export type Call = { method: string; path: string; body: unknown };

export function makeState() {
  return {
    providers: [
      {
        id: "codex",
        installed: true,
        managed: true,
        available: true,
        auth: "API key",
        auth_type: "api_key",
        can_login: true,
        details: "Ready to use",
        models: ["gpt-x"],
        capabilities: { read_only: true },
      },
      {
        id: "claude",
        installed: false,
        available: false,
        auth: "",
        details: "Detection only",
        models: [],
      },
    ],
    models: [
      { id: "codex", name: "Codex default", provider: "codex", model: "", enabled: true },
    ],
    roles: [{ id: "dev", name: "Developer", enabled: true }],
    agents: [
      { id: "coder", name: "Coder", role: "dev", model: "codex", enabled: true, skills: [] },
    ],
    teams: [
      { id: "quality", name: "Quality", members: ["coder"], reviewer: "", enabled: true, skills: [] },
    ],
    skills: [
      { id: "tdd", name: "TDD", mode: "on-demand", keywords: ["test"], instructions: "Test first", enabled: true },
    ],
    knowledge: [],
    projects: [
      { id: "portal", name: "Portal", workspace: "C:/repo", objective: "", instructions: "", skills: [], agents: [], roles: [] },
    ],
    policies: [],
    runs: [] as Record<string, unknown>[],
    selected: undefined as Record<string, unknown> | undefined,
  };
}

/** Stubs fetch, WebSocket and confirm so tests exercise the real app modules. */
export function installFakeBackend(state = makeState()) {
  const calls: Call[] = [];
  const routes: Record<string, unknown> = {};
  const fetchMock = vi.fn(async (input: unknown, init: RequestInit = {}) => {
    const path = String(input).replace(/^\/api\//, "");
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    const key = method + " " + path.split("?")[0];
    let data: unknown = key in routes ? routes[key] : {};
    if (key === "GET state") data = state;
    const text = typeof data === "string" ? data : JSON.stringify(data);
    return new Response(text, { status: 200 });
  });
  const sockets: FakeSocket[] = [];
  class FakeSocket {
    onopen: (() => void) | null = null;
    onmessage: ((event: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    constructor(public url: string) {
      sockets.push(this);
    }
    close() {}
  }
  const confirm = vi.fn<(message?: string) => boolean>(() => true);
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("confirm", confirm);
  const find = (method: string, path: string) =>
    calls.filter((c) => c.method === method && c.path.split("?")[0] === path);
  return { state, calls, routes, sockets, confirm, find };
}
