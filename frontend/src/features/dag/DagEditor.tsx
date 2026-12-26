import { useEffect, useMemo, useRef, useState } from "react";
import { Plus, Trash2, AlertTriangle, ShieldAlert } from "lucide-react";
import type { DagNode, Entry } from "../../api/types";
import { useRawText } from "../../ui/useRawText";
import LineMapView from "./LineMapView";
import "./dag.css";

const SLUG_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

export function splitCommandLine(line: string): string[] {
  const args: string[] = [];
  let current = "";
  let quote: "'" | '"' | null = null;
  let escaping = false;

  for (const ch of line) {
    if (escaping) {
      // Only quotes, spaces and backslashes are escaped, so Windows paths
      // such as tests\unit stay as typed.
      if (!/[\s"'\\]/.test(ch)) current += "\\";
      current += ch;
      escaping = false;
      continue;
    }
    if (ch === "\\" && quote !== "'") {
      escaping = true;
      continue;
    }
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      continue;
    }
    if (/\s/.test(ch)) {
      if (current) {
        args.push(current);
        current = "";
      }
      continue;
    }
    current += ch;
  }
  if (escaping) current += "\\";
  if (current) args.push(current);
  return args;
}

/** True when a line opens a quote and never closes it. */
export const hasOpenQuote = (line: string) =>
  /["']/.test(line.replace(/\\.|"(?:\\.|[^"\\])*"|'[^']*'/g, ""));

export function formatCommands(cmds: string[][]): string {
  return cmds
    .map((argv) =>
      argv
        .map((arg) =>
          /[\s'"]|\\\\|\\$/.test(arg)
            ? `"${arg.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`
            : arg,
        )
        .join(" "),
    )
    .join("\n");
}

export function parseCommands(raw: string): string[][] {
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map(splitCommandLine)
    .filter((argv) => argv.length > 0);
}

const parsePaths = (raw: string) =>
  raw
    .split(/[\r\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
const formatPaths = (paths: string[]) => paths.join("\n");

function ListTextarea<T>({
  label,
  placeholder,
  value,
  format,
  parse,
  onChange,
}: {
  label: string;
  placeholder: string;
  value: T;
  format: (value: T) => string;
  parse: (raw: string) => T;
  onChange: (value: T) => void;
}) {
  const [raw, edit] = useRawText(value, format, parse, onChange);
  return (
    <label>
      {label}
      <textarea
        rows={3}
        value={raw}
        placeholder={placeholder}
        onChange={(e) => edit(e.target.value)}
      />
    </label>
  );
}

export function detectCycle(nodes: DagNode[]): string | null {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const state = new Map<string, 1 | 2>();

  function visit(id: string, trail: string[]): string | null {
    const node = byId.get(id);
    if (!node) return null;
    state.set(id, 1);
    for (const dep of node.deps) {
      if (dep === id) return `Step "${id}" cannot wait for itself.`;
      if (!byId.has(dep)) continue;
      const st = state.get(dep);
      if (st === 1) {
        return `These steps wait for each other in a loop: ${[...trail, id, dep].join(" -> ")}. Untick one of them under "Runs after".`;
      }
      if (!st) {
        const found = visit(dep, [...trail, id]);
        if (found) return found;
      }
    }
    state.set(id, 2);
    return null;
  }

  for (const node of nodes) {
    if (!node.id || state.has(node.id)) continue;
    const found = visit(node.id, []);
    if (found) return found;
  }
  return null;
}

/** Problems that belong to one step, shown on its card and in the summary. */
function stepProblems(nodes: DagNode[], index: number): string[] {
  const node = nodes[index];
  const id = node.id.trim();
  const who = id ? `Step "${node.id}"` : `Step ${index + 1}`;
  const problems: string[] = [];
  if (!id) problems.push(`Step ${index + 1} needs a name.`);
  else if (!SLUG_RE.test(id))
    problems.push(
      `${who}: start the name with a letter or number and use only letters, numbers, ".", "_" or "-".`,
    );
  else if (nodes.slice(0, index).some((n) => n.id.trim() === id))
    problems.push(`Two steps are named "${node.id}". Give each its own name.`);
  if (!node.agent) problems.push(`${who} needs an agent. Choose one.`);
  if (node.deps.includes(node.id))
    problems.push(`${who} cannot wait for itself.`);
  return problems;
}

export function validateDagNodes(
  nodes: DagNode[],
  workspace: string,
): string[] {
  if (!nodes.length) return ["Add at least one step to run a workflow."];
  const warnings = nodes.flatMap((_, i) => stepProblems(nodes, i));
  const cycle = detectCycle(nodes);
  if (cycle) warnings.push(cycle);
  if (nodes.some((n) => n.mode === "workspace-write") && !workspace.trim()) {
    warnings.push(
      "Steps that edit files need a repository. Enter its full folder path in the Git repository field.",
    );
  }
  return warnings;
}

function makeStageId(nodes: DagNode[]): string {
  const used = new Set(nodes.map((n) => n.id));
  for (let i = nodes.length + 1; i < 1000; i++) {
    const candidate = `step-${i}`;
    if (!used.has(candidate)) return candidate;
  }
  return `step-${Date.now()}`;
}

export type DagEditorProps = {
  nodes: DagNode[];
  onChange: (nodes: DagNode[]) => void;
  agents: Entry[];
  models: Entry[];
  workspace: string;
  allowWrite: boolean;
  onAllowWriteChange: (allowed: boolean) => void;
};

export default function DagEditor({
  nodes,
  onChange,
  agents,
  models,
  workspace,
  allowWrite,
  onAllowWriteChange,
}: DagEditorProps) {
  const warnings = useMemo(
    () => validateDagNodes(nodes, workspace),
    [nodes, workspace],
  );
  const hasWrite = nodes.some((n) => n.mode === "workspace-write");
  const availableModels = models.filter((m) => m.enabled);
  const enabledAgents = agents.filter((a) => a.enabled);
  const root = useRef<HTMLDivElement>(null);
  // Where focus goes after adding or removing a step, for keyboard users.
  const [focus, setFocus] = useState("");
  useEffect(() => {
    if (!focus) return;
    root.current?.querySelector<HTMLElement>(focus)?.focus();
    setFocus("");
  }, [focus]);

  function addStage() {
    const id = makeStageId(nodes);
    const defaultAgent = enabledAgents[0]?.id ?? agents[0]?.id ?? "";
    const prevId = nodes.length ? nodes[nodes.length - 1].id : "";
    onChange([
      ...nodes,
      {
        id,
        agent: defaultAgent,
        deps: prevId && SLUG_RE.test(prevId) ? [prevId] : [],
        duty: "",
        mode: "read-only",
        allowed_paths: [],
        verify_commands: [],
        require_approval: false,
        fallback_model: "",
      },
    ]);
    setFocus(`[data-step-name="${nodes.length}"]`);
  }

  function removeStage(index: number) {
    const removed = nodes[index]?.id;
    const next = nodes
      .filter((_, i) => i !== index)
      .map((n) => ({ ...n, deps: n.deps.filter((d) => d !== removed) }));
    onChange(next);
    setFocus('[data-testid="dag-add-stage"]');
  }

  function updateStage(index: number, patch: Partial<DagNode>) {
    const oldId = nodes[index].id;
    const next = nodes.map((n, i) => (i === index ? { ...n, ...patch } : n));
    if (patch.id !== undefined && patch.id !== oldId && oldId) {
      const updated = next.map((n, i) =>
        i === index
          ? n
          : {
              ...n,
              deps: n.deps.map((d) => (d === oldId ? patch.id! : d)),
            },
      );
      onChange(updated);
      return;
    }
    onChange(next);
  }

  const wouldLoop = (index: number, depId: string) =>
    !!detectCycle(
      nodes.map((n, i) =>
        i === index ? { ...n, deps: [...n.deps, depId] } : n,
      ),
    );

  function toggleDep(index: number, depId: string) {
    const stage = nodes[index];
    if (depId === stage.id) return;
    const has = stage.deps.includes(depId);
    if (!has && wouldLoop(index, depId)) return;
    updateStage(index, {
      deps: has
        ? stage.deps.filter((d) => d !== depId)
        : [...stage.deps, depId],
    });
  }

  return (
    <div className="dag-editor" data-testid="dag-editor" ref={root}>
      <div className="dag-head">
        <div>
          <strong>Workflow</strong>
          <small>
            {nodes.length} {nodes.length === 1 ? "step" : "steps"}
          </small>
        </div>
        <button type="button" onClick={addStage} data-testid="dag-add-stage">
          <Plus /> Add step
        </button>
      </div>

      {!nodes.length && (
        <p>
          A workflow is a list of steps. Each step gives one agent one job, and
          can wait for earlier steps.
        </p>
      )}

      {nodes.length > 0 && (
        <LineMapView
          label="Workflow map, in run order"
          onPick={(i) => setFocus(`[data-card="${i}"]`)}
          steps={nodes.map((node, i) => ({
            id: node.id,
            deps: node.deps,
            name: node.id || `Step ${i + 1}`,
            detail:
              agents.find((a) => a.id === node.agent)?.name ??
              (node.agent || "No agent"),
            testId: `dag-station-${i}`,
            marks: [
              ...(node.mode === "workspace-write" ? (["edit"] as const) : []),
              ...(node.require_approval ? (["ok"] as const) : []),
              ...(stepProblems(nodes, i).length ? (["problem"] as const) : []),
            ],
          }))}
        />
      )}

      {warnings.length > 0 && (
        <div className="dag-warnings" role="alert" data-testid="dag-warnings">
          {warnings.map((w, i) => (
            <div key={i}>
              <AlertTriangle aria-hidden="true" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {hasWrite && (
        <label className="dag-consent" data-testid="dag-write-consent">
          <input
            type="checkbox"
            checked={allowWrite}
            onChange={(e) => onAllowWriteChange(e.target.checked)}
          />
          <ShieldAlert aria-hidden="true" />
          <span>
            Allow steps to edit files. Each one works in a private copy of your
            repository, not in your own folder.
          </span>
        </label>
      )}

      <ol className="dag-steps">
        {nodes.map((stage, index) => {
          const otherStages = nodes.filter((_, i) => i !== index && _.id);
          const problems = stepProblems(nodes, index);
          const n = index + 1;
          const errorId = `dag-step-${index}-errors`;
          return (
            <li key={index} className="dag-step">
              <span className="dag-number" aria-hidden="true">
                {n}
              </span>
              <fieldset
                className={problems.length ? "dag-card invalid" : "dag-card"}
                data-testid={`dag-stage-${index}`}
                data-card={index}
                tabIndex={-1}
                aria-describedby={problems.length ? errorId : undefined}
              >
                <legend className="sr-only">
                  Step {n}: {stage.id || "(unnamed)"}
                </legend>
                <div className="dag-card-head">
                  <div>
                    <strong>{stage.id || "(unnamed)"}</strong>
                    <small>
                      {stage.deps.length
                        ? "Waits for " + stage.deps.join(", ")
                        : "Starts right away"}
                      {stage.require_approval ? " · Needs your OK first" : ""}
                    </small>
                  </div>
                  <button
                    type="button"
                    aria-label={`Remove step ${stage.id || n}`}
                    onClick={() => removeStage(index)}
                  >
                    <Trash2 /> Remove
                  </button>
                </div>
                {problems.length > 0 && (
                  <ul className="dag-problems" id={errorId}>
                    {problems.map((p) => (
                      <li key={p}>{p}</li>
                    ))}
                  </ul>
                )}
                <div className="dag-grid">
                  <label>
                    Step name
                    <input
                      value={stage.id}
                      placeholder="plan"
                      data-step-name={index}
                      aria-label={`Step ${n} name`}
                      aria-invalid={problems.some((p) => p.includes("name"))}
                      onChange={(e) =>
                        updateStage(index, { id: e.target.value.trim() })
                      }
                    />
                  </label>
                  <label>
                    Agent
                    <select
                      value={stage.agent}
                      aria-label={`Step ${n} agent`}
                      aria-invalid={!stage.agent}
                      onChange={(e) =>
                        updateStage(index, { agent: e.target.value })
                      }
                    >
                      <option value="">Choose an agent…</option>
                      {enabledAgents.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    File access
                    <select
                      value={stage.mode}
                      aria-label={`Step ${n} file access`}
                      onChange={(e) =>
                        updateStage(index, {
                          mode:
                            e.target.value === "workspace-write"
                              ? "workspace-write"
                              : "read-only",
                        })
                      }
                    >
                      <option value="read-only">Read only</option>
                      <option value="workspace-write">Can edit files</option>
                    </select>
                  </label>
                </div>
                <label>
                  What should this step do?
                  <textarea
                    rows={2}
                    value={stage.duty}
                    placeholder="For example: add a test for the bug"
                    onChange={(e) =>
                      updateStage(index, { duty: e.target.value })
                    }
                  />
                </label>
                {otherStages.length > 0 && (
                  <div
                    className="dag-deps"
                    role="group"
                    aria-label={`Step ${n} runs after`}
                  >
                    <span>Runs after</span>
                    {otherStages.map((other) => {
                      const checked = stage.deps.includes(other.id);
                      const loop = !checked && wouldLoop(index, other.id);
                      return (
                        <label
                          key={other.id}
                          title={
                            loop
                              ? "Not possible: that step already waits for this one"
                              : undefined
                          }
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={loop}
                            onChange={() => toggleDep(index, other.id)}
                          />
                          <span>{other.id}</span>
                        </label>
                      );
                    })}
                  </div>
                )}
                {stage.mode === "workspace-write" && (
                  <div className="dag-grid">
                    <ListTextarea
                      label="Only edit these folders or files (optional)"
                      placeholder={"src/\ntests/"}
                      value={stage.allowed_paths}
                      format={formatPaths}
                      parse={parsePaths}
                      onChange={(allowed_paths) =>
                        updateStage(index, { allowed_paths })
                      }
                    />
                    <ListTextarea
                      label="Checks to run after (one command per line)"
                      placeholder={"pytest -q\nnpm run typecheck"}
                      value={stage.verify_commands}
                      format={formatCommands}
                      parse={parseCommands}
                      onChange={(verify_commands) =>
                        updateStage(index, { verify_commands })
                      }
                    />
                  </div>
                )}
                <label className="dag-check">
                  <input
                    type="checkbox"
                    checked={stage.require_approval}
                    onChange={(e) =>
                      updateStage(index, {
                        require_approval: e.target.checked,
                      })
                    }
                  />
                  <span>Ask for my OK before this step starts</span>
                </label>
                <details open={!!stage.fallback_model || undefined}>
                  <summary>Backup model</summary>
                  <label>
                    Use if the agent's own model fails
                    <select
                      value={stage.fallback_model}
                      aria-label={`Step ${n} backup model`}
                      onChange={(e) =>
                        updateStage(index, { fallback_model: e.target.value })
                      }
                    >
                      <option value="">No backup</option>
                      {availableModels.map((m) => (
                        <option key={m.id} value={String(m.model || m.id)}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </details>
              </fieldset>
            </li>
          );
        })}
      </ol>
      {nodes.length > 1 && (
        <button type="button" className="dag-add-more" onClick={addStage}>
          <Plus /> Add another step
        </button>
      )}
    </div>
  );
}
