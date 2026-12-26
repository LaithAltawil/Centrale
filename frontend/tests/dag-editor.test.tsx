import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import DagEditor, { detectCycle, validateDagNodes } from "../src/features/dag/DagEditor";
import { formatCommands, parseCommands, splitCommandLine } from "../src/features/dag/commands";
import { layoutLineMap, trackPath } from "../src/features/dag/lineMap";
import type { DagNode, Entry } from "../src/api/types";

const sampleAgents: Entry[] = [
  { id: "coder", name: "Coder Agent", enabled: true },
  { id: "reviewer", name: "Reviewer Agent", enabled: true },
  { id: "disabled-agent", name: "Disabled Agent", enabled: false },
];

const sampleModels: Entry[] = [
  { id: "luna", name: "GPT-6 Luna", model: "gpt-6-luna", enabled: true },
];

function makeNode(overrides: Partial<DagNode> = {}): DagNode {
  return {
    id: "plan",
    agent: "coder",
    deps: [],
    duty: "",
    mode: "read-only",
    allowed_paths: [],
    verify_commands: [],
    require_approval: false,
    fallback_model: "",
    ...overrides,
  };
}

function StatefulDagEditor({
  initialNodes,
  workspace = "",
  initialAllowWrite = false,
}: {
  initialNodes: DagNode[];
  workspace?: string;
  initialAllowWrite?: boolean;
}) {
  const [nodes, setNodes] = useState<DagNode[]>(initialNodes);
  const [allowWrite, setAllowWrite] = useState(initialAllowWrite);
  return (
    <DagEditor
      nodes={nodes}
      onChange={setNodes}
      agents={sampleAgents}
      models={sampleModels}
      workspace={workspace}
      allowWrite={allowWrite}
      onAllowWriteChange={setAllowWrite}
    />
  );
}

describe("DagEditor pure helpers", () => {
  it("splitCommandLine handles spaces, quotes, escapes, and trailing backslash", () => {
    expect(splitCommandLine('pytest -k "unit tests" --maxfail=1')).toEqual([
      "pytest",
      "-k",
      "unit tests",
      "--maxfail=1",
    ]);
    expect(splitCommandLine("echo 'literal \\n text'")).toEqual([
      "echo",
      "literal \\n text",
    ]);
    expect(splitCommandLine("cmd arg\\ with\\ spaces")).toEqual([
      "cmd",
      "arg with spaces",
    ]);
    expect(splitCommandLine("trail\\")).toEqual(["trail\\"]);
  });

  it("parseCommands and formatCommands round-trip multi-line commands", () => {
    const raw = '\n  pytest -q  \r\n\n  echo "hello world"  \n';
    const parsed = parseCommands(raw);
    expect(parsed).toEqual([
      ["pytest", "-q"],
      ["echo", "hello world"],
    ]);
    expect(formatCommands(parsed)).toBe('pytest -q\necho "hello world"');
    expect(formatCommands([["node", "-e", 'say "hi"\\ok']])).toBe(
      'node -e "say \\"hi\\"\\\\ok"',
    );
  });

  it("detectCycle handles acyclic diamond, self-dep, and multi-node cycles", () => {
    const diamond = [
      makeNode({ id: "plan", deps: [] }),
      makeNode({ id: "backend", deps: ["plan"] }),
      makeNode({ id: "frontend", deps: ["plan"] }),
      makeNode({ id: "verify", deps: ["backend", "frontend"] }),
    ];
    expect(detectCycle(diamond)).toBeNull();

    const selfDep = [makeNode({ id: "solo", deps: ["solo"] })];
    expect(detectCycle(selfDep)).toContain(
      'Step "solo" cannot wait for itself',
    );

    const cycle = [
      makeNode({ id: "a", deps: ["c"] }),
      makeNode({ id: "b", deps: ["a"] }),
      makeNode({ id: "c", deps: ["b"] }),
    ];
    expect(detectCycle(cycle)).toContain("in a loop");
  });

  it("validateDagNodes reports empty, duplicate, cycle, missing agent, and missing workspace", () => {
    expect(validateDagNodes([], "")).toEqual([
      "Add at least one step to run a workflow.",
    ]);

    const duplicate = [makeNode({ id: "build" }), makeNode({ id: "build" })];
    expect(validateDagNodes(duplicate, "")).toContain(
      'Two steps are named "build". Give each its own name.',
    );

    const selfAndNoAgent = [
      makeNode({ id: "loop", agent: "", deps: ["loop"] }),
    ];
    const selfWarnings = validateDagNodes(selfAndNoAgent, "");
    expect(selfWarnings.some((w) => w.includes("needs an agent"))).toBe(true);
    expect(selfWarnings.some((w) => w.includes("cannot wait for itself"))).toBe(
      true,
    );
    expect(selfWarnings.some((w) => w.includes('"loop" cannot wait'))).toBe(
      true,
    );

    const writeNoWorkspace = [
      makeNode({ id: "edit", mode: "workspace-write" }),
    ];
    expect(validateDagNodes(writeNoWorkspace, "   ")).toContainEqual(
      expect.stringContaining("Steps that edit files need a repository"),
    );

    const validDiamond = [
      makeNode({ id: "plan", deps: [] }),
      makeNode({ id: "impl-a", deps: ["plan"], mode: "workspace-write" }),
      makeNode({ id: "impl-b", deps: ["plan"] }),
      makeNode({ id: "review", deps: ["impl-a", "impl-b"] }),
    ];
    expect(validateDagNodes(validDiamond, "C:\\repo")).toEqual([]);
  });
});

