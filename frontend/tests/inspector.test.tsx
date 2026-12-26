import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Inspector from "../src/features/inspector/Inspector";
import type { Log, Run, Task, TraceEvent } from "../src/api/types";

const apiMock =
  vi.fn<(path: string, method?: string, body?: unknown) => Promise<unknown>>();
const confirmDialogMock =
  vi.fn<(message: string, title?: string) => Promise<boolean>>();

vi.mock("../src/api/client", async () => {
  const actual =
    await vi.importActual<typeof import("../src/api/client")>(
      "../src/api/client",
    );
  return {
    ...actual,
    api: (path: string, method?: string, body?: unknown) =>
      apiMock(path, method, body),
  };
});

vi.mock("../src/api/desktop", async () => {
  const actual =
    await vi.importActual<typeof import("../src/api/desktop")>(
      "../src/api/desktop",
    );
  return {
    ...actual,
    confirmDialog: (message: string, title?: string) =>
      confirmDialogMock(message, title),
  };
});

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: "task-1",
    deps: [],
    profile: "coder",
    provider: "codex",
    status: "awaiting_approval",
    mode: "workspace-write",
    text: "Proposed change ready.",
    ...overrides,
  };
}

function makeRun(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-123",
    objective: "Ship v1.0",
    target: "team-core",
    status: "paused",
    workspace: "C:\\repo",
    result: "",
    created: "2026-12-24T10:00:00.000Z",
    tasks: [makeTask()],
    ...overrides,
  };
}

function makeTrace(overrides: Partial<TraceEvent> = {}): TraceEvent {
  return {
    seq: 1,
    run_id: "run-123",
    task_id: "task-1",
    kind: "stdout",
    body: { line: "hello" },
    created: "2026-12-24T10:00:01.000Z",
    ...overrides,
  };
}

