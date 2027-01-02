import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { blocks } from "../src/features/chat/text";
import { installFakeBackend, makeState } from "./fakeBackend";

async function startApp() {
  document.body.innerHTML = '<div id="root"></div>';
  vi.resetModules();
  await act(async () => {
    await import("../src/main");
  });
  await screen.findByLabelText("Objective");
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

const chatRun = (over: Record<string, unknown> = {}) => ({
  id: "c1",
  chat: true,
  objective: "Explain the parser",
  target: "coder",
  project: "portal",
  workspace: "C:/repo",
  status: "completed",
  result: "",
  created: "2027-01-01T10:00:00.000Z",
  tasks: [
    {
      id: "turn-1",
      deps: [],
      profile: "coder",
      name: "Coder",
      provider: "codex",
      status: "completed",
      message: "Explain the parser",
      text: "It reads `a.py`.\n```py\nx = 1\n```",
      continued: "",
    },
  ],
  ...over,
});

function withChat(over?: Record<string, unknown>) {
  const state = makeState();
  const run = chatRun(over);
  state.runs = [run];
  state.selected = run;
  return installFakeBackend(state);
}

const nav = () =>
  fireEvent.click(
    within(screen.getByRole("navigation", { name: "Main" })).getByRole(
      "button",
      { name: "Chat" },
    ),
  );
const message = () => screen.findByLabelText("Message");
const type = (value: string) =>
  fireEvent.change(screen.getByLabelText("Message"), { target: { value } });
const enter = (more = {}) =>
  fireEvent.keyDown(screen.getByLabelText("Message"), {
    key: "Enter",
    ...more,
  });
const openFromList = () =>
  fireEvent.click(screen.getByRole("button", { name: /^Explain the parser/ }));

describe("chat", { timeout: 20000 }, () => {
  it("previews, then starts the run with consent, without a dialog", async () => {
    const backend = installFakeBackend();
    backend.routes["POST preview"] = { preview_id: "p1", tasks: [] };
    backend.routes["POST runs"] = chatRun();
    await startApp();
    nav();
    await message();
    expect(screen.getByRole("checkbox")).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Project"), {
      target: { value: "portal" },
    });
    expect(screen.getByRole("checkbox")).toBeEnabled();
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    type("Explain the parser");
    enter();
    await waitFor(() => expect(backend.find("POST", "runs")).toHaveLength(1));
    const payload = {
      objective: "Explain the parser",
      chat: true,
      target: "coder",
      project: "portal",
      workspace: "C:/repo",
      skills: [],
      knowledge: [],
      allow_write: false,
      reviewer: "",
      fix_rounds: 0,
    };
    expect(backend.find("POST", "preview")[0].body).toEqual(payload);
    expect(backend.find("POST", "runs")[0].body).toEqual({
      ...payload,
      approved: true,
      preview_id: "p1",
    });
    expect(backend.confirm).not.toHaveBeenCalled();
  });

  it("opens a chat from the run list and sends the next message with Enter only", async () => {
    const backend = withChat();
    await startApp();
    openFromList();
    const log = await screen.findByRole("log", { name: "Conversation" });
    await within(log).findByText("a.py");
    expect(log).toHaveTextContent("Coder · Codex");
    expect(log.querySelector("pre code")).toHaveTextContent("x = 1");
    expect(screen.queryByTestId("inspector")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Project")).toBeDisabled();

    type("And the tests?");
    enter({ shiftKey: true });
    enter({ isComposing: true });
    expect(backend.find("POST", "runs/c1/messages")).toHaveLength(0);
    enter();
    await waitFor(() =>
      expect(screen.getByLabelText("Message")).toHaveValue(""),
    );
    expect(backend.find("POST", "runs/c1/messages")).toHaveLength(1);
    expect(backend.find("POST", "runs/c1/messages")[0].body).toEqual({
      approved: true,
      provider: "codex",
      text: "And the tests?",
      agent: "coder",
      allow_write: false,
    });

    fireEvent.click(screen.getByRole("button", { name: "Open as run" }));
    await screen.findByTestId("inspector");
    fireEvent.click(screen.getByRole("button", { name: "Back to chat" }));
    await screen.findByRole("log");
  });

  it("keeps the draft and shows the reason when sending fails", async () => {
    withChat();
    const inner = fetch;
    vi.stubGlobal("fetch", (input: string, init?: RequestInit) =>
      input.endsWith("/messages")
        ? Promise.resolve(
            new Response(JSON.stringify({ detail: "Codex is unavailable" }), {
              status: 409,
            }),
          )
        : inner(input, init),
    );
    await startApp();
    openFromList();
    await message();
    await screen.findByText("a.py");
    type("Try this");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Codex is unavailable");
    expect(screen.getByLabelText("Message")).toHaveValue("Try this");
    fireEvent.click(
      within(screen.getByRole("navigation", { name: "Main" })).getByRole(
        "button",
        { name: "Home" },
      ),
    );
    nav();
    expect(await message()).toHaveValue("Try this");
  });

  it("shows live text and the latest tool, and can stop", async () => {
    const backend = withChat({
      status: "running",
      tasks: [
        {
          id: "turn-1",
          deps: [],
          profile: "coder",
          provider: "codex",
          status: "running",
          message: "Explain the parser",
        },
      ],
    });
    await startApp();
    openFromList();
    await screen.findByText(/Working/);
    const trace = (seq: number, kind: string, text: string) =>
      act(() => {
        backend.sockets[0].onmessage?.({
          data: JSON.stringify({
            type: "trace",
            run_id: "c1",
            task_id: "turn-1",
            event: {
              seq,
              run_id: "c1",
              task_id: "turn-1",
              kind,
              body: { kind, text, data: { id: "m" } },
              created: "",
            },
          }),
        });
      });
    trace(1, "message", "Reading");
    trace(2, "message", "Reading the file");
    trace(3, "tool_call", "rg parser");
    const log = screen.getByRole("log");
    expect(within(log).getByText("Reading the file")).toBeInTheDocument();
    expect(within(log).queryByText("Reading")).not.toBeInTheDocument();
    expect(log).toHaveTextContent("Latest tool: rg parser");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() =>
      expect(backend.find("POST", "runs/c1/cancel")).toHaveLength(1),
    );
  });

  it("offers Retry on a failed reply", async () => {
    const backend = withChat({
      status: "failed",
      tasks: [
        { ...chatRun().tasks[0], status: "failed", text: "", error: "Boom" },
      ],
    });
    await startApp();
    openFromList();
    await screen.findByText(/Boom/);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(backend.find("POST", "runs/c1/resume")[0]?.body).toEqual({
        approved: true,
        add_tokens: 0,
      }),
    );
  });

  it("splits code fences, including one still being written", () => {
    expect(blocks("a\n```\n<b>\n```\nc\n~~~\nd")).toEqual([
      { code: false, text: "a" },
      { code: true, text: "<b>" },
      { code: false, text: "c" },
      { code: true, text: "d" },
    ]);
  });
});