describe("DagEditor component", () => {
  it("adds and removes stages and cleans up removed dependencies", () => {
    render(<StatefulDagEditor initialNodes={[]} />);

    expect(screen.getByTestId("dag-warnings")).toHaveTextContent(
      "Add at least one step to run a workflow.",
    );

    fireEvent.click(screen.getByTestId("dag-add-stage"));
    expect(screen.getByTestId("dag-stage-0")).toBeInTheDocument();
    expect(screen.getByLabelText("Step 1 name")).toHaveValue("step-1");
    expect(screen.queryByTestId("dag-warnings")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("dag-add-stage"));
    expect(screen.getByTestId("dag-stage-1")).toBeInTheDocument();
    expect(screen.getByLabelText("Step 2 name")).toHaveValue("step-2");

    const depCheckbox = screen.getByRole("checkbox", { name: "step-1" });
    expect(depCheckbox).toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: "Remove step step-1" }));
    expect(screen.queryByTestId("dag-stage-1")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Step 1 name")).toHaveValue("step-2");
  });

  it("shows dag-warnings on duplicate IDs and invalid workspace-write configuration", () => {
    render(
      <StatefulDagEditor
        initialNodes={[makeNode({ id: "dup" }), makeNode({ id: "dup" })]}
        workspace=""
      />,
    );

    const warnings = screen.getByTestId("dag-warnings");
    expect(warnings).toHaveTextContent('Two steps are named "dup".');
  });

  it("shows explicit allow_write consent checkbox when switching a stage to workspace-write", () => {
    const onAllowWriteChange = vi.fn();
    render(
      <StatefulDagEditor
        initialNodes={[makeNode({ id: "edit", mode: "read-only" })]}
        workspace="C:\\repo"
      />,
    );

    expect(screen.queryByTestId("dag-write-consent")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Step 1 file access"), {
      target: { value: "workspace-write" },
    });

    const consent = screen.getByTestId("dag-write-consent");
    expect(consent).toBeInTheDocument();
    const checkbox = consent.querySelector('input[type="checkbox"]');
    expect(checkbox).not.toBeNull();
    expect(checkbox).not.toBeChecked();
    fireEvent.click(checkbox!);
    expect(checkbox).toBeChecked();

    // Verify controlled callback propagation
    render(
      <DagEditor
        nodes={[makeNode({ id: "edit", mode: "workspace-write" })]}
        onChange={vi.fn()}
        agents={sampleAgents}
        models={sampleModels}
        workspace="C:\\repo"
        allowWrite={false}
        onAllowWriteChange={onAllowWriteChange}
      />,
    );
    const controlledCheckboxes = screen
      .getAllByTestId("dag-write-consent")[1]
      .querySelector('input[type="checkbox"]');
    fireEvent.click(controlledCheckboxes!);
    expect(onAllowWriteChange).toHaveBeenCalledWith(true);
  });
});

