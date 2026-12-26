import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Inspector from "../src/features/inspector/Inspector";
import type { Run, Task } from "../src/api/types";
import { installFakeBackend } from "./fakeBackend";

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

// The "++ plus" line is content, not a file header.
const patch = [
  "diff --git a/src/a.py b/src/a.py",
  "--- a/src/a.py",
  "+++ b/src/a.py",
  "@@ -3,3 +3,4 @@",
  " keep",
  "-old",
  "+new",
  "+++ plus",
  " tail",
].join("\n");

const task = (over: Partial<Task>): Task => ({
  id: "work-1",
  deps: [],
  profile: "Coder",
  provider: "codex",
  status: "completed",
  mode: "workspace-write",
  ...over,
});

const run = (over: Partial<Run> = {}): Run => ({
  id: "run-1",
  objective: "Fix the parser",
  target: "coder",
  status: "completed",
  workspace: "C:/repo",
  result: "",
  created: "2026-12-24T10:00:00.000Z",
  tasks: [
    task({ patch, files: ["src/a.py"], limit: 9000 } as Partial<Task>),
    task({
      id: "review",
      profile: "Checker",
      deps: ["work-1"],
      mode: "read-only",
      is_review: true,
      verdict: "unclear",
      limit: 1000,
    } as Partial<Task>),
  ],
  ...over,
});

const posts = (backend: ReturnType<typeof installFakeBackend>, end: string) =>
  backend.calls.filter((c) => c.method === "POST" && c.path.endsWith(end));

function openChanges(value = run()) {
  render(<Inspector run={value} act={vi.fn()} busy={false} />);
  fireEvent.click(screen.getByTestId("inspector-tab-diff"));
}

describe("review and fix steps", () => {
  it("never implies approval without a clear verdict, and names rounds", () => {
    installFakeBackend();
    const value = run();
    value.tasks.push(
      task({ id: "fix-1", origin: "fix", round: 1 }),
      task({ id: "follow-1", origin: "follow_up", round: 1 }),
      task({ id: "review-2", is_review: true, verdict: "changes" }),
    );
    render(<Inspector run={value} act={vi.fn()} busy={false} />);
    const steps = document.querySelector(".stages ol") as HTMLElement;
    for (const text of [
      "No clear verdict",
      "Changes requested",
      "Fix 1",
      "Follow-up 1",
    ])
      expect(steps).toHaveTextContent(text);
    expect(steps).not.toHaveTextContent("Approved");
  });
});