describe("Inspector", () => {
  beforeEach(() => {
    apiMock.mockReset();
    confirmDialogMock.mockReset();
    apiMock.mockImplementation((path: string) => {
      if (path.endsWith("/events")) return Promise.resolve<Log[]>([]);
      if (path.includes("/traces")) return Promise.resolve<TraceEvent[]>([]);
      return Promise.resolve({ ok: true });
    });
    confirmDialogMock.mockResolvedValue(true);
  });

  it("renders hitl-banner for awaiting_approval task and fires approve, reject, steer, and cancel", async () => {
    const onRefresh = vi.fn();
    render(
      <Inspector
        run={makeRun()}
        act={vi.fn()}
        busy={false}
        onRefresh={onRefresh}
      />,
    );

    const banner = await screen.findByTestId("hitl-banner");
    expect(banner).toHaveTextContent("A step needs your approval");

    fireEvent.click(within(banner).getByRole("button", { name: /^Open / }));
    expect(screen.getByTestId("panel-hitl")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("task-approve-btn"));
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        "runs/run-123/tasks/task-1/approve",
        "POST",
        undefined,
      );
    });

    fireEvent.change(
      screen.getByPlaceholderText(/Explain what should be changed/i),
      {
        target: { value: "Add edge-case test" },
      },
    );
    fireEvent.click(screen.getByTestId("task-reject-btn"));
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        "runs/run-123/tasks/task-1/reject",
        "POST",
        { reason: "Add edge-case test" },
      );
    });

    fireEvent.change(
      screen.getByPlaceholderText(/Provide corrective guidance/i),
      {
        target: { value: "Keep diff minimal" },
      },
    );
    fireEvent.click(screen.getByTestId("task-steer-btn"));
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        "runs/run-123/tasks/task-1/steer",
        "POST",
        { note: "Keep diff minimal" },
      );
    });

    fireEvent.click(screen.getByTestId("task-cancel-btn"));
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        "runs/run-123/tasks/task-1/cancel",
        "POST",
        undefined,
      );
    });

    expect(onRefresh).toHaveBeenCalledTimes(4);
  });

  it("merges stored /traces with liveTraces deduped by seq and filters by kind", async () => {
    const stored: TraceEvent[] = [
      makeTrace({ seq: 1, kind: "stdout", body: { msg: "from-api-1" } }),
      makeTrace({ seq: 2, kind: "tool_call", body: { msg: "from-api-2" } }),
    ];
    const liveTraces: TraceEvent[] = [
      makeTrace({ seq: 2, kind: "tool_call", body: { msg: "from-live-2" } }),
      makeTrace({ seq: 3, kind: "stderr", body: { msg: "from-live-3" } }),
      makeTrace({
        seq: 4,
        run_id: "other-run",
        kind: "stdout",
        body: { msg: "ignore-me" },
      }),
    ];

    apiMock.mockImplementation((path: string) => {
      if (path.endsWith("/events")) return Promise.resolve<Log[]>([]);
      if (path.includes("/traces")) return Promise.resolve(stored);
      return Promise.resolve({ ok: true });
    });

    render(
      <Inspector
        run={makeRun()}
        act={vi.fn()}
        busy={false}
        liveTraces={liveTraces}
      />,
    );

    fireEvent.click(screen.getByTestId("inspector-tab-traces"));

    const consoleEl = await screen.findByTestId("trace-console");
    await waitFor(() => {
      expect(consoleEl).toHaveTextContent("from-api-1");
    });
    expect(consoleEl).toHaveTextContent("from-live-2");
    expect(consoleEl).not.toHaveTextContent("from-api-2");
    expect(consoleEl).toHaveTextContent("from-live-3");
    expect(consoleEl).not.toHaveTextContent("ignore-me");
    expect(screen.getByTestId("inspector-tab-traces")).toHaveTextContent(
      "Activity (3)",
    );

    fireEvent.change(screen.getByLabelText("Filter traces by kind"), {
      target: { value: "stderr" },
    });
    expect(consoleEl).not.toHaveTextContent("from-api-1");
    expect(consoleEl).not.toHaveTextContent("from-live-2");
    expect(consoleEl).toHaveTextContent("from-live-3");
  });

  it("renders unified diff, secret_hits warning, verifier cards, and gates export-branch with confirmation", async () => {
    const patch = [
      "--- a/src/app.ts",
      "+++ b/src/app.ts",
      "@@ -1,2 +1,2 @@",
      "-const oldVal = 1;",
      "+const newVal = 2;",
    ].join("\n");

    const run = makeRun({
      status: "completed",
      tasks: [
        makeTask({
          status: "completed",
          files: ["src/app.ts"],
          patch,
          secret_hits: ["AWS_SECRET_ACCESS_KEY"],
          verifiers: [
            {
              argv: ["pytest", "-q"],
              exit_code: 1,
              stdout: "1 failed, 12 passed",
              stderr: "",
              passed: false,
              duration_ms: 420,
            },
            {
              argv: ["npm", "run", "typecheck"],
              exit_code: 0,
              stdout: "OK",
              stderr: "",
              passed: true,
              duration_ms: 150,
            },
          ],
        }),
      ],
    });

    render(<Inspector run={run} act={vi.fn()} busy={false} />);
    fireEvent.click(screen.getByTestId("inspector-tab-diff"));

    const secretBanner = await screen.findByTestId("secret-hits-banner");
    expect(secretBanner).toHaveTextContent("AWS_SECRET_ACCESS_KEY");

    const diffView = screen.getByTestId("diff-view");
    expect(diffView).toHaveTextContent("-const oldVal = 1;");
    expect(diffView).toHaveTextContent("+const newVal = 2;");
    expect(diffView.querySelector(".diff-add")).toHaveTextContent(
      "+const newVal = 2;",
    );
    expect(diffView.querySelector(".diff-del")).toHaveTextContent(
      "-const oldVal = 1;",
    );
    expect(diffView.querySelector(".diff-hunk")).toHaveTextContent(
      "@@ -1,2 +1,2 @@",
    );

    const cards = screen.getAllByTestId("verifier-card");
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent("pytest -q");
    expect(cards[0]).toHaveTextContent("exit 1");
    expect(cards[0]).toHaveTextContent("420 ms");
    expect(cards[0]).toHaveTextContent("1 failed, 12 passed");
    expect(cards[1]).toHaveTextContent("passed");
    expect(cards[1]).toHaveTextContent("150 ms");

    const branchInput = screen.getByLabelText("Export branch name");
    fireEvent.change(branchInput, {
      target: { value: "feat/exported-patch" },
    });

    confirmDialogMock.mockResolvedValueOnce(false);
    fireEvent.click(screen.getByTestId("export-branch-btn"));
    await waitFor(() => {
      expect(confirmDialogMock).toHaveBeenCalledTimes(1);
    });
    expect(apiMock).not.toHaveBeenCalledWith(
      "runs/run-123/tasks/task-1/export-branch",
      "POST",
      expect.anything(),
    );

    confirmDialogMock.mockResolvedValueOnce(true);
    fireEvent.click(screen.getByTestId("export-branch-btn"));
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        "runs/run-123/tasks/task-1/export-branch",
        "POST",
        { approved: true, branch_name: "feat/exported-patch" },
      );
    });

    // A blocked export needs a second, explicit yes.
    const exports = () =>
      apiMock.mock.calls.filter((c) => String(c[0]).endsWith("export-branch"));
    const blocked = new Error(
      "Export blocked: possible secrets in config.py. Review them, then set allow_secrets to export anyway.",
    );
    for (const answer of [false, true]) {
      apiMock.mockClear();
      confirmDialogMock.mockClear();
      apiMock.mockRejectedValueOnce(blocked);
      confirmDialogMock
        .mockResolvedValueOnce(true)
        .mockResolvedValueOnce(answer);
      fireEvent.change(branchInput, { target: { value: "feat/two" } });
      await waitFor(() =>
        expect(screen.getByTestId("export-branch-btn")).toBeEnabled(),
      );
      fireEvent.click(screen.getByTestId("export-branch-btn"));
      await waitFor(() => expect(confirmDialogMock).toHaveBeenCalledTimes(2));
      expect(confirmDialogMock.mock.calls[1][0]).toContain("config.py");
      await waitFor(() => expect(exports()).toHaveLength(answer ? 2 : 1));
    }
    expect(exports()[1][2]).toEqual({
      approved: true,
      branch_name: "feat/two",
      allow_secrets: true,
    });
  });

  it("gates Resume Run and Delete Run with confirmDialog", async () => {
    const act = vi.fn().mockResolvedValue(undefined);
    const onDelete = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <Inspector
        run={makeRun({ status: "failed" })}
        act={act}
        busy={false}
        onDelete={onDelete}
      />,
    );

    confirmDialogMock.mockResolvedValueOnce(false);
    fireEvent.click(screen.getByTestId("resume-run-btn"));
    await waitFor(() => expect(confirmDialogMock).toHaveBeenCalledTimes(1));
    expect(act).not.toHaveBeenCalled();

    confirmDialogMock.mockResolvedValueOnce(true);
    fireEvent.click(screen.getByTestId("resume-run-btn"));
    await waitFor(() =>
      expect(act).toHaveBeenCalledWith("resume", {
        approved: true,
        add_tokens: 0,
      }),
    );

    confirmDialogMock.mockResolvedValueOnce(false);
    fireEvent.click(screen.getByTestId("delete-run-btn"));
    await waitFor(() => expect(confirmDialogMock).toHaveBeenCalledTimes(3));
    expect(onDelete).not.toHaveBeenCalled();

    confirmDialogMock.mockResolvedValueOnce(true);
    fireEvent.click(screen.getByTestId("delete-run-btn"));
    await waitFor(() => expect(onDelete).toHaveBeenCalledWith("run-123"));

    rerender(
      <Inspector
        run={makeRun({ status: "running" })}
        act={act}
        busy={false}
        onDelete={onDelete}
      />,
    );
    expect(screen.queryByTestId("delete-run-btn")).not.toBeInTheDocument();
    expect(screen.queryByTestId("resume-run-btn")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledTimes(4);
    });
  });
});