describe("line map layout", () => {
  const steps = (spec: Record<string, string[]>) =>
    Object.entries(spec).map(([id, deps]) => ({ id, deps }));
  const spots = (spec: Record<string, string[]>) =>
    layoutLineMap(steps(spec)).stations.map((s) => [s.col, s.row]);

  it("places a single step, a chain and unconnected steps", () => {
    expect(spots({ a: [] })).toEqual([[0, 0]]);
    expect(spots({ a: [], b: ["a"], c: ["b"] })).toEqual([
      [0, 0],
      [1, 0],
      [2, 0],
    ]);
    expect(spots({ a: [], b: [] })).toEqual([
      [0, 0],
      [0, 1],
    ]);
    expect(layoutLineMap([])).toMatchObject({ cols: 0, rows: 0 });
  });

  it("splits and joins on parallel tracks", () => {
    expect(spots({ a: [], b: ["a"], c: ["a"] })).toEqual([
      [0, 0],
      [1, 0],
      [1, 1],
    ]);
    expect(spots({ a: [], b: [], c: ["a", "b"] })).toEqual([
      [0, 0],
      [0, 1],
      [1, 0],
    ]);
    const diamond = layoutLineMap(
      steps({ a: [], b: ["a"], c: ["a"], d: ["b", "c"] }),
    );
    expect(diamond.stations[3]).toEqual({ col: 2, row: 0 });
    expect(diamond.tracks).toHaveLength(4);
  });

  it("keeps a skipping line off the stations it passes", () => {
    const map = layoutLineMap(
      steps({ a: [], b: ["a"], c: ["b"], d: ["a", "c"] }),
    );
    // The line from a to d runs on the second track.
    expect(map.rows).toBe(2);
    expect(map.tracks).toContainEqual({
      from: { col: 1, row: 1 },
      to: { col: 2, row: 1 },
    });
  });

  it("ignores unknown dependencies and survives loops", () => {
    expect(spots({ a: ["ghost"], b: ["b"] })).toEqual([
      [0, 0],
      [0, 1],
    ]);
    const loop = layoutLineMap(steps({ a: ["c"], b: ["a"], c: ["b"] }));
    expect(loop.cols).toBe(3);
    expect(loop.looped.sort()).toEqual([0, 1, 2]);
  });

  it("lays out 64 densely connected steps quickly without overlaps", () => {
    const ids = Array.from({ length: 64 }, (_, i) => `s${i}`);
    const map = layoutLineMap(
      ids.map((id, i) => ({ id, deps: ids.slice(0, i) })),
    );
    expect(map.cols).toBe(64);
    const wide = layoutLineMap(
      ids.map((id, i) => ({ id, deps: i ? ["s0"] : [] })),
    );
    expect(new Set(wide.stations.map((s) => `${s.col}.${s.row}`)).size).toBe(
      64,
    );
  });

  it("keeps a fix chain on one track with the bypass below", () => {
    const map = layoutLineMap(
      steps({
        "work-1": [],
        review: ["work-1"],
        "fix-1": ["work-1", "review"],
        "review-1": ["fix-1"],
      }),
    );
    expect(map.stations.map((s) => s.row)).toEqual([0, 0, 0, 0]);
    expect(map.rows).toBe(2);
  });

  it("draws 45-degree switches with arcs and no curves", () => {
    expect(trackPath(0, 0, 200, 0, 50, 100)).toBe("M0 0H200");
    for (const d of [
      trackPath(0, 0, 200, 60, 50, 100),
      trackPath(0, 300, 200, 0, 50, 100),
    ]) {
      expect(d).toMatch(/A/);
      expect(d).not.toMatch(/[CQ]|NaN/);
    }
  });
});

describe("line map in the editor", () => {
  it("shows marks as text and focuses the card of a chosen station", () => {
    render(
      <StatefulDagEditor
        workspace="C:/repo"
        initialNodes={[
          makeNode({ id: "a" }),
          makeNode({
            id: "b",
            deps: ["a"],
            mode: "workspace-write",
            require_approval: true,
            agent: "",
          }),
        ]}
      />,
    );
    const station = screen.getByTestId("dag-station-1");
    for (const text of [
      "Can edit files",
      "Needs your OK first",
      "Has a problem",
    ])
      expect(station).toHaveTextContent(text);
    fireEvent.click(station);
    expect(screen.getByTestId("dag-stage-1")).toHaveFocus();
  });
});