describe("follow up", () => {
  it("collects, edits and removes line comments by mouse and keyboard, then sends", async () => {
    const backend = installFakeBackend();
    openChanges();
    const line = (n: number) =>
      screen.getByRole("button", {
        name: new RegExp(`Comment on src/a.py line ${n}:`),
      });
    // New-side lines only: keep=3, new=4, "++ plus"=5, tail=6.
    expect(
      within(screen.getByTestId("diff-view")).getAllByRole("button"),
    ).toHaveLength(4);
    expect(line(5)).toHaveAccessibleName(/\+\+ plus/);
    const form = screen.getByTestId("follow-up");
    expect(form).toHaveTextContent(
      "Coder (Codex) continues this work and may use up to 10,000 more tokens",
    );
    const send = within(form).getByRole("button", { name: "Send follow-up" });
    expect(send).toBeDisabled();

    fireEvent.click(line(4));
    fireEvent.change(screen.getByLabelText("Comment for line 4"), {
      target: { value: "Rename" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save comment" }));
    fireEvent.keyDown(line(4), { key: "ArrowDown" });
    expect(line(5)).toHaveFocus();
    fireEvent.keyDown(line(5), { key: "Enter" });
    fireEvent.change(screen.getByLabelText("Comment for line 5"), {
      target: { value: "Drop" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save comment" }));
    fireEvent.click(
      screen.getAllByRole("button", { name: "Remove comment" })[1],
    );
    fireEvent.click(screen.getByRole("button", { name: "Edit comment" }));
    fireEvent.change(screen.getByLabelText("Comment for line 4"), {
      target: { value: "Rename it" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save comment" }));

    backend.confirm.mockReturnValueOnce(false);
    fireEvent.click(send);
    await waitFor(() => expect(backend.confirm).toHaveBeenCalled());
    expect(posts(backend, "follow-up")).toHaveLength(0);
    fireEvent.click(send);
    await waitFor(() => expect(posts(backend, "follow-up")).toHaveLength(1));
    expect(posts(backend, "follow-up")[0].body).toEqual({
      approved: true,
      task_id: "work-1",
      note: "",
      comments: [{ file: "src/a.py", line: 4, text: "Rename it" }],
      review: true,
    });
  });

  it("is not offered while the run is active", () => {
    installFakeBackend();
    openChanges(run({ status: "running" }));
    expect(screen.queryByTestId("follow-up")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Follow up" }),
    ).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("diff-view")).queryAllByRole("button"),
    ).toHaveLength(0);
  });
});

/** Answers each guarded POST with the next error, then succeeds. */
function blockThen(errors: string[], ok: unknown) {
  const inner = fetch;
  const bodies: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", (input: string, init: RequestInit = {}) => {
    if (!/export-branch|pull-request/.test(input)) return inner(input, init);
    bodies.push(JSON.parse(String(init.body)));
    const detail = errors.shift();
    return Promise.resolve(
      new Response(JSON.stringify(detail ? { detail } : ok), {
        status: detail ? 409 : 200,
      }),
    );
  });
  return bodies;
}

const FAILED = "Export blocked: checks failed in work-1.";
const SECRET = "Export blocked: possible secrets in a.py. Review them.";

describe("export and pull request guards", () => {
  it("needs a separate yes for failed checks and for secrets", async () => {
    const backend = installFakeBackend();
    const bodies = blockThen([SECRET, FAILED], {});
    openChanges();
    fireEvent.change(screen.getByLabelText("Export branch name"), {
      target: { value: "feat/x" },
    });
    fireEvent.click(screen.getByTestId("export-branch-btn"));
    await screen.findByText(/Exported changes/);
    expect(bodies).toHaveLength(3);
    expect(bodies[2]).toEqual({
      approved: true,
      branch_name: "feat/x",
      allow_secrets: true,
      allow_failed: true,
    });
    expect(backend.confirm.mock.calls[2][0]).toContain(
      "checks failed in work-1",
    );
  });

  it("stops when failed checks are not accepted", async () => {
    const backend = installFakeBackend();
    const bodies = blockThen([FAILED], {});
    backend.confirm.mockReturnValueOnce(true).mockReturnValueOnce(false);
    openChanges();
    fireEvent.change(screen.getByLabelText("Export branch name"), {
      target: { value: "feat/x" },
    });
    fireEvent.click(screen.getByTestId("export-branch-btn"));
    await waitFor(() => expect(backend.confirm).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.getByTestId("export-branch-btn")).toBeEnabled(),
    );
    expect(bodies).toHaveLength(1);
  });

  it.each([
    ["https://github.com/a/b/pull/3", true],
    ["javascript:alert(1)", false],
  ])(
    "opens a draft pull request, linking only GitHub URLs (%s)",
    async (url, linked) => {
      const backend = installFakeBackend();
      window.localStorage.setItem("centrale-issue-run-1", "7");
      const bodies = blockThen([FAILED], { url, branch: "b" });
      openChanges();
      fireEvent.click(
        screen.getByRole("button", { name: /Open draft pull request/ }),
      );
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent(
        "publishes the code to the project's GitHub repository",
      );
      const body = (
        within(dialog).getByLabelText("Description") as HTMLTextAreaElement
      ).value;
      expect(body).toContain("Fix the parser");
      expect(body).toContain("- src/a.py");
      expect(body).toContain("No checks ran.");
      expect(body).toContain("No clear verdict");
      expect(body).not.toContain("Approved");
      fireEvent.click(
        within(dialog).getByRole("button", { name: "Push and open draft" }),
      );
      await screen.findByText(/Draft pull request opened/);
      expect(bodies[1]).toMatchObject({
        approved: true,
        issue: 7,
        allow_failed: true,
        title: "Fix the parser",
      });
      expect(bodies[1]).not.toHaveProperty("allow_secrets");
      expect(backend.confirm).toHaveBeenCalledTimes(2);
      expect(screen.queryByRole("link", { name: url }) !== null).toBe(linked);
    },
  );
});
