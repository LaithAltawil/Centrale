import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import RunPreview from "../src/features/composer/RunPreview";
import Inspector from "../src/features/inspector/Inspector";
import Projects from "../src/features/projects/Projects";
import Usage from "../src/features/usage/Usage";
import type { AppState, Preview, Run, Task } from "../src/api/types";
import { installFakeBackend, makeState } from "./fakeBackend";

vi.mock("@xyflow/react", () => ({
  ReactFlow: () => null,
  Background: () => null,
  Controls: () => null,
  Position: { Right: "right", Left: "left" },
}));

afterEach(() => vi.unstubAllGlobals());

const task = (over: Partial<Task>): Task => ({
  id: "research",
  deps: [],
  profile: "Researcher",
  provider: "agy",
  status: "completed",
  ...over,
});

const run = (over: Partial<Run> = {}): Run => ({
  id: "r1",
  objective: "Add limits",
  target: "custom-dag",
  project: "portal",
  status: "completed",
  workspace: "C:/repo",
  result: "",
  created: "2026-12-24T10:00:00.000Z",
  tasks: [
    task({
      handover:
        "Found:\n- <b>Login</b> has no limit\n## Watch out\nTests are slow",
    }),
    task({
      id: "code",
      profile: "Developer",
      provider: "codex",
      deps: ["research"],
    }),
  ],
  ...over,
});

const project = { id: "portal", name: "Portal" };

