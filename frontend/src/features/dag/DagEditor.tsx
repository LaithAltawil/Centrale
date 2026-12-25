import { useMemo } from "react";
import { ReactFlow, Background, Controls, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Plus, Trash2, AlertTriangle, ShieldAlert } from "lucide-react";
import type { DagNode, Entry } from "../../api/types";
import { useRawText } from "../../ui/useRawText";

const SLUG_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

export function splitCommandLine(line: string): string[] {
  const args: string[] = [];
  let current = "";
  let quote: "'" | '"' | null = null;
  let escaping = false;

  for (const ch of line) {
    if (escaping) {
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

export function formatCommands(cmds: string[][]): string {
  return cmds
    .map((argv) =>
      argv
        .map((arg) =>
          /[\s'"]/.test(arg)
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
        rows={2}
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
      if (dep === id) return `Self-dependency on stage "${id}".`;
      if (!byId.has(dep)) continue;
      const st = state.get(dep);
      if (st === 1) {
        return `Dependency cycle detected: ${[...trail, id, dep].join(" -> ")}.`;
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

export function validateDagNodes(
  nodes: DagNode[],
  workspace: string,
): string[] {
  const warnings: string[] = [];
  if (!nodes.length) {
    warnings.push("Add at least one stage to run a multi-stage DAG.");
    return warnings;
  }
  const seen = new Set<string>();
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i];
    if (!node.id.trim()) {
      warnings.push(`Stage #${i + 1} has an empty ID.`);
    } else if (!SLUG_RE.test(node.id.trim())) {
      warnings.push(
        `Stage "${node.id}" ID must start with a letter/number and contain only letters, digits, ".", "_", or "-".`,
      );
    } else if (seen.has(node.id.trim())) {
      warnings.push(`Duplicate stage ID "${node.id}".`);
    } else {
      seen.add(node.id.trim());
    }
    if (!node.agent) {
      warnings.push(
        `Stage "${node.id || `#${i + 1}`}" needs an assigned agent.`,
      );
    }
    if (node.deps.includes(node.id)) {
      warnings.push(`Stage "${node.id}" cannot depend on itself.`);
    }
  }
  const cycle = detectCycle(nodes);
  if (cycle) warnings.push(cycle);
  const hasWrite = nodes.some((n) => n.mode === "workspace-write");
  if (hasWrite && !workspace.trim()) {
    warnings.push(
      "Workspace-write stages require an absolute Git repository path.",
    );
  }
  return warnings;
}

function makeStageId(nodes: DagNode[]): string {
  const used = new Set(nodes.map((n) => n.id));
  for (let i = nodes.length + 1; i < 1000; i++) {
    const candidate = `stage-${i}`;
    if (!used.has(candidate)) return candidate;
  }
  return `stage-${Date.now()}`;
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
  }

  function removeStage(index: number) {
    const removed = nodes[index]?.id;
    const next = nodes
      .filter((_, i) => i !== index)
      .map((n) => ({ ...n, deps: n.deps.filter((d) => d !== removed) }));
    onChange(next);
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

  function toggleDep(index: number, depId: string) {
    const stage = nodes[index];
    if (depId === stage.id) return;
    const has = stage.deps.includes(depId);
    const nextDeps = has
      ? stage.deps.filter((d) => d !== depId)
      : [...stage.deps, depId];
    if (!has) {
      const trial = nodes.map((n, i) =>
        i === index ? { ...n, deps: nextDeps } : n,
      );
      if (detectCycle(trial)) return;
    }
    updateStage(index, { deps: nextDeps });
  }

  const flow = useMemo(() => {
    const validIds = new Set(nodes.map((n) => n.id));
    const depth = (node: DagNode, seen: string[] = []): number => {
      if (seen.includes(node.id)) return 0;
      const deps = node.deps.filter((d) => validIds.has(d) && d !== node.id);
      if (!deps.length) return 0;
      return Math.max(
        0,
        ...deps.map((d) => {
          const target = nodes.find((x) => x.id === d);
          return target ? 1 + depth(target, [...seen, node.id]) : 0;
        }),
      );
    };
    const counts: Record<number, number> = {};
    const rfNodes = nodes.map((n, idx) => {
      const col = depth(n);
      counts[col] = (counts[col] || 0) + 1;
      const agentName =
        agents.find((a) => a.id === n.agent)?.name ?? (n.agent || "unassigned");
      return {
        id: n.id || `stage-idx-${idx}`,
        position: { x: col * 230, y: (counts[col] - 1) * 105 },
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        data: {
          label: (
            <div className="dag-node-label">
              <strong>{n.id || "(unnamed)"}</strong>
              <div>{agentName}</div>
              <small>
                {n.mode}
                {n.require_approval ? " · HITL" : ""}
              </small>
            </div>
          ),
        },
      };
    });
    const rfEdges = nodes.flatMap((n) =>
      n.deps
        .filter((d) => validIds.has(d) && d !== n.id)
        .map((d) => ({
          id: `${d}->${n.id}`,
          source: d,
          target: n.id,
        })),
    );
    return { rfNodes, rfEdges };
  }, [nodes, agents]);

  return (
    <div className="dag-editor" data-testid="dag-editor">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <strong>Multi-stage DAG</strong>
          <small className="ml-2">
            {nodes.length} {nodes.length === 1 ? "stage" : "stages"}
          </small>
        </div>
        <button type="button" onClick={addStage} data-testid="dag-add-stage">
          <Plus /> Add stage
        </button>
      </div>

      {nodes.length > 0 && (
        <div className="dag-canvas">
          <ReactFlow
            fitView
            fitViewOptions={{ maxZoom: 1 }}
            nodes={flow.rfNodes}
            edges={flow.rfEdges}
            nodesDraggable={false}
            nodesConnectable={false}
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="dag-warnings" role="alert" data-testid="dag-warnings">
          {warnings.map((w, i) => (
            <div key={i} className="flex items-center gap-2">
              <AlertTriangle />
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
          <ShieldAlert />
          <span>
            Allow workspace writes in isolated Git worktrees for stages set to{" "}
            <code>workspace-write</code>
          </span>
        </label>
      )}

      <div className="dag-stage-list">
        {nodes.map((stage, index) => {
          const otherStages = nodes.filter((_, i) => i !== index && _.id);
          return (
            <fieldset
              className="dag-stage-card"
              key={index}
              data-testid={`dag-stage-${index}`}
            >
              <legend className="flex items-center justify-between w-full gap-2">
                <span>
                  Stage {index + 1}: {stage.id || "(unnamed)"}
                </span>
                <button
                  type="button"
                  aria-label={`Remove stage ${stage.id || index + 1}`}
                  onClick={() => removeStage(index)}
                >
                  <Trash2 /> Remove
                </button>
              </legend>
              <div className="dag-grid">
                <label>
                  Stage ID
                  <input
                    value={stage.id}
                    placeholder="plan"
                    aria-label={`Stage ${index + 1} ID`}
                    onChange={(e) =>
                      updateStage(index, { id: e.target.value.trim() })
                    }
                  />
                </label>
                <label>
                  Agent
                  <select
                    value={stage.agent}
                    aria-label={`Stage ${index + 1} agent`}
                    onChange={(e) =>
                      updateStage(index, { agent: e.target.value })
                    }
                  >
                    <option value="">Select agent…</option>
                    {enabledAgents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Mode
                  <select
                    value={stage.mode}
                    aria-label={`Stage ${index + 1} mode`}
                    onChange={(e) =>
                      updateStage(index, {
                        mode:
                          e.target.value === "workspace-write"
                            ? "workspace-write"
                            : "read-only",
                      })
                    }
                  >
                    <option value="read-only">read-only</option>
                    <option value="workspace-write">workspace-write</option>
                  </select>
                </label>
                <label>
                  Fallback model (optional)
                  <select
                    value={stage.fallback_model}
                    aria-label={`Stage ${index + 1} fallback model`}
                    onChange={(e) =>
                      updateStage(index, { fallback_model: e.target.value })
                    }
                  >
                    <option value="">None</option>
                    {availableModels.map((m) => (
                      <option key={m.id} value={String(m.model || m.id)}>
                        {m.name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Duty / stage instructions
                <textarea
                  rows={2}
                  value={stage.duty}
                  placeholder="Describe this stage's specific responsibility…"
                  onChange={(e) => updateStage(index, { duty: e.target.value })}
                />
              </label>
              {otherStages.length > 0 && (
                <div className="dag-deps">
                  <small>Depends on:</small>
                  <div className="flex flex-wrap gap-3">
                    {otherStages.map((other) => {
                      const checked = stage.deps.includes(other.id);
                      const wouldCycle =
                        !checked &&
                        !!detectCycle(
                          nodes.map((n, i) =>
                            i === index
                              ? { ...n, deps: [...n.deps, other.id] }
                              : n,
                          ),
                        );
                      return (
                        <label
                          key={other.id}
                          className="inline-flex items-center gap-1.5"
                          title={
                            wouldCycle ? "Would create a dependency cycle" : ""
                          }
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={wouldCycle}
                            onChange={() => toggleDep(index, other.id)}
                          />
                          <span>{other.id}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}
              {stage.mode === "workspace-write" && (
                <div className="dag-grid">
                  <ListTextarea
                    label="Allowed paths (comma or newline separated)"
                    placeholder={"src/\ntests/"}
                    value={stage.allowed_paths}
                    format={formatPaths}
                    parse={parsePaths}
                    onChange={(allowed_paths) =>
                      updateStage(index, { allowed_paths })
                    }
                  />
                  <ListTextarea
                    label="Verify commands (one per line)"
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
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={stage.require_approval}
                  onChange={(e) =>
                    updateStage(index, { require_approval: e.target.checked })
                  }
                />
                <span>
                  Require human approval before continuing (HITL gate)
                </span>
              </label>
            </fieldset>
          );
        })}
      </div>
    </div>
  );
}
