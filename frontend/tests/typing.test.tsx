import { readFileSync } from "node:fs";
import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import DagEditor from "../src/features/dag/DagEditor";
import Catalog from "../src/features/library/Catalog";
import type { DagNode } from "../src/api/types";
import { installFakeBackend } from "./fakeBackend";

vi.mock("@xyflow/react", () => ({
  ReactFlow: () => null,
  Background: () => null,
  Controls: () => null,
  Position: { Right: "right", Left: "left" },
}));

afterEach(() => vi.unstubAllGlobals());

const node: DagNode = {
  id: "edit",
  agent: "coder",
  deps: [],
  duty: "",
  mode: "workspace-write",
  allowed_paths: [],
  verify_commands: [],
  require_approval: false,
  fallback_model: "",
};

let latest: DagNode[] = [];
let replace: (nodes: DagNode[]) => void = () => {};
function Harness() {
  const [nodes, setNodes] = useState<DagNode[]>([node]);
  latest = nodes;
  replace = setNodes;
  return (
    <DagEditor
      nodes={nodes}
      onChange={setNodes}
      agents={[{ id: "coder", name: "Coder", enabled: true }]}
      models={[]}
      workspace="C:/repo"
      allowWrite
      onAllowWriteChange={() => {}}
    />
  );
}

/** Appends one character at a time to whatever the field currently shows. */
function type(field: HTMLElement, text: string) {
  for (const ch of text) {
    fireEvent.change(field, {
      target: { value: (field as HTMLInputElement).value + ch },
    });
  }
}

describe("free-text fields keep what you type", () => {
  it("DagEditor allowed paths keeps spaces, newlines and commas", () => {
    render(<Harness />);
    const field = screen.getByLabelText("Allowed paths (comma or newline separated)");
    type(field, "src/, my docs/\ntests/\n");
    expect(field).toHaveValue("src/, my docs/\ntests/\n");
    expect(latest[0].allowed_paths).toEqual(["src/", "my docs/", "tests/"]);
  });

  it("DagEditor verify commands keeps spaces, newlines and open quotes", () => {
    render(<Harness />);
    const field = screen.getByLabelText("Verify commands (one per line)");
    type(field, 'pytest -q\nnpm run "type check" ');
    expect(field).toHaveValue('pytest -q\nnpm run "type check" ');
    expect(latest[0].verify_commands).toEqual([
      ["pytest", "-q"],
      ["npm", "run", "type check"],
    ]);
  });

  it("DagEditor textareas reflect outside changes", () => {
    render(<Harness />);
    const field = screen.getByLabelText("Allowed paths (comma or newline separated)");
    type(field, "src/, ");
    act(() =>
      replace([{ ...node, allowed_paths: ["docs/"], verify_commands: [["make"]] }]),
    );
    expect(field).toHaveValue("docs/");
    expect(screen.getByLabelText("Verify commands (one per line)")).toHaveValue("make");
  });

  it("Catalog keywords keeps commas and spaces, and saves parsed values", async () => {
    const backend = installFakeBackend();
    render(<Catalog kind="skills" state={backend.state} reload={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit TDD" }));
    const dialog = screen.getByRole("dialog");
    const field = within(dialog).getByLabelText("Keywords (comma separated)");
    type(field, ", unit test, ");
    expect(field).toHaveValue("test, unit test, ");
    fireEvent.click(within(dialog).getByRole("button", { name: "Save skill" }));
    await waitFor(() => expect(backend.find("PUT", "skills/tdd")).toHaveLength(1));
    expect(backend.find("PUT", "skills/tdd")[0].body).toMatchObject({
      keywords: ["test", "unit test"],
    });
  });
});

describe("Inspector notice styling", () => {
  it("does not depend on the lazy-loaded Projects stylesheet", () => {
    expect(readFileSync("src/styles/style.css", "utf8")).toContain(".project-notice");
  });
});
