import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type Ref,
} from "react";
import { Tag, Zap } from "lucide-react";
import { ago } from "./format";
import {
  laneX,
  rowY,
  trackPaths,
  type Layout,
  type Scale,
  type Station,
  type Track,
} from "./layout";
import type { GitCommit, GitGraph } from "./types";

export const ROW = 46;
const EXTRA = 8;

const trackClass = (track: Track) =>
  "track " +
  (track.kind === "branch" ? "branch-" + track.style : "is-" + track.kind);

/** The five bays of the logo, see ui/Logo.tsx. */
const ROUNDHOUSE =
  "M193.12 214.16A108 108 0 0 1 110.95 234.65L121.79 183.65A56 56 0 0 0 159.61 174.23ZM100.19 232.36A108 108 0 0 1 33.47 180.23L80.32 157.37A56 56 0 0 0 111.03 181.37ZM28.65 170.34A108 108 0 0 1 28.65 85.66L75.50 108.51A56 56 0 0 0 75.50 147.49ZM33.47 75.77A108 108 0 0 1 100.19 23.64L111.03 74.63A56 56 0 0 0 80.32 98.63ZM110.95 21.35A108 108 0 0 1 193.12 41.84L159.61 81.77A56 56 0 0 0 121.79 72.35Z";

/** The brand mark, seen from above: the round table with the train on it. */
function Here({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x} ${y})`} data-testid="here">
      <circle className="here-halo" r="11" />
      <circle className="here-ground" r="12" />
      <path
        className="here-ring"
        transform="scale(.1) translate(-128 -128)"
        d={ROUNDHOUSE}
      />
      <circle className="here-core" r="3.6" />
    </g>
  );
}

function Stop({ x, y, station }: { x: number; y: number; station: Station }) {
  if (station.merge) return <circle className="junction" cx={x} cy={y} r="5" />;
  const reach = station.start || station.end ? 8 : 0;
  return (
    <>
      <path className="stop-edge" d={`M${x - reach} ${y}H${x + 9}`} />
      <path className="stop" d={`M${x - reach} ${y}H${x + 9}`} />
    </>
  );
}

function Line({ d, className }: { d: string; className: string }) {
  return (
    <g className={className}>
      <path className="gap" d={d} />
      <path className="rail" d={d} />
      <path className="inlay" d={d} />
    </g>
  );
}

/** Names on a commit. A branch and its twin on origin share one sign. */
function Signs({
  commit,
  track,
  defaultBranch,
}: {
  commit: GitCommit;
  track: Track;
  defaultBranch: string;
}) {
  const local = new Set(
    commit.refs.filter((r) => r.kind === "branch").map((r) => r.name),
  );
  const order = { head: 0, branch: 1, remote: 2, tag: 3 };
  const refs = commit.refs
    .filter(
      (r) => r.kind !== "remote" || !local.has(r.name.replace(/^origin\//, "")),
    )
    .sort((a, b) => order[a.kind] - order[b.kind]);
  return (
    <>
      {refs.slice(0, 3).map((ref) => {
        if (ref.kind === "head")
          return (
            <span className="sign here" key="HEAD">
              You are here{" "}
            </span>
          );
        if (ref.kind === "tag")
          return (
            <span className="sign tag" key={"tag " + ref.name}>
              <Tag aria-label="Tag" />
              <span>{ref.name}</span>{" "}
            </span>
          );
        const plain = ref.name.replace(/^origin\//, "");
        const both = commit.refs.some(
          (r) => r.kind === "remote" && r.name === "origin/" + ref.name,
        );
        const look = ref.run
          ? "is-centrale"
          : plain === defaultBranch
            ? "is-main"
            : track.kind === "main"
              ? ""
              : trackClass(track);
        return (
          <span
            className={`sign ${ref.kind} ${look}`}
            key={ref.kind + ref.name}
            title={both ? "Also on origin" : undefined}
          >
            {ref.run && <Zap aria-label="Made by Centrale" />}
            <span>{ref.name}</span>
            {both && <small> + origin</small>}{" "}
          </span>
        );
      })}
      {refs.length > 3 && (
        <span
          className="sign"
          title={refs
            .slice(3)
            .map((r) => r.name)
            .join(", ")}
        >
          +{refs.length - 3}
        </span>
      )}
    </>
  );
}

export type MapHandle = { goTo: (row: number) => void };

export default function TrackMap({
  graph,
  plan,
  now,
  selected,
  onSelect,
  onOpenRun,
  handle,
}: {
  graph: GitGraph;
  plan: Layout;
  now: number;
  selected: string;
  onSelect: (sha: string) => void;
  onOpenRun: (runId: string) => void;
  handle: Ref<MapHandle>;
}) {
  const { commits } = graph;
  const box = useRef<HTMLDivElement>(null);
  const focusNext = useRef(false);
  const [active, setActive] = useState(0);
  const [first, setFirst] = useState(0);
  const [size, setSize] = useState({ width: 700, height: 640 });

  useEffect(() => {
    const node = box.current!;
    const measure = () => {
      if (node.clientHeight)
        setSize({ width: node.clientWidth, height: node.clientHeight });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const current = Math.min(active, commits.length - 1);
  const from = Math.max(0, first - EXTRA);
  const to = Math.min(
    commits.length,
    first + Math.ceil(size.height / ROW) + EXTRA,
  );

  const scale: Scale = useMemo(() => {
    const room = size.width < 560 ? 84 : 170;
    return {
      row: ROW,
      left: 18,
      lane: Math.max(9, Math.min(22, Math.floor(room / plan.lanes))),
    };
  }, [size.width, plan.lanes]);
  const mapWidth = laneX(scale, plan.lanes - 1) + 26;

  // Bends first, then straight runs, then the main line: later ones pass over.
  const drawn = useMemo(() => {
    const pieces = plan.segments.flatMap((segment, i) => {
      const { bends, run } = trackPaths(segment, scale, commits.length);
      const { top, bottom, track, merge } = segment;
      const look = trackClass(plan.tracks[track]);
      const piece = { top, bottom, look };
      return [
        ...bends.map((d, n) => ({
          ...piece,
          d,
          key: `${i} ${n}`,
          look: look + " bend",
          rank: merge ? 0 : 1,
        })),
        ...(run
          ? [{ ...piece, d: run, key: `${i}`, rank: track === 0 ? 3 : 2 }]
          : []),
      ];
    });
    return pieces.sort((a, b) => a.rank - b.rank);
  }, [plan, scale, commits.length]);

  function goTo(row: number, focus = true) {
    const at = Math.max(0, Math.min(commits.length - 1, row));
    const node = box.current;
    setActive(at);
    focusNext.current = focus;
    if (!node) return;
    const top = at * ROW;
    if (top < node.scrollTop) node.scrollTop = top;
    else if (top + ROW > node.scrollTop + size.height)
      node.scrollTop = top + ROW - size.height;
    setFirst(Math.floor(node.scrollTop / ROW));
  }

  useEffect(() => {
    const api: MapHandle = {
      goTo(row) {
        if (box.current)
          box.current.scrollTop = Math.max(0, row * ROW - size.height / 3);
        goTo(row);
      },
    };
    if (typeof handle === "function") handle(api);
    else if (handle) handle.current = api;
  });

  // The row may not have been on the page before this render.
  useLayoutEffect(() => {
    if (!focusNext.current) return;
    focusNext.current = false;
    box.current
      ?.querySelector<HTMLElement>(`[data-row="${current}"]`)
      ?.focus({ preventScroll: true });
  });

  function onKeyDown(event: KeyboardEvent) {
    const page = Math.max(1, Math.floor(size.height / ROW) - 1);
    const next = {
      ArrowDown: current + 1,
      ArrowUp: current - 1,
      PageDown: current + page,
      PageUp: current - page,
      Home: 0,
      End: commits.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    goTo(next);
  }

  const shown = [];
  for (let row = from; row < to; row++) shown.push(row);
  // The row that holds the keyboard focus stays, wherever the list scrolls.
  if (current < from) shown.unshift(current);
  else if (current >= to) shown.push(current);

  const top = from * ROW;
  const height = (to - from) * ROW;
  return (
    <div
      className="repo-map"
      ref={box}
      onScroll={(e) => setFirst(Math.floor(e.currentTarget.scrollTop / ROW))}
    >
      <div className="repo-lines">
        <ol
          aria-label="Commits, newest first"
          style={{ height: commits.length * ROW }}
          onKeyDown={onKeyDown}
        >
          {shown.map((row) => {
            const commit = commits[row];
            const track = plan.tracks[plan.stations[row].track];
            const run = commit.run ?? commit.refs.find((r) => r.run)?.run;
            return (
              <li
                key={commit.sha}
                aria-setsize={commits.length}
                aria-posinset={row + 1}
                style={{ top: row * ROW, height: ROW }}
                className={commit.sha === selected ? "chosen" : undefined}
              >
                <button
                  type="button"
                  className="repo-row"
                  data-row={row}
                  tabIndex={row === current ? 0 : -1}
                  aria-current={commit.sha === selected || undefined}
                  style={{ paddingLeft: mapWidth }}
                  onFocus={() => setActive(row)}
                  onClick={() => onSelect(commit.sha)}
                >
                  <span className="repo-subject">
                    {commit.subject || "(no message)"}
                  </span>{" "}
                  <span className="repo-meta">
                    <Signs
                      commit={commit}
                      track={track}
                      defaultBranch={graph.default_branch}
                    />{" "}
                    <span className="repo-by">
                      {commit.author} · {ago(commit.date, now)}
                    </span>
                  </span>
                </button>
                {run && (
                  <button
                    type="button"
                    className="repo-run"
                    title={run.objective}
                    onClick={() => onOpenRun(run.id)}
                  >
                    Open run
                  </button>
                )}
              </li>
            );
          })}
        </ol>
        <svg
          aria-hidden="true"
          className="repo-tracks"
          style={{ top, width: mapWidth, height }}
          viewBox={`0 ${top} ${mapWidth} ${height}`}
        >
          {plan.stations.slice(from, to).map((station, i) => (
            <path
              key={commits[from + i].sha}
              className="guide"
              d={`M${laneX(scale, station.lane)} ${rowY(scale, from + i)}H${mapWidth - 8}`}
            />
          ))}
          {drawn.map((piece) =>
            piece.bottom < from || piece.top >= to ? null : (
              <Line key={piece.key} d={piece.d} className={piece.look} />
            ),
          )}
          {plan.stations.slice(from, to).map((station, i) => {
            const x = laneX(scale, station.lane);
            const y = rowY(scale, from + i);
            const { sha } = commits[from + i];
            return (
              <g key={sha} className={trackClass(plan.tracks[station.track])}>
                {sha === graph.head.sha ? (
                  <Here x={x} y={y} />
                ) : (
                  <Stop x={x} y={y} station={station} />
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

const samples: [string, string][] = [
  ["is-main", "Main line"],
  ["is-centrale", "Made by Centrale"],
  ["branch-0", "Other branches"],
];

export function MapKey() {
  return (
    <ul className="repo-key" aria-label="Map key">
      {samples.map(([look, name]) => (
        <li key={look}>
          <svg aria-hidden="true" viewBox="0 0 34 16">
            <Line className={"track " + look} d="M2 8H32" />
          </svg>
          {name}
        </li>
      ))}
      <li>
        <svg aria-hidden="true" viewBox="0 0 34 16">
          <Line className="track is-main" d="M2 8H32" />
          <g className="track is-main">
            <circle className="junction" cx="17" cy="8" r="5" />
          </g>
        </svg>
        Merge
      </li>
    </ul>
  );
}
