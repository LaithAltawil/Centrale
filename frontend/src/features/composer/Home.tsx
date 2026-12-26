import { useState } from "react";
import { CircleDot, Folder } from "lucide-react";
import { confirmDialog } from "../../api/desktop";
import type { AppState, Issue } from "../../api/types";
import type { Page } from "../../app/pages";
import { providerName } from "../providers/names";
import Composer from "./Composer";
import FirstRun from "./FirstRun";
import IssuePicker from "./IssuePicker";
import { issueObjective } from "./issue";
import type { Composer as Draft } from "./useComposer";

const STARTERS = [
  [
    "architecture",
    "Review architecture",
    "Trace the main execution path. Identify the most consequential design tradeoff and recommend one improvement.",
  ],
  [
    "quality",
    "Find test gaps",
    "Identify the most important missing test. Include the scenario, expected behavior and verification steps.",
  ],
  [
    "product",
    "Explore a feature",
    "Turn this idea into a short feature brief with acceptance criteria and unresolved questions. ",
  ],
] as const;

export default function Home({
  state,
  draft,
  busy,
  reload,
  navigate,
  loadProject,
  onPreview,
  onLaunch,
}: {
  state: AppState;
  draft: Draft;
  busy: boolean;
  reload: () => void;
  navigate: (page: Page) => void;
  loadProject: (key: string) => Promise<unknown>;
  onPreview: () => void;
  onLaunch: () => void;
}) {
  const {
    project,
    objective,
    write,
    target,
    assign,
    chooseSize,
    invalidatePreview,
    allowed,
  } = draft;
  const starters = STARTERS.filter(([key]) =>
    state.teams.some((t) => t.id === key && allowed(t)),
  );
  const [picking, setPicking] = useState(false);
  async function pickIssue(issue: Issue) {
    if (
      objective.trim() &&
      !(await confirmDialog(
        "Replace your objective with this issue?",
        "Use issue",
      ))
    )
      return;
    invalidatePreview();
    // 12000 is the longest objective the server takes; keep the link whole.
    write(issueObjective(issue));
    draft.setIssue({ number: issue.number, url: issue.url });
    setPicking(false);
  }
  function applyStarter(key: string, prompt: string) {
    chooseSize("full");
    assign(key);
    if (!objective.trim()) write(prompt);
    document.querySelector("textarea")?.focus();
  }
  const ready = state.providers.filter((p) => p.available);

  return (
    <>
      <h1>What should we work on?</h1>
      {!state.runs.length && (
        <FirstRun
          state={state}
          navigate={navigate}
          startSample={
            starters.length
              ? () => applyStarter(starters[0][0], starters[0][2])
              : undefined
          }
        />
      )}
      <div className="project-bar">
        <Folder />
        <select
          aria-label="Active project"
          value={project}
          onChange={(e) => {
            const nextProject = e.target.value;
            void (async () => {
              if (
                !objective ||
                (await confirmDialog(
                  "Switch projects and replace this draft?",
                  "Switch project",
                ))
              ) {
                await loadProject(nextProject);
              }
            })();
          }}
        >
          <option value="">No project</option>
          {state.projects.map((p) => (
            <option value={p.id} key={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button onClick={() => navigate("projects")}>
          {project ? "Manage projects" : "Set up a project"}
        </button>
      </div>
      <div className="starters">
        {starters.map(([key, label, prompt]) => (
          <button
            key={key}
            className={
              draft.size === "full" && target === key ? "selected" : ""
            }
            onClick={() => applyStarter(key, prompt)}
          >
            {label}
          </button>
        ))}
        <button type="button" onClick={() => setPicking(true)}>
          <CircleDot /> Start from a GitHub issue
        </button>
      </div>
      {picking && (
        <IssuePicker
          project={project}
          onPick={(issue) => void pickIssue(issue)}
          onClose={() => setPicking(false)}
        />
      )}
      <Composer
        state={state}
        draft={draft}
        busy={busy}
        reload={reload}
        onPreview={onPreview}
        onLaunch={onLaunch}
        navigate={navigate}
      />
      <div className="provider-line">
        <span>
          {ready.length
            ? "Ready to use: " + ready.map((p) => providerName(p.id)).join(", ")
            : state.providers.length
              ? "No coding tool is connected yet."
              : "Checking your coding tools…"}
        </span>
        <button type="button" onClick={() => navigate("providers")}>
          Manage providers
        </button>
      </div>
    </>
  );
}
