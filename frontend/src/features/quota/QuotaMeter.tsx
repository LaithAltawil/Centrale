import { AlertTriangle, Ban } from "lucide-react";
import type { QuotaWindow } from "../../api/types";
import { levelOf, percentLeft, periodLabel, resetsIn } from "./quota";

export default function QuotaMeter({
  window: w,
  label = periodLabel(w.period),
  detail,
}: {
  window: QuotaWindow;
  label?: string;
  detail?: string;
}) {
  const percent = percentLeft(w);
  const level = levelOf(w);
  const reset = resetsIn(w.resets_at);
  return (
    <div className="quota">
      <div className="quota-text">
        <span>{label}</span>
        <b>
          {level === "low" && <AlertTriangle aria-label="Low:" />}
          {level === "empty" && <Ban aria-label="Used up:" />}
          {percent}% left
        </b>
      </div>
      <div
        className={"quota-track " + level}
        role="meter"
        aria-label={`${label}, ${w.group}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={`${percent}% left${reset ? ", " + reset : ""}`}
      >
        <span style={{ width: percent + "%" }} />
      </div>
      {detail && <small>{detail}</small>}
      {reset && <small>{reset}</small>}
    </div>
  );
}
