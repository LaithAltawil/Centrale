import { useState } from "react";
import { UsersRound, ArrowRight } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { AppState, TeamPick } from "../../api/types";
import { jobOf, modelName, resolveAuto } from "../strengths/resolve";
import { ErrorState } from "../../ui/States";
import { providerName } from "../providers/names";

export default function TeamAdvisor({
  state,
  project,
  objective,
  accept,
}: {
  state: AppState;
  project: string;
  objective: string;
  accept: (id: string) => void;
}) {
  const [advisor, setAdvisor] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [pick, setPick] = useState<TeamPick & { objective: string }>(),
    [assignments, setAssignments] = useState<Record<string, string>>({}),
    [name, setName] = useState("Suggested team");
  const providers = state.providers
    .filter((p) => p.available)
    .sort((a, b) => a.id.localeCompare(b.id));
  const models = state.models
    .filter((m) => m.enabled && providers.some((p) => p.id === m.provider))
    .sort((a, b) => a.name.localeCompare(b.name));
  const member = (id: string) => state.agents.find((a) => a.id === id);
  const auto = (id: string) => member(id)?.model === "auto";
  /** What an "auto" agent would use now, according to Strengths. */
  const autoLabel = (id: string) => {
    const { model } = resolveAuto(state, jobOf(state, member(id)), false);
    return model ? modelName(state, model.id) : "no connected model";
  };
  const stale = !!pick && pick.objective !== objective;
  async function suggest() {
    if (
      advisor &&
      !(await confirmDialog(
        "Send this objective, eligible role descriptions, project and app instructions, and applicable skills to the chosen advisor? This uses provider quota. No repository files are attached.",
        "Confirm advisor request",
      ))
    )
      return;
    setBusy(true);
    setError("");
    setPick(undefined);
    try {
      const result = await api<TeamPick>("suggest", "POST", {
        project,
        objective,
        advisor,
        approved: !!advisor,
      });
      const chosen: Record<string, string> = {};
      const pool = providers
        .map(
          (p) =>
            models.find((m) => m.provider === p.id && !m.model) ??
            models.find((m) => m.provider === p.id),
        )
        .filter((x) => !!x);
      [...result.members, result.reviewer]
        // Strengths decide for "auto" agents unless the user pins a model.
        .filter((id) => id && !auto(id))
        .forEach((id, index) => {
          const own = models.find((m) => m.id === member(id)?.model);
          const rotation = pool[index % pool.length];
          chosen[id] =
            (own && (!rotation || own.provider === rotation.provider)
              ? own.id
              : rotation?.id) ?? String(member(id)?.model ?? "");
        });
      setAssignments(chosen);
      setPick({ ...result, objective });
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    if (!pick) return;
    setBusy(true);
    setError("");
    try {
      const id = "team-" + crypto.randomUUID();
      await api("teams/" + id, "PUT", {
        id,
        name,
        members: pick.members,
        reviewer: pick.reviewer,
        duties: pick.reasons,
        assignments: Object.fromEntries(
          Object.entries(assignments).filter(([, model]) => model),
        ),
        budget: (pick.members.length + Number(!!pick.reviewer)) * 60000,
      });
      accept(id);
      setPick(undefined);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="advisor">
      <summary>
        <UsersRound />
        Suggest a team
      </summary>
      <div className="stack">
        <p>
          Match specialists to the objective. Local matching uses no tokens. An
          optional advisor can propose a different roster.
        </p>
        <div className="flex gap-3 flex-wrap">
          <select
            aria-label="Team advisor"
            className="flex-1"
            value={advisor}
            onChange={(e) => {
              setAdvisor(e.target.value);
              setPick(undefined);
            }}
            disabled={busy}
          >
            <option value="">Local matching · no provider</option>
            {providers.map((p) => (
              <optgroup label={providerName(p.id)} key={p.id}>
                {models
                  .filter((m) => m.provider === p.id)
                  .map((m) => (
                    <option value={m.id} key={m.id}>
                      {m.id === "agy" ? "Antigravity default" : m.name}
                    </option>
                  ))}
                {p.models
                  .filter(
                    (v) =>
                      !models.some((m) => m.provider === p.id && m.model === v),
                  )
                  .map((v) => (
                    <option key={v} value={"discovered:" + p.id + ":" + v}>
                      {v}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
          <button
            type="button"
            disabled={!objective.trim() || busy}
            onClick={suggest}
          >
            {busy ? "Working…" : "Build recommendation"}
            <ArrowRight />
          </button>
        </div>
        {!objective.trim() && <small>Enter an objective above to begin.</small>}
        <ErrorState message={error} />
        {pick && (
          <>
            {stale && (
              <p role="status" data-testid="advisor-stale">
                The objective changed since this recommendation. Build it again
                before saving.
              </p>
            )}
            <p>
              Agents set to Auto follow Strengths. Other assignments rotate
              through available providers. Review each one before saving.
            </p>
            {[...pick.members, pick.reviewer].filter(Boolean).map((id) => (
              <div className="recommendation" key={id}>
                <div>
                  <b>{member(id)?.name ?? id}</b>
                  {id === pick.reviewer && (
                    <span className="pill">Reviewer</span>
                  )}
                  <p>{pick.reasons[id]}</p>
                  {auto(id) && assignments[id] && (
                    <small>This fixed model overrides Strengths.</small>
                  )}
                </div>
                <select
                  aria-label={"Model for " + id}
                  value={assignments[id] ?? ""}
                  onChange={(e) =>
                    setAssignments({ ...assignments, [id]: e.target.value })
                  }
                >
                  {auto(id) && (
                    <option value="">Auto · now {autoLabel(id)}</option>
                  )}
                  {state.models
                    .filter((m) => m.enabled && m.id !== "auto")
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.id === "agy" ? "Antigravity default" : m.name}
                        {models.includes(m) ? "" : " · unavailable"}
                      </option>
                    ))}
                </select>
              </div>
            ))}
            <div className="flex gap-3 flex-wrap">
              <input
                aria-label="Team name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="flex-1"
              />
              <button
                type="button"
                className="primary"
                disabled={!name.trim() || busy || stale}
                onClick={save}
              >
                Save and select team
              </button>
            </div>
          </>
        )}
      </div>
    </details>
  );
}
