import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { ArrowDown, ArrowUp, GripVertical, X } from "lucide-react";
import { api } from "../../api/client";
import type { AppState, Entry, StrengthResults } from "../../api/types";
import { ErrorState } from "../../ui/States";
import Results, { suggest } from "./Results";
import {
  blocked,
  choicesOf,
  EDITING_JOBS,
  isStartingPick,
  JOBS,
  modelName,
  ordinal,
} from "./resolve";
import "./strengths.css";

export type StrengthDraft = { choices: string[]; note: string };
export type StrengthDrafts = Record<string, StrengthDraft>;

export default function Strengths({
  state,
  drafts,
  setDrafts,
  reload,
}: {
  state: AppState;
  drafts: StrengthDrafts;
  setDrafts: Dispatch<SetStateAction<StrengthDrafts>>;
  reload: () => void;
}) {
  const [results, setResults] = useState<StrengthResults | null>();

  useEffect(() => {
    let active = true;
    api<StrengthResults>("strengths/results")
      .then((r) => active && setResults(r?.jobs ? r : null))
      .catch(() => active && setResults(null));
    return () => {
      active = false;
    };
  }, []);

  if (!state.strengths?.length)
    return (
      <p>
        Strengths are not available yet. Update or restart the Centrale server,
        then refresh.
      </p>
    );

  return (
    <div className="st">
      <p className="st-intro">
        Use each model for what it does best, in your order. Agents set to Auto
        take the first choice that can be used.
      </p>
      {results === null && (
        <p className="st-quiet">
          Your results are not available from the server right now.
        </p>
      )}
      {JOBS.map(([job, name, what]) => {
        const record = state.strengths!.find((s) => s.id === job);
        if (!record) return null;
        return (
          <Job
            key={job}
            state={state}
            record={record}
            name={name}
            what={what}
            draft={drafts[job]}
            setDraft={(next) =>
              setDrafts((all) => {
                const rest = { ...all };
                if (next) rest[job] = next;
                else delete rest[job];
                return rest;
              })
            }
            rows={results?.jobs[job]}
            minimum={results?.minimum ?? 5}
            reload={reload}
          />
        );
      })}
    </div>
  );
}

