import { lazy, Suspense } from "react";
import { ArrowUpRight, Folder, FolderOpen } from "lucide-react";
import { isTauri, pickFolder } from "../../api/desktop";
import type { AppState } from "../../api/types";
import DagEditor from "../dag/DagEditor";
import RunPreview from "./RunPreview";
import { Consent, SizePicker, SmallRun } from "./SizePicker";
import BestOfEach from "./BestOfEach";
import "./composer.css";
import type { Page } from "../../app/pages";
import type { Composer as Draft } from "./useComposer";

const TeamAdvisor = lazy(() => import("../advisor/TeamAdvisor"));

export default function Composer({
  state,
  draft,
  busy,
  reload,
  onPreview,
  onLaunch,
  navigate,
}: {
  state: AppState;
  draft: Draft;
  busy: boolean;
  reload: () => void;
  onPreview: () => void;
  onLaunch: () => void;
  navigate: (page: Page) => void;
}) {
  const {
    preview,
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
    size,
    dagNodes,
    setDagNodes,
    allowWrite,
    setAllowWrite,
    currentProject,
    agentAllowed,
    allowed,
    canPreview,
  } = draft;

  async function browseWorkspace() {
    const chosen = await pickFolder("Select Git repository root");
    if (chosen) {
      invalidatePreview();
      path(chosen);
    }
  }

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!canPreview || preview) return;
        onPreview();
      }}
    >
      <textarea
        aria-label="Objective"
        required
        placeholder="Describe the result you want…"
        value={objective}
        onChange={(e) => {
          invalidatePreview();
          write(e.target.value);
        }}
      />

      <SizePicker draft={draft} />

      {mode === "simple" && size !== "full" && (
        <SmallRun state={state} draft={draft} navigate={navigate} />
      )}

      {mode === "simple" && size === "full" && (
        <Suspense fallback={null}>
          <TeamAdvisor
            state={state}
            key={project}
            objective={objective}
            project={project}
            accept={(key) => {
              invalidatePreview();
              reload();
              assign(key);
            }}
          />
        </Suspense>
      )}

      {mode === "simple" && size === "full" && !target && draft.lineup && (
        <div className="small-run">
          <BestOfEach state={state} draft={draft} />
          <Consent draft={draft} navigate={navigate} />
        </div>
      )}

      {mode === "dag" && (
        <DagEditor
          nodes={dagNodes}
          onChange={(next) => {
            invalidatePreview();
            setDagNodes(next);
          }}
          agents={state.agents.filter((a) => agentAllowed(a.id))}
          models={state.models}
          workspace={workspace}
          allowWrite={allowWrite}
          onAllowWriteChange={(next) => {
            invalidatePreview();
            setAllowWrite(next);
          }}
        />
      )}

      <details>
        <summary>
          Attach skills and knowledge (
          {context.skills.length + context.knowledge.length})
        </summary>
        {(["skills", "knowledge"] as const).map((k) => (
          <fieldset key={k} className="py-2">
            <legend className="capitalize">{k}</legend>
            <div className="flex flex-wrap gap-2">
              {state[k].map((item) => (
                <button
                  type="button"
                  key={item.id}
                  className={context[k].includes(item.id) ? "selected" : ""}
                  aria-pressed={context[k].includes(item.id)}
                  onClick={() => {
                    invalidatePreview();
                    attach({
                      ...context,
                      [k]: context[k].includes(item.id)
                        ? context[k].filter((x) => x !== item.id)
                        : [...context[k], item.id],
                    });
                  }}
                >
                  {item.name}
                </button>
              ))}
              {!state[k].length && <small>No entries</small>}
            </div>
          </fieldset>
        ))}
      </details>
      <div className="toolbar">
        <Folder />
        <input
          aria-label="Workspace"
          readOnly={!!currentProject?.workspace}
          className="flex-1"
          placeholder="Git repository folder (optional)"
          value={workspace}
          onChange={(e) => {
            invalidatePreview();
            path(e.target.value);
          }}
        />
        {isTauri() && !currentProject?.workspace && (
          <button
            type="button"
            data-testid="browse-workspace-btn"
            onClick={() => void browseWorkspace()}
          >
            <FolderOpen /> Browse
          </button>
        )}
      </div>
      <div className="toolbar">
        {mode === "simple" && size === "full" && (
          <select
            aria-label="Target"
            required={!draft.lineup}
            value={target}
            onChange={(e) => {
              invalidatePreview();
              assign(e.target.value);
            }}
          >
            <option value="">
              {draft.lineup ? "Best of each" : "Choose a team or agent"}
            </option>
            {(["teams", "agents"] as const).map((k) => (
              <optgroup key={k} label={k === "teams" ? "Teams" : "Agents"}>
                {state[k].filter(allowed).map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        )}
        {!preview && (
          <button
            className="primary ml-auto"
            disabled={busy || !canPreview}
            data-testid="preview-run-btn"
          >
            Review plan
            <ArrowUpRight />
          </button>
        )}
      </div>
      <small>
        Only use repositories you trust. Coding tools may read files outside
        this folder.
      </small>
      {preview && (
        <RunPreview
          preview={preview}
          state={state}
          size={
            mode === "dag"
              ? "workflow"
              : size === "full" && !target
                ? "best"
                : size
          }
          fixRounds={Number(draft.buildRunPayload().fix_rounds ?? 0)}
          busy={busy}
          onDismiss={invalidatePreview}
          onLaunch={onLaunch}
        />
      )}
    </form>
  );
}
