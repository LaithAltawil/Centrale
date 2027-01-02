import { useMemo, useRef, useState } from "react";
import type { AppState, DagNode, Entry, Preview } from "../../api/types";
import { validateDagNodes } from "../dag/DagEditor";
import { jobOf, resolveAuto, type Resolved } from "../strengths/resolve";
import type { LinkedIssue } from "./issue";

export type Size = "quick" | "standard" | "full";

const STEPS = [
  [
    "research",
    "research",
    "agent-researcher",
    "Find what the objective needs.",
  ],
  ["code", "code", "agent-developer", "Do the work using the research."],
  ["review", "review", "agent-code-reviewer", "Check the work."],
] as const;

/** Research, then code, then review, each by an agent set to "auto". */
function bestOfEach(
  state: AppState,
  allowed: (id: string) => boolean,
  write: boolean,
) {
  const auto = state.agents.filter((a) => a.model === "auto" && allowed(a.id));
  const steps: { node: DagNode; picked: Resolved }[] = [];
  for (const [id, job, preferred, duty] of STEPS) {
    const agent =
      auto.find((a) => a.id === preferred) ??
      auto.find((a) => jobOf(state, a) === job);
    if (!agent) return undefined;
    const writes = write && id === "code";
    steps.push({
      picked: resolveAuto(state, jobOf(state, agent), writes),
      node: {
        id,
        agent: agent.id,
        deps: steps.length ? [steps[steps.length - 1].node.id] : [],
        duty,
        mode: writes ? "workspace-write" : "read-only",
        allowed_paths: [],
        verify_commands: [],
        require_approval: false,
        fallback_model: "",
      },
    });
  }
  return steps;
}

/** Enabled, and inside the project's agent and role lists. */
export function agentAllowedIn(
  state: AppState | undefined,
  project: Entry | undefined,
  agentId: string,
) {
  const agent = state?.agents.find((a) => a.id === agentId);
  if (!agent?.enabled) return false;
  if (!project) return true;
  const ids = project.agents as string[],
    roles = project.roles as string[];
  return (
    (!ids.length || ids.includes(agentId)) &&
    (!roles.length || roles.includes(String(agent.role)))
  );
}

/** The coding tool an agent runs on, including the one "auto" would pick. */
export function providerOfAgent(
  state: AppState | undefined,
  agentId: string,
  write = false,
) {
  const agent = state?.agents.find((a) => a.id === agentId);
  const model =
    state && agent?.model === "auto"
      ? resolveAuto(state, jobOf(state, agent), write).model
      : state?.models.find((m) => m.id === agent?.model);
  return String(model?.provider ?? "");
}

/** Ranks agents for the default choice of who does the work. */
export const writerScore = (a: Entry) =>
  a.id === "agent-developer" || a.role === "developer"
    ? 2
    : /review|orchestrat|manager/.test(`${a.id} ${String(a.role)}`)
      ? 0
      : 1;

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
  const [size, setSize] = useState<Size>("quick");
  const [writerChoice, pickWriter] = useState("");
  const [reviewerChoice, pickReviewer] = useState("");
  const [issue, setIssue] = useState<LinkedIssue | null>(null);

  const currentProject = state?.projects.find((x) => x.id === project);
  const agentAllowed = (agentId: string) =>
    agentAllowedIn(state, currentProject, agentId);
  function allowed(item: Entry) {
    if (!item.enabled) return false;
    if (!Array.isArray(item.members)) return agentAllowed(item.id);
    return (
      item.members.every(agentAllowed) &&
      (!item.reviewer || agentAllowed(String(item.reviewer)))
    );
  }

  const agentOf = (id: string) => state?.agents.find((a) => a.id === id);
  const editing = allowWrite && !!workspace.trim();
  /** For an agent set to "auto", the model it is expected to use. */
  const autoPick = (id: string, write = false) => {
    const agent = agentOf(id);
    return state && agent?.model === "auto"
      ? resolveAuto(state, jobOf(state, agent), write)
      : undefined;
  };
  const providerOf = (id: string) => providerOfAgent(state, id);
  /** Agents the project allows whose coding tool is connected. */
  const usable = (state?.agents ?? []).filter(
    (a) =>
      agentAllowed(a.id) &&
      state?.providers.some((p) => p.id === providerOf(a.id) && p.available),
  );
  const kind = (a: Entry) => `${a.id} ${String(a.role)}`;
  const best = (list: Entry[], score: (a: Entry) => number) =>
    [...list].sort((a, b) => score(b) - score(a))[0]?.id ?? "";
  const writer = agentAllowed(writerChoice)
    ? writerChoice
    : best(
        usable.filter(
          (a) =>
            state?.providers.find((p) => p.id === providerOf(a.id))
              ?.capabilities?.workspace_write !== false,
        ),
        writerScore,
      );
  const reviewer =
    reviewerChoice !== writer && agentAllowed(reviewerChoice)
      ? reviewerChoice
      : best(
          usable.filter((a) => a.id !== writer),
          (a) =>
            (providerOf(a.id) !== providerOf(writer) ? 4 : 0) +
            (/code-review/.test(kind(a)) ? 2 : /review/.test(kind(a)) ? 1 : 0),
        );

  const lineup = state && bestOfEach(state, agentAllowed, editing);

  function chooseSize(next: Size) {
    invalidatePreview();
    setMode("simple");
    setSize(next);
  }
  function chooseWorkflow() {
    invalidatePreview();
    // Edit consent given elsewhere does not carry into a workflow.
    if (mode !== "dag") setAllowWrite(false);
    setMode("dag");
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
      : size === "full"
        ? !!target || !!lineup?.every((step) => step.picked.model)
        : !!writer && (size === "quick" || !!reviewer));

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
    } else if (size !== "full") {
      base.target = writer;
      base.allow_write = editing;
      base.reviewer = size === "standard" ? reviewer : "";
      base.fix_rounds = size === "standard" && editing ? 1 : 0;
    } else if (!target && lineup) {
      base.target = "custom-dag";
      base.allow_write = editing;
      base.dag = lineup.map((step) => step.node);
      base.fix_rounds = editing ? 1 : 0;
    }
    return base;
  }

  /** Clears what a launched run consumed. */
  function reset() {
    write("");
    attach({ skills: [], knowledge: [] });
    setDagNodes([]);
    setAllowWrite(false);
    setIssue(null);
  }

  function openProject(key: string, selected?: Entry) {
    invalidatePreview();
    reset();
    setProject(key);
    path(String(selected?.workspace ?? ""));
    assign("");
    pickWriter("");
    pickReviewer("");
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
    dagNodes,
    setDagNodes,
    allowWrite,
    setAllowWrite,
    size,
    chooseSize,
    chooseWorkflow,
    writer,
    reviewer,
    pickWriter,
    pickReviewer,
    providerOf,
    autoPick,
    lineup,
    issue,
    setIssue,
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
