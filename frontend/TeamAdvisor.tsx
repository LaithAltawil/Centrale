import { useState } from "react";
import { UsersRound, ArrowRight } from "lucide-react";
import { api, type Registry } from "./registry";
import { confirmDialog } from "./desktop";
import { providerName } from "./ProviderPanel";

type Pick = {
  members: string[];
  reviewer: string;
  reasons: Record<string, string>;
};
export default function TeamAdvisor({
  state,
  project,
  objective,
  accept,
}: {
  state: Registry;
  project: string;
  objective: string;
  accept: (id: string) => void;
}) {
  const [advisor, setAdvisor] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [pick, setPick] = useState<Pick>(),
    [assignments, setAssignments] = useState<Record<string, string>>({}),
    [name, setName] = useState("Suggested team");
  const providers = state.providers
    .filter((p) => p.available)
    .sort((a, b) => a.id.localeCompare(b.id));
  const models = state.models
    .filter((m) => m.enabled && providers.some((p) => p.id === m.provider))
    .sort((a, b) => a.name.localeCompare(b.name));
  const member = (id: string) => state.agents.find((a) => a.id === id);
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
      const result = await api<Pick>("suggest", "POST", {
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
        .filter(Boolean)
        .forEach((id, index) => {
          const own = models.find((m) => m.id === member(id)?.model);
          const rotation = pool[index % pool.length];
          chosen[id] =
            (own && (!rotation || own.provider === rotation.provider)
              ? own.id
              : rotation?.id) ?? String(member(id)?.model ?? "");
        });
      setAssignments(chosen);
      setPick(result);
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
        assignments,
        budget: (pick.members.length + Number(!!pick.reviewer)) * 10000,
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
        {error && <p role="alert">{error}</p>}
        {pick && (
          <>
            <p>
              Model assignments rotate through available providers. Review each
              assignment before saving.
            </p>
            {[...pick.members, pick.reviewer].filter(Boolean).map((id) => (
              <div className="recommendation" key={id}>
                <div>
                  <b>{member(id)?.name ?? id}</b>
                  {id === pick.reviewer && (
                    <span className="pill">Reviewer</span>
                  )}
                  <p>{pick.reasons[id]}</p>
                </div>
                <select
                  aria-label={"Model for " + id}
                  value={assignments[id]}
                  onChange={(e) =>
                    setAssignments({ ...assignments, [id]: e.target.value })
                  }
                >
                  {state.models
                    .filter((m) => m.enabled)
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
                disabled={!name.trim() || busy}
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
