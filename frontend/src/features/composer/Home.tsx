import { Folder } from "lucide-react";
import { confirmDialog } from "../../api/desktop";
import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";
import { providerName } from "../providers/names";
import Composer from "./Composer";
import type { Composer as Draft } from "./useComposer";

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
  loadProject: (key: string) => Promise<void>;
  onPreview: () => void;
  onLaunch: () => void;
}) {
  const {
    project,
    objective,
    write,
    target,
    assign,
    setMode,
    invalidatePreview,
    allowed,
  } = draft;
  return (
    <>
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
          <option value="">Quick session</option>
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
      <div className="hero">
        <img src="/centrale.png" alt="" width="36" height="36" />
        <h1>What should we work on?</h1>
        <p>Choose a specialist or bring a team together.</p>
      </div>
      <div className="starters">
        {[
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
        ]
          .filter(([key]) =>
            state.teams.some((t) => t.id === key && allowed(t)),
          )
          .map(([key, label, prompt]) => (
            <button
              key={key}
              className={target === key ? "selected" : ""}
              onClick={() => {
                invalidatePreview();
                setMode("simple");
                assign(key);
                if (!objective.trim()) write(prompt);
                document.querySelector("textarea")?.focus();
              }}
            >
              {label}
            </button>
          ))}
      </div>
      <Composer
        state={state}
        draft={draft}
        busy={busy}
        reload={reload}
        onPreview={onPreview}
        onLaunch={onLaunch}
      />
      <div className="flex justify-center flex-wrap gap-2">
        {state.providers.map((p) => (
          <button key={p.id} onClick={() => navigate("providers")}>
            <i className={p.available ? "ready" : ""} />
            {providerName(p.id)}
          </button>
        ))}
      </div>
    </>
  );
}
