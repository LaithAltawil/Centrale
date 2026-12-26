import type { GitCommit, RunLink } from "./types";

/** One line on the map: a branch, followed along first parents. */
export type Track = {
  kind: "main" | "centrale" | "branch";
  /** Which of the branch styles to draw, 0 to STYLES - 1. */
  style: number;
  name: string;
  run?: RunLink;
};

export type Station = {
  lane: number;
  track: number;
  merge: boolean;
  /** Nothing newer (start) or nothing older (end) on this line. */
  start: boolean;
  end: boolean;
};

/**
 * A piece of track from a commit to one of its parents. It leaves lane `from`
 * at row `top`, runs down lane `via` and reaches lane `to` at row `bottom`.
 */
export type Segment = {
  top: number;
  bottom: number;
  from: number;
  via: number;
  to: number;
  track: number;
  merge: boolean;
  /** The parent is older than the loaded commits: the track runs off the map. */
  open: boolean;
  /** Where between two rows it runs level when it changes lane, 0 to 1. */
  leave: number;
  arrive: number;
};

export type Layout = {
  /** One per commit, in the same order. */
  stations: Station[];
  segments: Segment[];
  tracks: Track[];
  lanes: number;
};

export const STYLES = 4;

/** Follows first parents from a commit, as far as they are loaded. */
function chain(rows: Map<string, number>, commits: GitCommit[], from: number) {
  const shas = new Set<string>();
  let row: number | undefined = from;
  while (row !== undefined && !shas.has(commits[row].sha)) {
    shas.add(commits[row].sha);
    row = rows.get(commits[row].parents[0]);
  }
  return shas;
}

/** The main line: the default branch, here or on origin, whichever is ahead. */
function mainLine(
  rows: Map<string, number>,
  commits: GitCommit[],
  branch: string,
) {
  const find = (kind: string, name: string) =>
    commits.findIndex((c) =>
      c.refs.some((r) => r.kind === kind && r.name === name),
    );
  const local = branch ? find("branch", branch) : -1;
  const remote = branch ? find("remote", "origin/" + branch) : -1;
  if (local >= 0 && remote >= 0) {
    const ahead = chain(rows, commits, remote);
    if (ahead.has(commits[local].sha)) return ahead;
  }
  const tip = [local, remote, find("head", "HEAD"), 0].find((row) => row >= 0)!;
  return chain(rows, commits, tip);
}

