import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";

export type Goal = {
  id: string;
  title: string;
  why: string;
  action: string;
  page: Page;
  done: boolean;
};

/** What a new user still has to do, read from what is really there. */
export function goals(state: AppState): Goal[] {
  return [
    {
      id: "tool",
      title: "Connect an AI tool",
      why: "Centrale uses the coding tools on this computer. One is enough to start.",
      action: "Open providers",
      page: "providers",
      done: state.providers.some((p) => p.available && p.id !== "deepcode"),
    },
    {
      id: "project",
      title: "Add a project",
      why: "A project is a Git repository, with the rules and tests that go with it.",
      action: "Open projects",
      page: "projects",
      done: state.projects.length > 0,
    },
    {
      id: "checks",
      title: "Tell Centrale how to test it",
      why: "Your own tests decide whether a change works, not the AI’s word.",
      action: "Add checks",
      page: "projects",
      done: state.projects.some(
        (p) => Array.isArray(p.checks) && p.checks.length > 0,
      ),
    },
    {
      id: "run",
      title: "Finish your first run",
      why: "Ask a question or fix something small. You see the plan before it starts.",
      action: "Start a run",
      page: "command",
      done: state.runs.some((r) =>
        ["completed", "approved", "rejected"].includes(r.status),
      ),
    },
    {
      id: "strengths",
      title: "Choose who does what",
      why: "Put the models in your own order for research, code, review and more.",
      action: "Open strengths",
      page: "strengths",
      done: !!state.strengths?.some((s) => Number(s.version) > 1),
    },
  ];
}