describe("Inspector line map", () => {
  const chain = [
    makeTask({ id: "work-1", status: "completed" }),
    makeTask({
      id: "review",
      profile: "reviewer",
      deps: ["work-1"],
      status: "completed",
      is_review: true,
      verdict: "changes",
    }),
    makeTask({
      id: "fix-1",
      deps: ["work-1", "review"],
      status: "running",
      origin: "fix",
      round: 1,
    }),
    makeTask({
      id: "review-1",
      deps: ["fix-1"],
      status: "pending",
      origin: "fix",
      round: 1,
      is_review: true,
    }),
  ];

  it("shows each step's state and selects the step of a station", async () => {
    apiMock.mockResolvedValue([]);
    render(
      <Inspector run={makeRun({ tasks: chain })} act={vi.fn()} busy={false} />,
    );
    const map = screen.getByRole("list", { name: "Steps in run order" });
    expect(within(map).getAllByRole("button")).toHaveLength(4);
    expect(screen.getByTestId("map-station-review")).toHaveTextContent(
      "Changes requested",
    );
    expect(screen.getByTestId("map-station-fix-1")).toHaveTextContent(
      /Fix 1.*Running/,
    );
    fireEvent.click(screen.getByTestId("map-station-fix-1"));
    expect(screen.getByTestId("map-station-fix-1")).toHaveAttribute(
      "aria-current",
      "step",
    );
    expect(screen.getByRole("heading", { name: "Fix 1" })).toBeInTheDocument();
  });

  it("has no map for a single step", () => {
    apiMock.mockResolvedValue([]);
    render(<Inspector run={makeRun()} act={vi.fn()} busy={false} />);
    expect(screen.queryByText("How steps connect")).not.toBeInTheDocument();
  });
});