describe("what a step was told", () => {
  it("shows the brief, handovers, direct output and what was cut", async () => {
    const backend = installFakeBackend();
    backend.routes["GET runs/r1/tasks/research/context"] = {
      brief: "Objective: Add limits",
      handovers: [
        { step: "research", provider: "agy", text: "Found: <img src=x>" },
      ],
      direct: "Full earlier output",
      truncated: true,
    };
    render(<Inspector run={run()} act={vi.fn()} busy={false} />);
    expect(backend.find("GET", "runs/r1/tasks/research/context")).toHaveLength(
      0,
    );
    fireEvent.click(screen.getByRole("tab", { name: "What it was told" }));
    const panel = await screen.findByTestId("panel-context");
    await within(panel).findByText("Full earlier output");
    for (const text of [
      "Some of this was cut",
      "Objective: Add limits",
      "From Researcher · Antigravity",
      "Found: <img src=x>",
    ])
      expect(panel).toHaveTextContent(text);
    expect(panel.querySelector("img")).toBeNull();
  });

  it("stays calm when the run never recorded it", async () => {
    installFakeBackend();
    const inner = fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
      url.endsWith("/context")
        ? Promise.resolve(
            new Response('{"detail":"Not Found"}', { status: 404 }),
          )
        : inner(url, init),
    );
    render(<Inspector run={run()} act={vi.fn()} busy={false} />);
    fireEvent.click(screen.getByRole("tab", { name: "What it was told" }));
    expect(await screen.findByText(/Nothing is recorded/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("handover notes", () => {
  it("saves a note only after the user edits and confirms it", async () => {
    const backend = installFakeBackend();
    render(
      <Inspector run={run()} act={vi.fn()} busy={false} project={project} />,
    );
    const notes = screen.getByTestId("panel-output");
    expect(notes).toHaveTextContent("<b>Login</b> has no limit");
    expect(notes).toHaveTextContent("Watch out");
    const remember = within(notes).getAllByRole("button", {
      name: /Remember for this project/,
    });
    expect(remember).toHaveLength(2);
    fireEvent.click(remember[0]);
    expect(notes).toHaveTextContent("Saves to project “Portal”");
    const puts = () => backend.calls.filter((c) => c.method === "PUT");
    expect(puts()).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Project note"), {
      target: { value: "Login needs a limit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save note" }));
    expect(await screen.findByText("Saved to Portal")).toBeInTheDocument();
    expect(puts()).toHaveLength(1);
    expect(puts()[0].path).toMatch(/^knowledge\/note-/);
    expect(puts()[0].body).toMatchObject({
      instructions: "Login needs a limit",
      project: "portal",
    });
  });

  it("cannot save without a project", () => {
    installFakeBackend();
    render(<Inspector run={run({ project: "" })} act={vi.fn()} busy={false} />);
    expect(
      screen.queryByRole("button", { name: /Remember/ }),
    ).not.toBeInTheDocument();
  });
});

describe("plan preview", () => {
  it("shows the shared brief once and who receives it", () => {
    const step = { model: "", manifest: [] };
    const preview: Preview = {
      preview_id: "p",
      revision: "r",
      budget: 1,
      brief: "SHARED BRIEF",
      tasks: [
        {
          ...step,
          id: "a",
          profile: "A",
          provider: "agy",
          prompt: "SHARED BRIEF\nDuty A",
        },
        {
          ...step,
          id: "b",
          profile: "B",
          provider: "claude",
          prompt: "SHARED BRIEF\nDuty B",
        },
      ],
    };
    render(
      <RunPreview
        preview={preview}
        state={makeState() as unknown as AppState}
        size="full"
        fixRounds={0}
        busy={false}
        onDismiss={vi.fn()}
        onLaunch={vi.fn()}
      />,
    );
    const plan = screen.getByTestId("run-preview");
    expect(plan.textContent!.match(/SHARED BRIEF/g)).toHaveLength(1);
    expect(plan).toHaveTextContent("12 characters");
    expect(plan).toHaveTextContent(
      "Sent to tools from: Google (Antigravity), Anthropic (Claude Code).",
    );
  });
});

describe("project guide and notes", () => {
  it("defaults the guide on and edits or removes saved notes", async () => {
    const backend = installFakeBackend();
    const state = backend.state as unknown as AppState;
    state.knowledge = [
      {
        id: "note-1",
        name: "Old",
        instructions: "Old note",
        project: "portal",
      },
      {
        id: "note-2",
        name: "Else",
        instructions: "Other project",
        project: "x",
      },
    ];
    render(<Projects state={state} reload={vi.fn()} start={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit Portal" }));
    const guide = screen.getByRole("checkbox", {
      name: /Share the project guide/,
    });
    expect(guide).toBeChecked();
    expect(screen.getByRole("dialog")).not.toHaveTextContent("Other project");
    fireEvent.click(screen.getByRole("button", { name: "Edit note Old" }));
    fireEvent.change(screen.getByLabelText("Project note"), {
      target: { value: "New note" },
    });
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Save note" })),
    );
    expect(backend.find("PUT", "knowledge/note-1")[0].body).toMatchObject({
      instructions: "New note",
      project: "portal",
    });
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Remove note Old" })),
    );
    await waitFor(() =>
      expect(backend.find("DELETE", "knowledge/note-1")).toHaveLength(1),
    );
    fireEvent.click(guide);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(backend.find("PUT", "projects/portal")).toHaveLength(1),
    );
    expect(backend.find("PUT", "projects/portal")[0].body).toMatchObject({
      use_guide: false,
    });
  });
});

describe("cache share", () => {
  it("shows the share, and never 0% for a tool that reports nothing", async () => {
    const backend = installFakeBackend();
    const row = (
      provider: string,
      cached: number | null,
      base: number | null,
    ) => ({
      provider,
      measured_input_tokens: 4000,
      measured_cache_base_tokens: base,
      measured_tokens: 1200,
      measured_entries: 1,
      measured_cached_tokens: cached,
      estimated_tokens: 0,
      estimated_entries: 0,
    });
    const bucket = {
      input_tokens: 0,
      output_tokens: 0,
      total_tokens: 0,
      entries: 0,
    };
    backend.routes["GET usage"] = {
      days: 30,
      since: "2026-12-01",
      measured: bucket,
      estimated: bucket,
      by_provider: [
        row("claude", 750, 1000),
        row("codex", 0, 1000),
        row("agy", null, null),
      ],
      by_model: [],
      by_day: [],
    };
    render(<Usage />);
    const table = await screen.findByRole("table");
    const cells = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((r) => r.lastElementChild!.textContent);
    expect(cells).toEqual(["75%", "0%", "Not reported"]);
  });
});