function Job({
  state,
  record,
  name,
  what,
  draft,
  setDraft,
  rows,
  minimum,
  reload,
}: {
  state: AppState;
  record: Entry;
  name: string;
  what: string;
  draft?: StrengthDraft;
  setDraft: (next?: StrengthDraft) => void;
  rows?: StrengthResults["jobs"][string];
  minimum: number;
  reload: () => void;
}) {
  const job = record.id;
  const saved = {
    choices: choicesOf(record),
    note: String(record.note ?? ""),
  };
  const { choices, note } = draft ?? saved;
  const [busy, pending] = useState(false);
  const [error, fail] = useState("");
  const [done, setDone] = useState("");
  const [drag, setDrag] = useState<number>();
  const [focus, setFocus] = useState("");

  const write = EDITING_JOBS.has(job);
  const usedAt = choices.findIndex((id) => !blocked(state, id, write));
  const hint = suggest(state, rows ?? [], minimum);

  // Moving a row can drop focus; put it back on the button that was used.
  useEffect(() => {
    if (!focus) return;
    const [id, way] = focus.split("|");
    const find = (w: string) =>
      document.querySelector<HTMLButtonElement>(
        `[data-move="${job}|${id}|${w}"]`,
      );
    const button = find(way);
    (button && !button.disabled
      ? button
      : find(way === "up" ? "down" : "up")
    )?.focus();
  }, [focus, choices, job]);

  function change(next: Partial<StrengthDraft>) {
    fail("");
    setDone("");
    const value = { choices, note, ...next };
    setDraft(
      JSON.stringify(value) === JSON.stringify(saved) ? undefined : value,
    );
  }
  function move(from: number, to: number) {
    if (to < 0 || to >= choices.length || from === to) return;
    const next = [...choices];
    next.splice(to, 0, ...next.splice(from, 1));
    change({ choices: next });
  }

  async function save() {
    pending(true);
    fail("");
    try {
      await api(`strengths/${job}`, "PUT", { ...record, choices, note });
      setDraft(undefined);
      setDone("Saved.");
      reload();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  return (
    <article className="st-job" aria-label={name} data-testid={"job-" + job}>
      <header>
        <h2>{name}</h2>
        <p>{what}</p>
        {isStartingPick(record) && !draft && (
          <span className="st-start">
            Starting pick, change it to fit your experience
          </span>
        )}
      </header>

      <div className="st-lineup">
        {!choices.length && (
          <p className="st-quiet">
            No preference yet. Any connected model is used.
          </p>
        )}
        <ol aria-label={`${name} choices in order`}>
          {choices.map((id, i) => {
            const problem = blocked(state, id, write);
            const label = modelName(state, id);
            return (
              <li
                key={id}
                className={
                  (i ? "st-choice" : "st-choice first") +
                  (problem ? " unusable" : "")
                }
                draggable
                onDragStart={(e) => {
                  e.dataTransfer?.setData("text/plain", id);
                  setDrag(i);
                }}
                onDragOver={(e) => drag !== undefined && e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (drag !== undefined) move(drag, i);
                  setDrag(undefined);
                }}
                onDragEnd={() => setDrag(undefined)}
              >
                <GripVertical aria-hidden="true" className="st-grip" />
                <span className="st-rank">{ordinal(i + 1)}</span>
                <span className="st-model">
                  <b>{label}</b>
                  {problem && <small>{problem}</small>}
                </span>
                {(["up", "down"] as const).map((way) => (
                  <button
                    type="button"
                    key={way}
                    data-move={`${job}|${id}|${way}`}
                    aria-label={`Move ${label} ${way} for ${name}`}
                    disabled={way === "up" ? !i : i === choices.length - 1}
                    onClick={() => {
                      move(i, way === "up" ? i - 1 : i + 1);
                      setFocus(`${id}|${way}`);
                    }}
                  >
                    {way === "up" ? <ArrowUp /> : <ArrowDown />}
                  </button>
                ))}
                <button
                  type="button"
                  aria-label={`Remove ${label} from ${name}`}
                  onClick={() =>
                    change({ choices: choices.filter((c) => c !== id) })
                  }
                >
                  <X />
                </button>
              </li>
            );
          })}
        </ol>
        {choices.length > 0 && usedAt !== 0 && (
          <p className="st-instead" role="status">
            {usedAt > 0
              ? `Right now ${modelName(state, choices[usedAt])}, your ${ordinal(usedAt + 1)} choice, is used instead.`
              : "None of these can be used right now. Another connected model is used instead."}
          </p>
        )}
        <select
          aria-label={`Add a model for ${name}`}
          value=""
          onChange={(e) =>
            e.target.value && change({ choices: [...choices, e.target.value] })
          }
        >
          <option value="">Add a model…</option>
          {state.models
            .filter(
              (m) => m.enabled && m.id !== "auto" && !choices.includes(m.id),
            )
            .map((m) => (
              <option key={m.id} value={m.id}>
                {modelName(state, m.id)}
              </option>
            ))}
        </select>
        <textarea
          rows={2}
          className="st-note"
          aria-label={`Your reason for ${name}`}
          placeholder="Why this order? For example: better sources"
          maxLength={500}
          value={note}
          onChange={(e) => change({ note: e.target.value })}
        />
      </div>

      <div
        className="st-yours"
        role="group"
        aria-label={`Your results for ${name}`}
      >
        <h3>Your results</h3>
        {rows ? (
          <Results state={state} rows={rows} minimum={minimum} />
        ) : (
          <p className="st-quiet">No runs for this job yet.</p>
        )}
        {hint && choices[0] !== hint.id && (
          <div className="st-hint">
            <strong>Try {modelName(state, hint.id)} first?</strong>
            <p>{hint.why}</p>
            <button
              type="button"
              onClick={() =>
                change({
                  choices: [hint.id, ...choices.filter((c) => c !== hint.id)],
                })
              }
            >
              Put it first
            </button>
          </div>
        )}
      </div>

      {(draft || error || done) && (
        <footer>
          <ErrorState message={error} />
          {draft && (
            <>
              <span>Unsaved changes</span>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  fail("");
                  setDraft(undefined);
                }}
              >
                Discard
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void save()}
              >
                Save {name.toLowerCase()}
              </button>
            </>
          )}
          {done && !draft && <span role="status">{done}</span>}
        </footer>
      )}
    </article>
  );
}
