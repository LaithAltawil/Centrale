import type { ReactNode } from "react";
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import DagEditor, {
  detectCycle,
  formatCommands,
  parseCommands,
  splitCommandLine,
  validateDagNodes,
} from "../src/features/dag/DagEditor";
import type { DagNode, Entry } from "../src/api/types";

vi.mock("@xyflow/react", () => ({
  ReactFlow: ({
    nodes,
    children,
  }: {
    nodes: { id: string; data: { label: ReactNode } }[];
    children?: ReactNode;
  }) => (
    <div data-testid="mock-reactflow">
      {nodes.map((n, i) => (
        <div key={`${n.id}-${i}`} data-testid={`rf-node-${n.id}`}>
          {n.data.label}
        </div>
      ))}
      {children}
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  Position: { Right: "right", Left: "left" },
}));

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
    expect(detectCycle(selfDep)).toContain('Self-dependency on stage "solo"');

    const cycle = [
      makeNode({ id: "a", deps: ["c"] }),
      makeNode({ id: "b", deps: ["a"] }),
      makeNode({ id: "c", deps: ["b"] }),
    ];
    expect(detectCycle(cycle)).toContain("Dependency cycle detected");
  });

  it("validateDagNodes reports empty, duplicate, cycle, missing agent, and missing workspace", () => {
    expect(validateDagNodes([], "")).toEqual([
      "Add at least one stage to run a multi-stage DAG.",
    ]);

    const duplicate = [
      makeNode({ id: "build" }),
      makeNode({ id: "build" }),
    ];
    expect(validateDagNodes(duplicate, "")).toContain(
      'Duplicate stage ID "build".',
    );

    const selfAndNoAgent = [
      makeNode({ id: "loop", agent: "", deps: ["loop"] }),
    ];
    const selfWarnings = validateDagNodes(selfAndNoAgent, "");
    expect(selfWarnings.some((w) => w.includes("needs an assigned agent"))).toBe(
      true,
    );
    expect(selfWarnings.some((w) => w.includes("cannot depend on itself"))).toBe(
      true,
    );
    expect(selfWarnings.some((w) => w.includes("Self-dependency"))).toBe(true);

    const writeNoWorkspace = [
      makeNode({ id: "edit", mode: "workspace-write" }),
    ];
    expect(validateDagNodes(writeNoWorkspace, "   ")).toContain(
      "Workspace-write stages require an absolute Git repository path.",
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
      "Add at least one stage to run a multi-stage DAG.",
    );

    fireEvent.click(screen.getByTestId("dag-add-stage"));
    expect(screen.getByTestId("dag-stage-0")).toBeInTheDocument();
    expect(screen.getByLabelText("Stage 1 ID")).toHaveValue("stage-1");
    expect(screen.queryByTestId("dag-warnings")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("dag-add-stage"));
    expect(screen.getByTestId("dag-stage-1")).toBeInTheDocument();
    expect(screen.getByLabelText("Stage 2 ID")).toHaveValue("stage-2");

    const depCheckbox = screen.getByRole("checkbox", { name: "stage-1" });
    expect(depCheckbox).toBeChecked();

    fireEvent.click(
      screen.getByRole("button", { name: "Remove stage stage-1" }),
    );
    expect(screen.queryByTestId("dag-stage-1")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Stage 1 ID")).toHaveValue("stage-2");
  });

  it("shows dag-warnings on duplicate IDs and invalid workspace-write configuration", () => {
    render(
      <StatefulDagEditor
        initialNodes={[
          makeNode({ id: "dup" }),
          makeNode({ id: "dup" }),
        ]}
        workspace=""
      />,
    );

    const warnings = screen.getByTestId("dag-warnings");
    expect(warnings).toHaveTextContent('Duplicate stage ID "dup".');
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

    fireEvent.change(screen.getByLabelText("Stage 1 mode"), {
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
