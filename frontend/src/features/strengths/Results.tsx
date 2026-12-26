import type { AppState, StrengthResult } from "../../api/types";
import { providerName } from "../providers/names";
import { modelName } from "./resolve";

const percent = (part: number, whole: number) =>
  Math.round((part / whole) * 100);

const modelFor = (state: AppState, row: StrengthResult) =>
  state.models.find(
    (m) => m.provider === row.provider && m.model === row.model,
  );

function label(state: AppState, row: StrengthResult) {
  const model = modelFor(state, row);
  return model
    ? modelName(state, model.id)
    : `${providerName(row.provider)} ${row.model || "default"}`;
}

const MEASURES = [
  {
    verb: "passed checks in",
    of: (r: StrengthResult) => [r.checks_passed, r.checks_failed],
  },
  {
    verb: "was approved in review",
    of: (r: StrengthResult) => [r.approved, r.changes_requested],
  },
];

/**
 * One model is clearly better when, on a measure with enough results for every
 * model compared, it leads by 20 points or more and trails on none.
 */
export function suggest(
  state: AppState,
  rows: StrengthResult[],
  minimum: number,
) {
  const ranked = rows.filter(
    (r) => r.steps >= minimum && modelFor(state, r)?.enabled,
  );
  if (ranked.length < 2) return;
  const rate = (r: StrengthResult, m: (typeof MEASURES)[number]) => {
    const [good, bad] = m.of(r);
    return good + bad >= minimum ? good / (good + bad) : null;
  };
  for (const best of ranked) {
    const rivals = ranked.filter((r) => r !== best);
    const gaps = MEASURES.map((m) => {
      const mine = rate(best, m);
      const theirs = rivals.map((r) => rate(r, m));
      if (mine === null || theirs.some((t) => t === null)) return null;
      return mine - Math.max(...(theirs as number[]));
    });
    const lead = gaps.findIndex((g) => g !== null && g >= 0.2 - 1e-9);
    if (lead < 0 || gaps.some((g) => g !== null && g < 0)) continue;
    const measure = MEASURES[lead];
    const say = (r: StrengthResult) => {
      const [good, bad] = measure.of(r);
      return `${good} of ${good + bad} (${percent(good, good + bad)}%)`;
    };
    return {
      id: modelFor(state, best)!.id,
      why: `${label(state, best)} ${measure.verb} ${say(best)}. ${rivals
        .map((r) => `${label(state, r)}: ${say(r)}`)
        .join(". ")}.`,
    };
  }
}

export default function Results({
  state,
  rows,
  minimum,
}: {
  state: AppState;
  rows: StrengthResult[];
  minimum: number;
}) {
  if (!rows.length)
    return <p className="st-quiet">No runs for this job yet.</p>;
  return (
    <ul className="st-results">
      {rows.map((r) => {
        const checks = r.checks_passed + r.checks_failed;
        return (
          <li key={r.provider + r.model}>
            <div>
              <b>{label(state, r)}</b>
              <span>
                {r.steps} {r.steps === 1 ? "step" : "steps"}
              </span>
            </div>
            {r.steps < minimum && (
              <em>
                Not enough runs yet ({r.steps} of {minimum})
              </em>
            )}
            <small>
              {checks
                ? `Checks passed ${r.checks_passed} of ${checks}`
                : "No checks ran"}
              {" · "}
              {r.approved + r.changes_requested
                ? `Reviews: ${r.approved} approved, ${r.changes_requested} sent back`
                : "Not reviewed"}
              {r.avg_tokens !== null &&
                ` · ${r.avg_tokens.toLocaleString()} tokens on average`}
            </small>
          </li>
        );
      })}
    </ul>
  );
}
