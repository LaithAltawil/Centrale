import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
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

const model = (id: string, name: string, provider: string) => ({
  id,
  name,
  provider,
  model: id === "codex" ? "" : id,
  enabled: true,
});

function withStrengths() {
  const state = makeState();
  state.models.push(
    model("sonnet", "Sonnet", "claude"),
    model("gem", "Gemini", "agy"),
  );
  state.providers.push({ ...state.providers[0], id: "agy" });
  state.roles.push(
    { id: "researcher", name: "Researcher", enabled: true, job: "research" },
    { id: "reviewer", name: "Reviewer", enabled: true, job: "review" },
  );
  const agent = (id: string, role: string) => ({
    id,
    name: id,
    role,
    model: "auto",
    enabled: true,
    skills: [],
  });
  state.agents.push(
    agent("agent-researcher", "researcher"),
    agent("agent-developer", "dev"),
    agent("agent-code-reviewer", "reviewer"),
  );
  const pick = (id: string, choices: string[], version = 2) => ({
    id,
    name: id,
    choices,
    note: "",
    version,
    enabled: true,
  });
  return Object.assign(state, {
    strengths: [
      pick("research", ["sonnet", "gem"], 1),
      pick("code", ["codex", "gem"]),
      pick("review", ["gem", "codex"]),
    ],
  });
}

const row = (
  model: string,
  provider: string,
  steps: number,
  passed: number,
) => ({
  provider,
  model,
  steps,
  checks_passed: passed,
  checks_failed: steps - passed,
  approved: 0,
  changes_requested: 0,
  avg_tokens: 1200,
});

const open = () =>
  fireEvent.click(
    within(document.querySelector("aside")!).getByRole("button", {
      name: "Strengths",
    }),
  );

const order = (job: string) =>
  within(screen.getByTestId("job-" + job))
    .getAllByRole("listitem")
    .filter((li) => li.classList.contains("st-choice"))
    .map((li) => li.querySelector("b")!.textContent);

