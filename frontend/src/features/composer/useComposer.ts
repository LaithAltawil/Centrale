import { useMemo, useRef, useState } from "react";
import type { AppState, DagNode, Entry, Preview } from "../../api/types";
import { validateDagNodes } from "../dag/DagEditor";

/** The draft lives above the page so it survives navigation. */
export function useComposer(state: AppState | undefined) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const revision = useRef(0);
  function invalidatePreview() {
    revision.current += 1;
    setPreview(null);
  }
  const [objective, write] = useState("");
  const [workspace, path] = useState("");
  const [context, attach] = useState<{ skills: string[]; knowledge: string[] }>(
    {
      skills: [],
      knowledge: [],
    },
  );
  const [target, assign] = useState("");
  const [project, setProject] = useState("");
  const [mode, setMode] = useState<"simple" | "dag">("simple");
  const [dagNodes, setDagNodes] = useState<DagNode[]>([]);
  const [allowWrite, setAllowWrite] = useState(false);

  const currentProject = state?.projects.find((x) => x.id === project);
  function agentAllowed(agentId: string) {
    const agent = state?.agents.find((a) => a.id === agentId);
    if (!agent?.enabled) return false;
    if (!currentProject) return true;
    const ids = currentProject.agents as string[],
      roles = currentProject.roles as string[];
    return (
      (!ids.length || ids.includes(agentId)) &&
      (!roles.length || roles.includes(String(agent.role)))
    );
  }
  function allowed(item: Entry) {
    if (!item.enabled) return false;
    if (!Array.isArray(item.members)) return agentAllowed(item.id);
    return (
      item.members.every(agentAllowed) &&
      (!item.reviewer || agentAllowed(String(item.reviewer)))
    );
  }

  const dagWarnings = useMemo(
    () => (mode === "dag" ? validateDagNodes(dagNodes, workspace) : []),
    [mode, dagNodes, workspace],
  );
  const dagHasWrite =
    mode === "dag" && dagNodes.some((n) => n.mode === "workspace-write");
  const canPreview =
    !!objective.trim() &&
    (mode === "dag"
      ? dagWarnings.length === 0 && (!dagHasWrite || allowWrite)
      : !!target);

  function buildRunPayload() {
    const base: Record<string, unknown> = {
      objective: objective.trim(),
      workspace: workspace.trim(),
      project,
      target: mode === "dag" ? target || "custom-dag" : target,
      skills: context.skills,
      knowledge: context.knowledge,
      allow_write: mode === "dag" ? allowWrite : false,
    };
    if (mode === "dag") {
      base.dag = dagNodes;
    }
    return base;
  }

  /** Clears what a launched run consumed. */
  function reset() {
    write("");
    attach({ skills: [], knowledge: [] });
    setDagNodes([]);
    setAllowWrite(false);
  }

  function openProject(key: string, selected?: Entry) {
    invalidatePreview();
    reset();
    setProject(key);
    path(String(selected?.workspace ?? ""));
    assign("");
    write(String(selected?.objective ?? ""));
  }

  return {
    preview,
    setPreview,
    revision,
    invalidatePreview,
    objective,
    write,
    workspace,
    path,
    context,
    attach,
    target,
    assign,
    project,
    mode,
    setMode,
    dagNodes,
    setDagNodes,
    allowWrite,
    setAllowWrite,
    currentProject,
    agentAllowed,
    allowed,
    canPreview,
    buildRunPayload,
    reset,
    openProject,
  };
}

export type Composer = ReturnType<typeof useComposer>;
