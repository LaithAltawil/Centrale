import { useState } from "react";
import { Check, X } from "lucide-react";
import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";
import { goals } from "./progress";
import { remember, remembered } from "./storage";
import "./setup.css";

/** The whole list on the Guide page. On Home only what comes next. */
export default function Checklist({
  state,
  navigate,
  compact = false,
}: {
  state: AppState;
  navigate: (page: Page) => void;
  compact?: boolean;
}) {
  const [hidden, setHidden] = useState(() => remembered("checklist-hidden"));
  const list = goals(state);
  const done = list.filter((goal) => goal.done).length;
  const next = list.find((goal) => !goal.done);
  if (compact && (hidden || !next)) return null;
  const progress = (
    <div className="goal-progress">
      <div
        role="progressbar"
        aria-label="Getting started"
        aria-valuemin={0}
        aria-valuemax={list.length}
        aria-valuenow={done}
      >
        {list.map((goal) => (
          <i key={goal.id} className={goal.done ? "on" : ""} />
        ))}
      </div>
      <small>
        {done} of {list.length} done
      </small>
    </div>
  );

  if (compact && next)
    return (
      <article className="next-goal" data-testid="next-goal">
        <div>
          {progress}
          <h2>Next: {next.title}</h2>
          <p>{next.why}</p>
        </div>
        <div className="next-goal-actions">
          {next.page !== "command" && (
            <button
              type="button"
              className="primary"
              onClick={() => navigate(next.page)}
            >
              {next.action}
            </button>
          )}
          <button type="button" onClick={() => navigate("guide")}>
            Open the guide
          </button>
          <button
            type="button"
            aria-label="Hide getting started"
            title="Hide. It stays in the Guide."
            onClick={() => {
              remember("checklist-hidden");
              setHidden(true);
            }}
          >
            <X />
          </button>
        </div>
      </article>
    );

  return (
    <article data-testid="checklist">
      <div className="checklist-head">
        <h2>{next ? "Getting started" : "You are all set"}</h2>
        {progress}
      </div>
      <ol className="goals">
        {list.map((goal) => (
          <li key={goal.id} className={goal.done ? "done" : ""}>
            <span className="goal-mark">
              {goal.done && <Check aria-label="Done:" />}
            </span>
            <div>
              <strong>{goal.title}</strong>
              <p>{goal.why}</p>
            </div>
            {!goal.done && (
              <button
                type="button"
                className={goal === next ? "primary" : ""}
                onClick={() => navigate(goal.page)}
              >
                {goal.action}
              </button>
            )}
          </li>
        ))}
      </ol>
    </article>
  );
}
