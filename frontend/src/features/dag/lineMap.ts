/** Layout for the workflow line map: run order goes left to right, one track per row. */
export type Spot = { col: number; row: number };
export type LineMap = {
  /** One per step, in the order the steps were given. */
  stations: Spot[];
  /** Track pieces, each from one column to the next. */
  tracks: { from: Spot; to: Spot }[];
  cols: number;
  rows: number;
  /** Steps that wait for each other in a loop. */
  looped: number[];
};

export function layoutLineMap(
  steps: { id: string; deps: string[] }[],
): LineMap {
  const byId = new Map<string, number>();
  steps.forEach((s, i) => {
    if (!byId.has(s.id)) byId.set(s.id, i);
  });

  // Longest path, visiting each step once. A dependency that closes a loop is
  // left out of the drawing, so a broken workflow still lays out.
  const column: number[] = [];
  const parents: number[][] = steps.map(() => []);
  const looped = new Set<number>();
  const trail: number[] = [];
  const visit = (i: number) => {
    if (column[i] !== undefined) return;
    trail.push(i);
    let col = 0;
    for (const id of new Set(steps[i].deps)) {
      const dep = byId.get(id);
      if (dep === undefined) continue;
      const at = trail.indexOf(dep);
      if (at >= 0) {
        for (const step of trail.slice(at)) looped.add(step);
        continue;
      }
      visit(dep);
      parents[i].push(dep);
      col = Math.max(col, column[dep] + 1);
    }
    trail.pop();
    column[i] = col;
  };
  steps.forEach((_, i) => visit(i));

  // A dependency that skips columns keeps its own track through them, so it
  // never runs behind another station. Lines from one step share that track.
  type Item = { key: string; col: number; step?: number; from: string[] };
  const cols = steps.length ? Math.max(...column) + 1 : 0;
  const columns: Item[][] = Array.from({ length: cols }, () => []);
  const passes = new Set<string>();
  steps.forEach((_, i) => {
    const from = parents[i].map((dep) => {
      let previous = `s${dep}`;
      for (let col = column[dep] + 1; col < column[i]; col++) {
        const key = `p${dep}.${col}`;
        if (!passes.has(key)) {
          passes.add(key);
          columns[col].push({ key, col, from: [previous] });
        }
        previous = key;
      }
      return previous;
    });
    columns[column[i]].push({ key: `s${i}`, col: column[i], step: i, from });
  });

  const spots = new Map<string, Spot>();
  const stations: Spot[] = [];
  const tracks: LineMap["tracks"] = [];
  let rows = 0;
  for (const items of columns) {
    // Stay on the highest track that leads in, else take the nearest free one.
    const wanted = new Map(
      items.map((item) => [
        item,
        item.from.length
          ? Math.min(...item.from.map((k) => spots.get(k)!.row))
          : 0,
      ]),
    );
    const taken = new Set<number>();
    // Ties go to stations, so passing lines move aside and not the steps.
    for (const item of [...items].sort(
      (a, b) =>
        wanted.get(a)! - wanted.get(b)! ||
        Number(a.step === undefined) - Number(b.step === undefined),
    )) {
      const want = wanted.get(item)!;
      let row = want;
      for (let step = 1; taken.has(row); step++) {
        if (!taken.has(want + step)) row = want + step;
        else if (want >= step && !taken.has(want - step)) row = want - step;
      }
      taken.add(row);
      rows = Math.max(rows, row + 1);
      const spot = { col: item.col, row };
      spots.set(item.key, spot);
      if (item.step !== undefined) stations[item.step] = spot;
      for (const key of item.from)
        tracks.push({ from: spots.get(key)!, to: spot });
    }
  }
  return { stations, tracks, cols, rows, looped: [...looped] };
}

/**
 * A track from one point to another further right: flat, a 45-degree switch,
 * flat. A tall switch gets a straight middle so it still fits between columns.
 * Corners are rounded with arcs.
 */
export function trackPath(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  gapStart: number,
  gap: number,
): string {
  if (y1 === y2) return `M${x1} ${y1}H${x2}`;
  const down = y2 > y1 ? 1 : -1;
  const dy = Math.abs(y2 - y1);
  const room = gap - 24;
  const slant = dy <= room ? dy : 24;
  const width = dy <= room ? dy : 2 * slant;
  const left = gapStart + (gap - width) / 2;
  const points: [number, number][] = [
    [x1, y1],
    [left, y1],
  ];
  if (dy > room)
    points.push(
      [left + slant, y1 + down * slant],
      [left + slant, y2 - down * slant],
    );
  points.push([left + width, y2], [x2, y2]);
  return roundedPath(points, 10);
}

function roundedPath(points: [number, number][], radius: number): string {
  const n = (v: number) => Math.round(v * 100) / 100;
  let d = `M${n(points[0][0])} ${n(points[0][1])}`;
  for (let i = 1; i < points.length - 1; i++) {
    const [px, py] = points[i - 1];
    const [x, y] = points[i];
    const [nx, ny] = points[i + 1];
    const a = Math.hypot(x - px, y - py);
    const b = Math.hypot(nx - x, ny - y);
    const [ux, uy, vx, vy] = [
      (x - px) / a,
      (y - py) / a,
      (nx - x) / b,
      (ny - y) / b,
    ];
    // Distance from the corner to where the arc starts, for this turn angle.
    const half = Math.tan(Math.acos(Math.min(1, ux * vx + uy * vy)) / 2);
    const cut = Math.min(radius * half, a / 2, b / 2);
    const r = n(cut / half);
    const sweep = ux * vy - uy * vx > 0 ? 1 : 0;
    d +=
      `L${n(x - ux * cut)} ${n(y - uy * cut)}` +
      `A${r} ${r} 0 0 ${sweep} ${n(x + vx * cut)} ${n(y + vy * cut)}`;
  }
  const [x, y] = points[points.length - 1];
  return d + `L${n(x)} ${n(y)}`;
}
