import { GitFork } from "lucide-react";
import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";
import { providerName } from "../providers/names";
import { modelName, whyPicked } from "../strengths/resolve";
import type { Composer as Draft, Size } from "./useComposer";

const SIZES: [Size, string, string][] = [
  [
    "quick",
    "Quick",
    "One agent does the work, then your checks. Fewest tokens.",
  ],
  [
    "standard",
    "Standard",
    "Adds a reviewer agent and up to 1 fix round. More tokens.",
  ],
  ["full", "Full", "A whole team of agents. The most tokens."],
];

export function SizePicker({ draft }: { draft: Draft }) {
  const { mode, size, chooseSize, chooseWorkflow } = draft;
  return (
    <>
      <div className="sizes" role="group" aria-label="Run size">
        {SIZES.map(([key, name, what]) => {
          const on = mode === "simple" && size === key;
          return (
            <button
              type="button"
              key={key}
              className={on ? "size selected" : "size"}
              aria-pressed={on}
              data-testid={"size-" + key}
              onClick={() => chooseSize(key)}
            >
              <b>{name}</b>
              <small>{what}</small>
            </button>
          );
        })}
      </div>
      <div className="mode-toggle">
        <small>More agents use more tokens.</small>
        <button
          type="button"
          className={mode === "dag" ? "ml-auto selected" : "ml-auto"}
          aria-pressed={mode === "dag"}
          data-testid="mode-dag-btn"
          onClick={chooseWorkflow}
        >
          <GitFork /> Build a workflow
        </button>
      </div>
    </>
  );
}

/** Agent choice, edit consent and checks for Quick and Standard. */
export function SmallRun({
  state,
  draft,
  navigate,
}: {
  state: AppState;
  draft: Draft;
  navigate: (page: Page) => void;
}) {
  const {
    size,
    writer,
    reviewer,
    pickWriter,
    pickReviewer,
    providerOf,
    agentAllowed,
    invalidatePreview,
    autoPick,
    allowWrite,
    workspace,
  } = draft;
  const agents = state.agents.filter((a) => agentAllowed(a.id));
  const connected = (id: string) =>
    state.providers.some((p) => p.id === providerOf(id) && p.available);
  const provider = writer && providerOf(writer);
  const autoLine = (label: string, id: string, write: boolean) => {
    const picked = autoPick(id, write);
    if (!picked) return null;
    return (
      <small className="auto-pick">
        {label}:{" "}
        {picked.model
          ? `${modelName(state, picked.model.id)}, ${whyPicked(picked, picked.starting)}.`
          : "no connected model can do this."}
      </small>
    );
  };

  const choose = (
    label: string,
    value: string,
    set: (id: string) => void,
    except: string,
  ) => (
    <label>
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => {
          invalidatePreview();
          set(e.target.value);
        }}
      >
        <option value="">Choose an agent</option>
        {agents
          .filter((a) => a.id !== except)
          .map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
              {providerOf(a.id) && ` · ${providerName(providerOf(a.id))}`}
              {!connected(a.id) && " · not connected"}
            </option>
          ))}
      </select>
    </label>
  );

  return (
    <div className="small-run">
      <div className="agent-picks">
        {choose("Agent", writer, pickWriter, "")}
        {size === "standard" &&
          choose("Reviewer", reviewer, pickReviewer, writer)}
      </div>
      {autoLine("Agent uses", writer, allowWrite && !!workspace.trim())}
      {size === "standard" && autoLine("Reviewer uses", reviewer, false)}
      {(!writer || (size === "standard" && !reviewer)) && (
        <p>
          <small>
            {!writer
              ? "No agent uses a connected coding tool. "
              : "Standard needs a second agent. "}
          </small>
          <button type="button" onClick={() => navigate("agents")}>
            Open agents
          </button>
        </p>
      )}
      {size === "standard" &&
        provider &&
        reviewer &&
        providerOf(reviewer) === provider && (
          <small>
            Both use {providerName(provider)}. A reviewer on another tool gives
            a second opinion.
          </small>
        )}
      <Consent draft={draft} navigate={navigate} />
    </div>
  );
}

/** Edit consent and the checks that would test the changes. */
export function Consent({
  draft,
  navigate,
}: {
  draft: Draft;
  navigate: (page: Page) => void;
}) {
  const {
    invalidatePreview,
    allowWrite,
    setAllowWrite,
    workspace,
    currentProject,
  } = draft;
  const checks = (currentProject?.checks ?? []) as unknown as string[][];
  return (
    <>
      <label className="consent">
        <input
          type="checkbox"
          checked={allowWrite && !!workspace.trim()}
          disabled={!workspace.trim()}
          onChange={(e) => {
            invalidatePreview();
            setAllowWrite(e.target.checked);
          }}
        />
        <span>
          Allow editing files. Changes are made in a separate copy for you to
          review.
        </span>
      </label>
      <small>
        {!workspace.trim()
          ? "Set a repository folder to allow editing."
          : !allowWrite
            ? "Without this the agent only reads and reports. No checks or fix rounds run."
            : ""}
      </small>
      {checks.length ? (
        <small>
          Checks after editing:{" "}
          {checks.map((argv) => argv.join(" ")).join("; ")}
        </small>
      ) : (
        <div className="no-checks">
          <span>
            {currentProject
              ? "This project has no checks, so nothing will test the change."
              : "No project selected, so no checks will test the change."}
          </span>
          <button type="button" onClick={() => navigate("projects")}>
            {currentProject ? "Add checks in Projects" : "Open Projects"}
          </button>
        </div>
      )}
    </>
  );
}
