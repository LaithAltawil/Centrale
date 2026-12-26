import type { AppState, Entry, Picked } from "../../api/types";
import { providerName } from "../providers/names";

export const JOBS: [string, string, string][] = [
  ["research", "Research", "Find facts and sources, and compare options."],
  ["plan", "Planning", "Break work into steps and choose a design."],
  ["code", "Code", "Write and change code."],
  ["test", "Testing", "Write tests and track down failures."],
  ["review", "Review", "Check work and ask for changes."],
  ["docs", "Writing", "Guides, comments and release notes."],
  ["design", "Design", "Screens, flows and wording."],
  ["security", "Security", "Look for weak spots and unsafe handling."],
  ["data", "Data", "Analyse data, models and pipelines."],
];

/** Jobs that usually change files, so a read-only tool cannot do them. */
export const EDITING_JOBS = new Set(["code", "test", "docs"]);

export const jobName = (job: string) =>
  JOBS.find(([id]) => id === job)?.[1].toLowerCase() ?? job;

export const ordinal = (n: number) =>
  `${n}${n === 1 ? "st" : n === 2 ? "nd" : n === 3 ? "rd" : "th"}`;

export function modelName(state: AppState, id: string) {
  if (id === "agy") return "Antigravity default";
  return String(state.models.find((m) => m.id === id)?.name ?? id);
}

export const choicesOf = (record?: Entry) =>
  (record?.choices as string[] | undefined) ?? [];

/** A seeded record the user has not saved yet is a starting pick, not a fact. */
export const isStartingPick = (record?: Entry) => Number(record?.version) <= 1;

/** Why a model cannot be used for a step right now, or "" when it can. */
export function blocked(state: AppState, id: string, write: boolean) {
  const model = state.models.find((m) => m.id === id);
  if (!model) return "Not in Models";
  if (!model.enabled) return "Turned off";
  const provider = state.providers.find((p) => p.id === model.provider);
  if (!provider?.available)
    return `${providerName(String(model.provider))} is not connected`;
  if (write && provider.capabilities?.workspace_write === false)
    return "Read only, cannot edit files";
  return "";
}

export type Resolved = Picked & { model?: Entry; starting: boolean };

/** What an "auto" agent is expected to use. The plan preview has the final say. */
export function resolveAuto(
  state: AppState,
  job: string,
  write: boolean,
): Resolved {
  const record = state.strengths?.find((s) => s.id === job);
  const skipped: Picked["skipped"] = [];
  const starting = isStartingPick(record);
  for (const [index, id] of choicesOf(record).entries()) {
    const reason = blocked(state, id, write);
    if (reason) skipped.push({ model: id, reason });
    else
      return {
        job,
        rank: index + 1,
        skipped,
        starting,
        model: state.models.find((m) => m.id === id),
      };
  }
  const model = state.models.find(
    (m) => m.id !== "auto" && !blocked(state, m.id, write),
  );
  return { job, rank: 0, skipped, starting, model };
}

export function whyPicked(picked: Picked, starting: boolean) {
  const job = jobName(picked.job);
  if (!picked.rank)
    return `no choice for ${job} can be used, so another model is used`;
  const whose = starting ? "the starting pick" : "your choice";
  return picked.rank === 1
    ? `${starting ? whose : "your first choice"} for ${job}`
    : `${ordinal(picked.rank)} in ${starting ? "the starting picks" : "your choices"} for ${job}`;
}

export const jobOf = (state: AppState, agent?: Entry) =>
  String(state.roles.find((r) => r.id === agent?.role)?.job || "code");
