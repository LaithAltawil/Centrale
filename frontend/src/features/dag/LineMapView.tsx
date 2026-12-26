import { AlertTriangle, Hand, Pencil, type LucideIcon } from "lucide-react";
import { layoutLineMap, trackPath } from "./lineMap";

const WIDTH = 148;
const GAP = 72;
const ROW = 112;
const DOT = 14;
/** Height of a station with its labels and marks. */
const STATION = 86;

const marks = {
  edit: { Icon: Pencil, text: "Can edit files" },
  ok: { Icon: Hand, text: "Needs your OK first" },
  problem: { Icon: AlertTriangle, text: "Has a problem" },
};
export type Mark = keyof typeof marks;

export type Station = {
  id: string;
  deps: string[];
  name: string;
  detail: string;
  testId: string;
  marks?: Mark[];
  /** Run state, drawn inside the station. `tone` is a status class. */
  state?: { tone: string; label: string; Icon: LucideIcon };
};

/** Steps drawn as a line map. Choosing a station picks that step. */
export default function LineMapView({
  steps,
  label,
  selected,
  onPick,
}: {
  steps: Station[];
  label: string;
  selected?: number;
  onPick: (index: number) => void;
}) {
  const map = layoutLineMap(steps);
  const left = (col: number) => col * (WIDTH + GAP);
  const y = (row: number) => row * ROW + DOT;
  const all = steps.map((step, i): Mark[] => {
    const own = step.marks ?? [];
    return map.looped.includes(i) && !own.includes("problem")
      ? [...own, "problem"]
      : own;
  });
  const used = (Object.keys(marks) as Mark[]).filter((m) =>
    all.some((list) => list.includes(m)),
  );
  const width = map.cols * WIDTH + (map.cols - 1) * GAP;
  // A bottom row that only carries a passing track needs no room for labels.
  const height = Math.max(
    0,
    ...map.stations.map((s) => s.row * ROW + STATION),
    ...map.tracks.map((t) => y(t.from.row) + DOT),
  );

  return (
    <div className="dag-map" data-testid="dag-map">
      <div className="dag-map-scroll">
        <div className="dag-map-canvas" style={{ width, height }}>
          <svg style={{ width, height }} aria-hidden="true">
            {map.tracks.map(({ from, to }, i) => (
              <path
                key={i}
                d={trackPath(
                  left(from.col) + WIDTH / 2,
                  y(from.row),
                  left(to.col) + WIDTH / 2,
                  y(to.row),
                  left(from.col) + WIDTH,
                  GAP,
                )}
              />
            ))}
          </svg>
          <ol aria-label={label}>
            {steps
              .map((step, i) => ({ step, i, spot: map.stations[i] }))
              .sort(
                (a, b) => a.spot.col - b.spot.col || a.spot.row - b.spot.row,
              )
              .map(({ step, i, spot }) => (
                <li
                  key={i}
                  style={{
                    left: left(spot.col),
                    top: spot.row * ROW,
                    width: WIDTH,
                  }}
                >
                  <button
                    type="button"
                    className={[
                      "dag-station",
                      step.state && "live",
                      all[i].includes("problem") && "problem",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    aria-current={i === selected ? "step" : undefined}
                    data-testid={step.testId}
                    onClick={() => onPick(i)}
                  >
                    {step.state ? (
                      <span
                        className={"dag-state " + step.state.tone}
                        aria-hidden="true"
                      >
                        <step.state.Icon />
                      </span>
                    ) : (
                      <span className="dag-dot" aria-hidden="true" />
                    )}
                    <b title={step.name}>{step.name}</b>
                    {step.state && <small>{step.state.label}</small>}
                    <small title={step.detail}>{step.detail}</small>
                    {all[i].length > 0 && (
                      <span className="dag-marks">
                        {all[i].map((m) => {
                          const { Icon, text } = marks[m];
                          return (
                            <span key={m} className={m} title={text}>
                              <Icon aria-hidden="true" />
                              <span className="sr-only">{text}</span>
                            </span>
                          );
                        })}
                      </span>
                    )}
                  </button>
                </li>
              ))}
          </ol>
        </div>
      </div>
      {used.length > 0 && (
        <ul className="dag-legend" aria-label="Map marks">
          {used.map((m) => {
            const { Icon, text } = marks[m];
            return (
              <li key={m} className={m}>
                <Icon aria-hidden="true" /> {text}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
