import { ArrowRight } from "lucide-react";
import type { AppState } from "../../api/types";
import { jobName, modelName, whyPicked } from "../strengths/resolve";
import type { Composer as Draft } from "./useComposer";

/** The line-up for Full when no team is chosen. */
export default function BestOfEach({
  state,
  draft,
}: {
  state: AppState;
  draft: Draft;
}) {
  if (!draft.lineup) return null;
  return (
    <div className="lineup" data-testid="lineup">
      <p>
        <b>Best of each.</b> Every step goes to the best model for its job.
      </p>
      <ol aria-label="Line-up">
        {draft.lineup.map(({ node, picked }, i) => (
          <li key={node.id}>
            {i > 0 && <ArrowRight aria-label="then" />}
            <span>
              <small>{jobName(picked.job)}</small>
              <b>
                {picked.model
                  ? modelName(state, picked.model.id)
                  : "No connected model"}
              </b>
              <small>{whyPicked(picked, picked.starting)}</small>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