/** Branch names on a commit, local ones first and without "origin/". */
const branchNames = (commit: GitCommit) =>
  ["branch", "remote"].flatMap((kind) =>
    commit.refs
      .filter((r) => r.kind === kind)
      .map((r) => r.name.replace(/^origin\//, "")),
  );

const runOf = (commit: GitCommit) =>
  commit.run ?? commit.refs.find((r) => r.run)?.run;

/**
 * Places commits on lanes. Commits must come newest first, with every commit
 * above its parents. Lane 0 is kept for the main line, so it stays straight.
 */
export function layout(commits: GitCommit[], defaultBranch: string): Layout {
  const stations: Station[] = [];
  const segments: Segment[] = [];
  const tracks: Track[] = [];
  if (!commits.length) return { stations, segments, tracks, lanes: 0 };

  const rows = new Map(commits.map((c, row) => [c.sha, row]));
  const main = mainLine(rows, commits, defaultBranch);
  let lanes = 1;

  tracks.push({ kind: "main", style: 0, name: defaultBranch });
  /** The look that is used least by the tracks beside it, then overall. */
  function freeStyle() {
    const used = Array.from({ length: STYLES }, () => 0);
    for (const t of tracks) if (t.kind === "branch") used[t.style]++;
    for (const w of waiting) {
      const beside = w && tracks[w.track];
      if (beside?.kind === "branch") used[beside.style] += commits.length;
    }
    return used.indexOf(Math.min(...used));
  }
  function addTrack(name: string, run?: RunLink) {
    tracks.push(
      run
        ? { kind: "centrale", style: 0, name, run }
        : { kind: "branch", style: freeStyle(), name },
    );
    return tracks.length - 1;
  }

  /** What each lane is waiting for. `line` is the segment already drawn in it. */
  type Waiting = { sha: string; track: number; line?: Segment };
  let joined: Segment[] = [];
  const [tip] = main;
  const waiting: (Waiting | undefined)[] = [{ sha: tip, track: 0 }];
  function freeLane() {
    let lane = 1;
    while (waiting[lane]) lane++;
    lanes = Math.max(lanes, lane + 1);
    return lane;
  }

  commits.forEach((commit, row) => {
    const arriving = waiting.flatMap((w, lane) =>
      w?.sha === commit.sha ? [lane] : [],
    );
    const onMain = main.has(commit.sha);
    // A line that already runs here goes straight on. Joining tracks bend in.
    const lane = onMain
      ? 0
      : (arriving.find((l) => !waiting[l]!.line?.merge) ??
        arriving[0] ??
        freeLane());

    const above = waiting[lane];
    const run = runOf(commit);
    const names = branchNames(commit);
    let track = 0;
    if (!onMain) {
      const known = above?.track ? tracks[above.track] : undefined;
      // Another branch's tip below this one: from here on it is that line.
      const other = run
        ? known?.run?.id !== run.id
        : !!known?.name && names.length > 0 && !names.includes(known.name);
      if (!known || (other && !above!.line?.merge))
        track = addTrack(names[0] ?? "", run);
      else {
        track = above!.track;
        known.name ||= names[0] ?? "";
        if (other) Object.assign(known, { kind: "centrale", style: 0, run });
      }
    }

    for (const segment of joined)
      if (arriving.includes(segment.to)) segment.via = segment.to = lane;
    joined = [];
    for (const from of arriving) {
      const line = waiting[from]!.line;
      if (line) {
        line.bottom = row;
        line.to = lane;
        line.open = false;
        if (line.merge && !onMain) line.track = track;
      }
      waiting[from] = undefined;
    }

    stations.push({
      lane,
      track,
      merge: commit.parents.length > 1,
      start: !above?.line,
      end: commit.parents.length === 0,
    });

    commit.parents.forEach((sha, index) => {
      if (commit.parents.indexOf(sha) !== index) return;
      const merge = index > 0;
      const shared = waiting.findIndex((w) => w?.sha === sha);
      const segment: Segment = {
        top: row,
        bottom: commits.length,
        from: lane,
        via: lane,
        to: lane,
        track,
        merge,
        open: true,
        leave: 0.3,
        arrive: 0.7,
      };
      if (!merge) {
        waiting[lane] = { sha, track, line: segment };
      } else if (shared >= 0 && waiting[shared]!.line) {
        // Another track already leads there: join it at the next row.
        const other = waiting[shared]!;
        segment.via = segment.to = shared;
        segment.bottom = row + 1;
        segment.open = false;
        if (other.track > 0) segment.track = other.track;
        joined.push(segment);
      } else {
        const via = shared >= 0 ? shared : freeLane();
        segment.via = segment.to = via;
        if (!main.has(sha)) segment.track = addTrack("");
        waiting[via] = { sha, track: segment.track, line: segment };
      }
      segments.push(segment);
    });
  });
  spread(segments);
  return { stations, segments, tracks, lanes };
}

/**
 * Tracks that leave or reach the same commit fan out instead of lying on top
 * of each other: the one that goes furthest stays level nearest to the commit.
 */
function spread(segments: Segment[]) {
  const leaving = new Map<number, Segment[]>();
  const arriving = new Map<number, Segment[]>();
  const add = (map: Map<number, Segment[]>, row: number, s: Segment) =>
    map.set(row, [...(map.get(row) ?? []), s]);
  for (const s of segments) {
    if (s.from !== s.via) add(leaving, s.top, s);
    if (s.via !== s.to) add(arriving, s.bottom, s);
  }
  const share = (i: number, n: number) => 0.18 + (0.34 * i) / (n - 1);
  for (const group of leaving.values())
    if (group.length > 1)
      group
        .sort((a, b) => Math.abs(b.via - b.from) - Math.abs(a.via - a.from))
        .forEach((s, i) => (s.leave = share(i, group.length)));
  for (const group of arriving.values())
    if (group.length > 1)
      group
        .sort((a, b) => Math.abs(b.via - b.to) - Math.abs(a.via - a.to))
        .forEach((s, i) => (s.arrive = 1 - share(i, group.length)));
}

/** Every commit that is on a remote branch, so a link to GitHub works. */
export function published(commits: GitCommit[]) {
  const found = new Set<string>();
  for (const commit of commits) {
    if (
      commit.refs.some(
        (r) => r.kind === "remote" && r.name.startsWith("origin/"),
      )
    )
      found.add(commit.sha);
    if (found.has(commit.sha)) commit.parents.forEach((p) => found.add(p));
  }
  return found;
}

export type Scale = { lane: number; row: number; left: number };

export const laneX = (scale: Scale, lane: number) =>
  scale.left + lane * scale.lane;
export const rowY = (scale: Scale, row: number) => (row + 0.5) * scale.row;

type Point = [number, number];

/**
 * Changes lane over a height, like a railway switch: at 45 degrees, with a
 * level stretch when the lanes are far apart.
 */
function change(
  x0: number,
  x1: number,
  y: number,
  h: number,
  level: number,
  arrives: boolean,
) {
  const wide = Math.abs(x1 - x0);
  const side = Math.sign(x1 - x0);
  if (wide <= h) {
    const start = arrives ? y + h - wide : y;
    return [
      [x0, start],
      [x1, start + wide],
    ] as Point[];
  }
  const first = h * level;
  return [
    [x0, y],
    [x0 + side * first, y + first],
    [x1 - side * (h - first), y + first],
    [x1, y + h],
  ] as Point[];
}

/**
 * SVG paths of a segment: the straight run, and the bends at its ends. They are
 * separate so that runs can be drawn over the bends that pass beneath them.
 */
export function trackPaths(segment: Segment, scale: Scale, rows: number) {
  const [from, via, to] = [segment.from, segment.via, segment.to].map((l) =>
    laneX(scale, l),
  );
  const top = rowY(scale, segment.top);
  const bottom = segment.open ? rows * scale.row : rowY(scale, segment.bottom);
  const both = from !== via && via !== to && segment.bottom - segment.top === 1;
  const height = both ? scale.row / 2 : Math.min(scale.row, bottom - top);
  const leave: Point[] =
    from === via
      ? []
      : [[from, top], ...change(from, via, top, height, segment.leave, false)];
  const arrive: Point[] =
    via === to
      ? []
      : change(via, to, bottom - height, height, segment.arrive, true);

  let start = leave.length ? top + height : top;
  let end = arrive.length ? bottom - height : bottom;
  const radius = scale.lane * 0.4;
  if (start >= end) {
    const all: Point[] = [[from, top], ...leave, ...arrive, [to, bottom]];
    return { bends: [rounded(all, radius)], run: "" };
  }
  // A bend keeps a bit of the straight track, so its last corner is round too.
  const rest = Math.min(6, (end - start) / 2);
  const bends: string[] = [];
  if (leave.length) {
    start += rest;
    bends.push(rounded([...leave, [via, start]], radius));
  }
  if (arrive.length) {
    end -= rest;
    bends.push(rounded([[via, end], ...arrive], radius));
  }
  return { bends, run: start < end ? `M${via} ${start}V${end}` : "" };
}

function rounded(points: Point[], radius: number) {
  const n = (value: number) => String(Math.round(value * 100) / 100);
  const at = (p: Point) => `${n(p[0])} ${n(p[1])}`;
  const line = points.filter(
    (p, i) => !i || p[0] !== points[i - 1][0] || p[1] !== points[i - 1][1],
  );
  let path = "M" + at(line[0]);
  for (let i = 1; i < line.length - 1; i++) {
    const [a, b, c] = [line[i - 1], line[i], line[i + 1]];
    const before = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const after = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const turn =
      ((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) /
      (before * after);
    if (Math.abs(turn) < 0.001) continue;
    // Every corner turns 45 degrees, so this is where the arc touches.
    const cut = Math.min(radius * Math.tan(Math.PI / 8), before / 2, after / 2);
    const r = cut / Math.tan(Math.PI / 8);
    const toward = (p: Point, length: number): Point => [
      b[0] + ((p[0] - b[0]) * cut) / length,
      b[1] + ((p[1] - b[1]) * cut) / length,
    ];
    path += `L${at(toward(a, before))}A${n(r)} ${n(r)} 0 0 ${turn > 0 ? 1 : 0} ${at(toward(c, after))}`;
  }
  return path + "L" + at(line[line.length - 1]);
}