describe("Strengths page", { timeout: 20000 }, () => {
  it("shows order, starting picks and unusable choices, then saves explicitly", async () => {
    const backend = installFakeBackend(withStrengths());
    await startApp();
    open();
    const research = await screen.findByTestId("job-research");
    expect(research).toHaveTextContent(
      "Starting pick, change it to fit your experience",
    );
    expect(research).toHaveTextContent("Claude Code is not connected");
    expect(research).toHaveTextContent(
      "Right now Gemini, your 2nd choice, is used instead.",
    );
    expect(screen.getByTestId("job-code")).not.toHaveTextContent(
      "Starting pick",
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Move Gemini up for Research" }),
    );
    expect(order("research")).toEqual(["Gemini", "Sonnet"]);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Move Gemini down for Research" }),
      ).toHaveFocus(),
    );
    fireEvent.change(screen.getByLabelText("Your reason for Research"), {
      target: { value: "Better sources" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Remove Sonnet from Research" }),
    );
    fireEvent.change(screen.getByLabelText("Add a model for Research"), {
      target: { value: "codex" },
    });
    expect(backend.find("PUT", "strengths/research")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Save research" }));
    await waitFor(() =>
      expect(backend.find("PUT", "strengths/research")).toHaveLength(1),
    );
    expect(backend.find("PUT", "strengths/research")[0].body).toMatchObject({
      choices: ["gem", "codex"],
      note: "Better sources",
    });
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("reorders by drag, keeps drafts across pages and reports a failed save", async () => {
    installFakeBackend(withStrengths());
    const inner = fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
      init?.method === "PUT"
        ? Promise.resolve(
            new Response('{"detail":"Unknown model"}', { status: 400 }),
          )
        : inner(url, init),
    );
    await startApp();
    open();
    const items = within(await screen.findByTestId("job-code")).getAllByRole(
      "listitem",
    );
    fireEvent.dragStart(items[1]);
    fireEvent.drop(items[0]);
    expect(order("code")).toEqual(["Gemini", "Codex default"]);
    const nav = within(document.querySelector("aside")!);
    fireEvent.click(nav.getByRole("button", { name: "Home" }));
    open();
    expect(order("code")).toEqual(["Gemini", "Codex default"]);
    fireEvent.click(screen.getByRole("button", { name: "Save code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown model");
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(order("code")).toEqual(["Codex default", "Gemini"]);
  });

  it("suggests only with enough clearly better results, and changes nothing by itself", async () => {
    const backend = installFakeBackend(withStrengths());
    backend.routes["GET strengths/results"] = {
      minimum: 5,
      jobs: {
        code: [row("", "codex", 10, 5), row("gem", "agy", 10, 9)],
        review: [row("", "codex", 10, 5), row("gem", "agy", 3, 3)],
      },
    };
    await startApp();
    open();
    const code = await screen.findByTestId("job-code");
    await within(code).findByText("Try Gemini first?");
    expect(code).toHaveTextContent(
      "Gemini passed checks in 9 of 10 (90%). Codex default: 5 of 10 (50%).",
    );
    expect(order("code")[0]).toBe("Codex default");
    const review = screen.getByTestId("job-review");
    expect(review).toHaveTextContent("Not enough runs yet (3 of 5)");
    expect(review).not.toHaveTextContent("first?");
    fireEvent.click(within(code).getByRole("button", { name: "Put it first" }));
    expect(order("code")[0]).toBe("Gemini");
    expect(backend.calls.filter((c) => c.method === "PUT")).toHaveLength(0);
  });

  it("stays calm without server support", async () => {
    installFakeBackend();
    await startApp();
    open();
    expect(
      await screen.findByText(/Strengths are not available yet/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("copes with a missing results endpoint", async () => {
    installFakeBackend(withStrengths());
    const inner = fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
      url.includes("strengths/results")
        ? Promise.resolve(
            new Response('{"detail":"Not Found"}', { status: 404 }),
          )
        : inner(url, init),
    );
    await startApp();
    open();
    expect(
      await screen.findByText(/results are not available/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("Home with auto agents", { timeout: 20000 }, () => {
  it("says which model will be used and why", async () => {
    installFakeBackend(withStrengths());
    await startApp();
    expect(
      screen.getByText(
        "Agent uses: Codex default, your first choice for code.",
      ),
    ).toBeInTheDocument();
  });

  it("offers Best of each under Full and keeps edits behind the tick", async () => {
    const backend = installFakeBackend(withStrengths());
    backend.routes["POST preview"] = {
      preview_id: "p",
      revision: "r",
      budget: 3,
      tasks: [
        {
          id: "research",
          profile: "agent-researcher",
          provider: "agy",
          model: "gem",
          prompt: "x",
          manifest: [],
          mode: "read-only",
          picked: {
            job: "research",
            rank: 2,
            skipped: [
              { model: "sonnet", reason: "Claude Code is not connected" },
            ],
          },
        },
      ],
    };
    await startApp();
    fireEvent.click(screen.getByTestId("size-full"));
    const lineup = screen.getByTestId("lineup");
    for (const text of [
      "research",
      "Gemini",
      "2nd in the starting picks for research",
      "Codex default",
    ])
      expect(lineup).toHaveTextContent(text);
    expect(screen.getByLabelText("Target")).toHaveDisplayValue("Best of each");
    fireEvent.change(screen.getByLabelText("Objective"), {
      target: { value: "Ship" },
    });
    fireEvent.change(screen.getByLabelText("Workspace"), {
      target: { value: "C:/repo" },
    });
    fireEvent.click(screen.getByTestId("preview-run-btn"));
    const plan = await screen.findByTestId("run-preview");
    expect(plan).toHaveTextContent(
      "Skipped Sonnet: Claude Code is not connected",
    );
    const sent = () =>
      backend.find("POST", "preview").at(-1)!.body as {
        dag: Record<string, unknown>[];
      };
    expect(sent()).toMatchObject({ target: "custom-dag", allow_write: false, fix_rounds: 0 });
    expect(sent().dag.map((n) => [n.id, n.agent, n.mode])).toEqual([
      ["research", "agent-researcher", "read-only"],
      ["code", "agent-developer", "read-only"],
      ["review", "agent-code-reviewer", "read-only"],
    ]);
    fireEvent.click(
      screen.getByRole("checkbox", { name: /Allow editing files/ }),
    );
    fireEvent.click(screen.getByTestId("preview-run-btn"));
    await waitFor(() =>
      expect(backend.find("POST", "preview")).toHaveLength(2),
    );
    // A rejected review goes back to the writer once.
    expect(sent()).toMatchObject({ allow_write: true, fix_rounds: 1 });
    expect(sent().dag[1]).toMatchObject({
      mode: "workspace-write",
      deps: ["research"],
    });

    // Choosing a team replaces the line-up.
    fireEvent.change(screen.getByLabelText("Target"), {
      target: { value: "quality" },
    });
    expect(screen.queryByTestId("lineup")).not.toBeInTheDocument();
  });
});
