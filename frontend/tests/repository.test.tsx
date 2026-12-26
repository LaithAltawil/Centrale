import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetDesktopConfigForTest } from "../src/api/desktop";
import type { Entry } from "../src/api/types";
import { ago, isGitHub } from "../src/features/repository/format";
import {
  layout,
  published,
  trackPaths,
  type Segment,
} from "../src/features/repository/layout";
import { splitPatch } from "../src/features/repository/patch";
import Repository from "../src/features/repository/Repository";
import type {
  CommitDetail,
  CommitFile,
  GitCommit,
  GitGraph,
  GitRef,
  Pull,
} from "../src/features/repository/types";

/** "c: a b" is commit c with parents a and b, "@name" a branch on it. */
function history(...lines: string[]): GitCommit[] {
  return lines.map((line) => {
    const [sha, rest = ""] = line.split(":");
    const words = rest.trim().split(/\s+/).filter(Boolean);
    const refs = words
      .filter((w) => w.startsWith("@"))
      .map((w): GitRef => {
        const name = w.slice(1);
        if (name === "HEAD") return { name, kind: "head" };
        return { name, kind: name.startsWith("origin/") ? "remote" : "branch" };
      });
    return {
      sha,
      parents: words.filter((w) => !w.startsWith("@")),
      author: "Mona",
      date: "2026-12-24T10:00:00Z",
      subject: "Subject " + sha,
      refs,
    };
  });
}

/**
 * Walks the drawn track of every segment and checks it against the real
 * parents. Joined segments continue on the track they join.
 */
function check(commits: GitCommit[], branch = "main") {
  const plan = layout(commits, branch);
  const { stations, segments } = plan;
  expect(stations).toHaveLength(commits.length);
  const rows = new Map(commits.map((c, i) => [c.sha, i]));

  const follow = (s: Segment): number | "open" => {
    if (s.open) return "open";
    if (stations[s.bottom]?.lane === s.to) return s.bottom;
    const next = segments.find(
      (o) =>
        o !== s &&
        o.via === s.to &&
        o.top < s.bottom &&
        (o.bottom > s.bottom || o.open),
    );
    expect(next, "a joining track must meet another one").toBeDefined();
    return follow(next!);
  };
  commits.forEach((commit, row) => {
    const mine = segments.filter((s) => s.top === row);
    expect(mine.map(follow)).toEqual(
      commit.parents.map((p) => rows.get(p) ?? "open"),
    );
    mine.forEach((s) => expect(s.from).toBe(stations[row].lane));
  });
  // No track runs through the stop of a commit it does not belong to.
  for (const s of segments)
    for (let row = s.top + 1; row < s.bottom; row++)
      expect(stations[row].lane).not.toBe(s.via);
  // Two tracks never share a lane between the same two rows.
  const used = new Set<string>();
  for (const s of segments)
    for (let row = s.top; row < s.bottom; row++) {
      const changes = s.from !== s.via && row === s.top;
      const leaves = s.to !== s.via && row === s.bottom - 1;
      if (changes || leaves) continue;
      const key = `${s.via} ${row}`;
      expect(used.has(key)).toBe(false);
      used.add(key);
    }
  return plan;
}
const lanes = (plan: ReturnType<typeof layout>) =>
  plan.stations.map((s) => s.lane);

describe("track layout", () => {
  it("draws nothing without commits", () => {
    expect(layout([], "main")).toEqual({
      stations: [],
      segments: [],
      tracks: [],
      lanes: 0,
    });
  });

  it("keeps a linear history on one straight line", () => {
    const plan = check(history("c: b @main @HEAD", "b: a", "a:"));
    expect(lanes(plan)).toEqual([0, 0, 0]);
    expect(plan.lanes).toBe(1);
    expect(plan.stations.map((s) => [s.start, s.end])).toEqual([
      [true, false],
      [false, false],
      [false, true],
    ]);
  });

  it("puts a branch beside the main line, even when it is newer", () => {
    const plan = check(history("x: a @topic @HEAD", "b: a @main", "a:"));
    expect(lanes(plan)).toEqual([1, 0, 0]);
    expect(plan.tracks.map((t) => t.kind)).toEqual(["main", "branch"]);
    expect(plan.tracks[1].name).toBe("topic");
    expect(plan.segments[0]).toMatchObject({
      from: 1,
      via: 1,
      to: 0,
      bottom: 2,
    });
  });

  it("brings a merged branch out of the merge and back into the main line", () => {
    const plan = check(history("m: b x @main", "x: a", "b: a", "a:"));
    expect(lanes(plan)).toEqual([0, 1, 0, 0]);
    expect(plan.stations[0].merge).toBe(true);
    expect(plan.segments[1]).toMatchObject({
      from: 0,
      via: 1,
      to: 1,
      merge: true,
    });
  });

  it("gives every parent of an octopus merge its own track", () => {
    const plan = check(
      history("m: b x y z @main", "z: a", "y: a", "x: a", "b: a", "a:"),
    );
    expect(plan.lanes).toBe(4);
    const out = plan.segments.slice(1, 4);
    expect(new Set(out.map((s) => s.track)).size).toBe(3);
    // Side by side they look different and run level at different heights.
    expect(new Set(out.map((s) => plan.tracks[s.track].style)).size).toBe(3);
    expect(new Set(out.map((s) => s.leave)).size).toBe(3);
  });

  it("handles several roots", () => {
    const plan = check(history("b: a @main", "d: c @docs", "c:", "a:"));
    expect(lanes(plan)).toEqual([0, 1, 1, 0]);
    expect(plan.stations.filter((s) => s.end)).toHaveLength(2);
  });

  it("lets tracks run off the map where parents are not loaded", () => {
    const plan = check(history("m: b x @main", "t: q @topic", "b: old"));
    const open = plan.segments.filter((s) => s.open);
    expect(open).toHaveLength(3);
    expect(open.every((s) => s.bottom === 3)).toBe(true);
    expect(new Set(open.map((s) => s.via)).size).toBe(3);
  });

  it("does not pretend that main was merged at a newer commit", () => {
    // f merges a, while the main line has already moved on to c.
    const plan = check(
      history("f: e a @topic", "c: b @main", "b: a", "e: a", "a:"),
    );
    const merge = plan.segments[1];
    expect(merge.merge).toBe(true);
    expect(merge.via).not.toBe(0);
    expect(merge.to).toBe(0);
  });

  it("joins a track that already leads to the merged commit", () => {
    const plan = check(
      history("m: b x @main", "n: y x @topic", "b: a", "y: a", "x: a", "a:"),
    );
    expect(plan.segments[3]).toMatchObject({
      top: 1,
      bottom: 2,
      to: 1,
      open: false,
    });
  });

  it("keeps crossing lanes apart", () => {
    check(
      history(
        "a1: a2 b2 @a",
        "b1: b2 c2 @b",
        "c1: c2 a2 @c",
        "m1: m2 a1x @main",
        "a1x: a2",
        "a2: m2",
        "b2: m3",
        "c2: b3",
        "m2: m3",
        "b3: m3",
        "m3:",
      ),
    );
  });

  it("stays correct for many random histories", () => {
    let seed = 7;
    const random = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return Math.floor((seed / 2147483648) * n);
    };
    for (let round = 0; round < 150; round++) {
      const size = 2 + random(40);
      const commits = history(
        ...Array.from({ length: size }, (_, i) => {
          const parents = new Set<string>();
          const count = [0, 1, 1, 1, 1, 2, 2, 3][random(8)];
          for (let p = 0; p < count; p++)
            parents.add("c" + (i + 1 + random(6)));
          const ref = random(5) ? "" : ` @b${i}`;
          return `c${i}: ${[...parents].join(" ")}${i ? ref : " @main"}`;
        }),
      );
      check(commits);
    }
  });

  it("follows origin when it is ahead, and the local branch when they split", () => {
    const ahead = check(history("b: a @origin/main", "a: @main"));
    expect(lanes(ahead)).toEqual([0, 0]);
    const split = check(history("r: a @origin/main", "l: a @main", "a:"));
    expect(lanes(split)).toEqual([1, 0, 0]);
  });

  it("uses the checked-out commit when the default branch is not loaded", () => {
    const plan = check(history("x: a @topic", "h: a @HEAD", "a:"), "gone");
    expect(lanes(plan)).toEqual([1, 0, 0]);
  });

  it("marks tracks made by Centrale, before and after the merge", () => {
    const run = { id: "r1", objective: "Do x" };
    const open = history("x: w @fix", "w: a", "a: @main");
    open[0].refs[0].run = run;
    const plan = check(open);
    expect(plan.tracks[plan.stations[1].track]).toMatchObject({
      kind: "centrale",
      name: "fix",
      run,
    });
    const merged = history("m: a x @main", "x: a", "a:");
    merged[1].run = run;
    const after = check(merged);
    expect(after.tracks[after.stations[1].track]).toMatchObject({
      kind: "centrale",
      run,
    });
    expect(after.segments[1].track).toBe(after.stations[1].track);
  });

  it("starts a new line where another branch begins below", () => {
    const plan = check(history("b: a @upper", "a: m @lower", "m: @main"));
    expect(lanes(plan)).toEqual([1, 1, 0]);
    expect(plan.tracks.map((t) => t.name)).toEqual(["main", "upper", "lower"]);
  });

  it("lays out 500 commits quickly", () => {
    const commits = history(
      ...Array.from({ length: 500 }, (_, i) =>
        i % 3 ? `c${i}: c${i + 1}` : `c${i}: c${i + 1} c${i + 9}`,
      ),
    );
    const start = performance.now();
    check(commits);
    layout(commits, "main");
    expect(performance.now() - start).toBeLessThan(1500);
  });
});

describe("track shape", () => {
  const scale = { lane: 20, row: 46, left: 10 };
  const segment: Segment = {
    top: 0,
    bottom: 2,
    from: 0,
    via: 1,
    to: 1,
    track: 1,
    merge: true,
    open: false,
    leave: 0.3,
    arrive: 0.7,
  };
  it("is straight on one lane", () => {
    expect(trackPaths({ ...segment, via: 0, to: 0 }, scale, 3)).toEqual({
      bends: [],
      run: "M10 23V115",
    });
  });
  it("turns with arcs, never with curves, and has no gaps", () => {
    for (const to of [1, 4, 9]) {
      const { bends, run } = trackPaths({ ...segment, via: to, to }, scale, 3);
      const x = 10 + to * 20;
      expect(bends).toHaveLength(1);
      expect(bends[0]).toMatch(/^M10 23L.*A/);
      expect(bends[0]).not.toMatch(/[CSQT]/);
      expect(bends[0].endsWith(`L${x} 75`)).toBe(true);
      expect(run).toBe(`M${x} 75V115`);
    }
  });
  it("connects every piece from the commit to its parent", () => {
    const ends = (d: string) => {
      const n = d.replace(/A[\d.]+ [\d.]+ 0 0 [01] /g, "L").split(/[MLV]/);
      const first = n[1].split(" ").map(Number);
      const last = n[n.length - 1].split(" ").map(Number);
      return [first, last.length === 1 ? [first[0], last[0]] : last];
    };
    for (const bottom of [1, 2, 5])
      for (const from of [0, 3])
        for (const via of [0, 1, 6])
          for (const to of [0, 1, 6]) {
            const { bends, run } = trackPaths(
              { ...segment, bottom, from, via, to },
              scale,
              9,
            );
            const pieces = [...bends, run].filter(Boolean).map(ends);
            pieces.sort((a, b) => a[0][1] - b[0][1]);
            expect(pieces[0][0]).toEqual([10 + from * 20, 23]);
            pieces
              .slice(1)
              .forEach((p, i) => expect(p[0]).toEqual(pieces[i][1]));
            expect(pieces.at(-1)![1]).toEqual([10 + to * 20, 23 + bottom * 46]);
          }
  });
  it("can change lane twice between two rows", () => {
    const { bends, run } = trackPaths(
      { ...segment, bottom: 1, via: 2, to: 1 },
      scale,
      3,
    );
    expect(run).toBe("");
    expect(bends).toHaveLength(1);
    expect(bends[0]).toMatch(/^M10 23L.*L30 69$/);
  });
  it("ends at the edge of the map when the parent is not loaded", () => {
    expect(
      trackPaths({ ...segment, via: 0, to: 0, open: true, bottom: 3 }, scale, 3)
        .run,
    ).toBe("M10 23V138");
  });
});

describe("helpers", () => {
  it("tells time in words", () => {
    const now = Date.parse("2026-12-24T12:00:00Z");
    expect(ago("2026-12-24T11:59:50Z", now)).toBe("just now");
    expect(ago("2026-12-24T13:00:00Z", now)).toBe("just now");
    expect(ago("2026-12-24T09:00:00Z", now)).toBe("3 hours ago");
    expect(ago("2026-12-23T11:00:00Z", now)).toBe("yesterday");
    expect(ago("2026-12-03T12:00:00Z", now)).toBe("3 weeks ago");
    expect(ago("2023-12-01T12:00:00Z", now)).toBe("3 years ago");
    expect(ago("nonsense", now)).toBe("");
  });
  it("only trusts GitHub links", () => {
    expect(isGitHub("https://github.com/a/b")).toBe(true);
    for (const url of [
      "http://github.com/a",
      "https://github.com.evil.io/",
      "javascript:1",
      "",
    ])
      expect(isGitHub(url)).toBe(false);
  });
  it("knows which commits are on origin", () => {
    const set = published(history("b: a @main", "a: z @origin/main", "z:"));
    expect([...set].sort()).toEqual(["a", "z"]);
  });
  it("splits a patch by file and leaves out what is missing", () => {
    const file = (path: string): CommitFile => ({
      path,
      old_path: "",
      status: "modified",
      added: 1,
      removed: 0,
    });
    const a = "diff --git a/a.ts b/a.ts\n@@ -1 +1 @@\n+diff --git a/x b/c.ts\n";
    const b = "diff --git a/old b/b é.ts\nrename\n";
    expect(
      splitPatch(a + b, [
        file("a.ts"),
        file(".env"),
        file("b é.ts"),
        file("c.ts"),
      ]),
    ).toEqual([a, "", b, ""]);
    expect(splitPatch("", [file("a.ts")])).toEqual([""]);
  });
});

describe("Repository page", () => {
  const projects: Entry[] = [
    { id: "shop", name: "Shop", workspace: "C:/shop" },
    { id: "blog", name: "Blog", workspace: "C:/blog" },
    { id: "idea", name: "Idea", workspace: "" },
  ];
  const run = { id: "r1", objective: "Fix the login" };
  const issue = {
    number: 4,
    title: "<img src=x onerror=alert(1)>",
    body: "Broken",
    url: "https://github.com/acme/shop/issues/4",
    labels: ["bug"],
  };
  const pull: Pull = {
    number: 9,
    title: "Fix login",
    url: "https://evil.example/9",
    branch: "fix/login",
    base: "main",
    draft: true,
    fork: false,
    author: "mona",
    review: "approved",
    checks: "passed",
    updated: "2026-12-24T10:00:00Z",
  };
  let graph: GitGraph;
  let routes: Record<string, unknown>;
  const onStart = vi.fn();
  const onOpenRun = vi.fn();
  const fetchMock = vi.fn<typeof fetch>();
  const called = () =>
    fetchMock.mock.calls.map(([url, init]) => `${init?.method} ${String(url)}`);

  function detail(commit: GitCommit): CommitDetail {
    return {
      ...commit,
      body: "Why it changed",
      files: [
        {
          path: "a.ts",
          old_path: "",
          status: "modified",
          added: 2,
          removed: 1,
        },
        {
          path: ".env",
          old_path: "",
          status: "added",
          added: 1,
          removed: 0,
          hidden: true,
        },
        {
          path: "x.png",
          old_path: "",
          status: "added",
          added: null,
          removed: null,
        },
      ],
      patch: "diff --git a/a.ts b/a.ts\n@@ -1 +1 @@\n-old\n+new\n",
      truncated: false,
      note: "",
    };
  }

  beforeEach(() => {
    resetDesktopConfigForTest();
    onStart.mockReset();
    onOpenRun.mockReset();
    const commits = history(
      "m1: m2 f1 @main @HEAD @origin/main",
      "f1: m2 @fix/login",
      ...Array.from({ length: 98 }, (_, i) => `m${i + 2}: m${i + 3}`),
    );
    commits[1].refs[0].run = run;
    graph = {
      available: true,
      reason: "",
      head: { branch: "main", sha: "m1" },
      default_branch: "main",
      dirty: 2,
      shallow: false,
      repository: "acme/shop",
      web_url: "https://github.com/acme/shop",
      commits,
      more: true,
    };
    routes = {
      "/git": () => graph,
      "/git/fetch": () => graph,
      "/pulls": { available: true, reason: "", pulls: [pull] },
      "/issues": { available: true, reason: "", issues: [issue] },
    };
    fetchMock.mockReset();
    fetchMock.mockImplementation(async (input) => {
      const path = String(input)
        .replace(/^\/api\/projects\/\w+/, "")
        .split("?")[0];
      const sha = /^\/git\/commits\/(\w+)$/.exec(path)?.[1];
      let data = sha
        ? detail(graph.commits.find((c) => c.sha === sha)!)
        : routes[path];
      if (typeof data === "function") data = data();
      if (data instanceof Error)
        return new Response(JSON.stringify({ detail: data.message }), {
          status: 409,
        });
      return new Response(JSON.stringify(data), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  const show = (list = projects) =>
    render(
      <Repository
        projects={list}
        onStartFromIssue={onStart}
        onOpenRun={onOpenRun}
      />,
    );
  const row = (name: RegExp) => screen.getByRole("button", { name });

  it("shows the history as a list with only the visible rows on the page", async () => {
    show();
    const list = await screen.findByRole("list", { name: /Commits/ });
    const items = within(list).getAllByRole("listitem");
    expect(items.length).toBeLessThan(40);
    expect(items[0]).toHaveAttribute("aria-setsize", "100");
    expect(items[0]).toHaveTextContent("Subject m1");
    expect(items[0]).toHaveTextContent("You are here");
    expect(items[0]).toHaveTextContent("main + origin");
    expect(screen.getByTestId("here")).toBeInTheDocument();
    expect(document.querySelector(".repo-state")).toHaveTextContent(
      "On main, 2 uncommitted files",
    );
    expect(screen.queryByRole("option", { name: "Idea" })).toBeNull();
  });

  it("moves with the arrow keys, also to rows that were not drawn yet", async () => {
    show();
    await screen.findByRole("list", { name: /Commits/ });
    const first = row(/Subject m1 /);
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(row(/Subject f1/)).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(row(/Subject m99/)).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(row(/Subject m99/)).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(row(/Subject m1 /)).toHaveFocus();
    expect(row(/Subject f1/)).toHaveAttribute("tabindex", "-1");
  });

  it("opens the details of a commit and returns to its row", async () => {
    show();
    await screen.findByRole("list", { name: /Commits/ });
    fireEvent.click(row(/Subject m1 /));
    const panel = await screen.findByRole("region", { name: "Commit details" });
    expect(
      await within(panel).findByText("Why it changed"),
    ).toBeInTheDocument();
    expect(within(panel).getByRole("heading")).toHaveFocus();
    expect(within(panel).getByLabelText("2 lines added")).toHaveTextContent(
      "+2",
    );
    expect(within(panel).getByText("binary")).toBeInTheDocument();
    expect(within(panel).getByText("+new")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /GitHub/ })).toHaveAttribute(
      "href",
      "https://github.com/acme/shop/commit/m1",
    );
    // Following a parent moves the map as well.
    fireEvent.click(within(panel).getByRole("button", { name: "f1" }));
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Subject f1" }),
      ).toBeInTheDocument(),
    );
    fireEvent.keyDown(screen.getByRole("heading", { name: "Subject f1" }), {
      key: "Escape",
    });
    expect(screen.queryByRole("region", { name: "Commit details" })).toBeNull();
    expect(row(/Subject f1/)).toHaveFocus();
  });

  it("links a commit to GitHub only when it is there", async () => {
    graph.commits[0].refs = [{ name: "main", kind: "branch" }];
    show();
    await screen.findByRole("list", { name: /Commits/ });
    fireEvent.click(row(/Subject m1 /));
    const panel = screen.getByRole("region", { name: "Commit details" });
    await within(panel).findByText("Why it changed");
    expect(within(panel).queryByRole("link")).toBeNull();
  });

  it("opens the run behind a branch", async () => {
    show();
    await screen.findByRole("list", { name: /Commits/ });
    fireEvent.click(screen.getByRole("button", { name: "Open run" }));
    expect(onOpenRun).toHaveBeenCalledWith("r1");
  });

  it("shows pull requests and issues as plain text", async () => {
    show();
    expect(await screen.findByText("#9 Fix login")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Fix login/ })).toBeNull();
    expect(screen.getByText("Checks passed")).toBeInTheDocument();
    expect(screen.getByText("Approved")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show on map" }));
    expect(row(/Subject f1/)).toHaveFocus();
    fireEvent.click(screen.getByRole("tab", { name: "Issues (1)" }));
    expect(screen.getByRole("link", { name: /onerror/ })).toHaveAttribute(
      "href",
      issue.url,
    );
    expect(document.querySelector("img")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(onStart).toHaveBeenCalledWith(issue, "shop");
  });

  it("never shows an unknown state as passed", async () => {
    routes["/pulls"] = {
      available: true,
      reason: "",
      pulls: [
        { ...pull, checks: "unknown", review: "none" },
        { ...pull, number: 10, checks: "brand-new", review: "brand-new" },
      ],
    };
    show();
    expect(await screen.findAllByText("Checks unclear")).toHaveLength(2);
    expect(screen.getByText("Review unclear")).toBeInTheDocument();
    expect(screen.queryByText("Checks passed")).toBeNull();
    expect(screen.queryByText("Approved")).toBeNull();
  });

  it("works without GitHub", async () => {
    graph.repository = graph.web_url = "";
    const reason = "This project has no GitHub remote named origin.";
    routes["/pulls"] = { available: false, reason, pulls: [] };
    routes["/issues"] = new Error("The issues are gone.");
    show();
    expect(
      await screen.findByRole("list", { name: /Commits/ }),
    ).toBeInTheDocument();
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Fetch from GitHub" }),
    ).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Issues" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The issues are gone.",
    );
  });

  it("fetches when asked and explains a failure", async () => {
    show();
    const button = await screen.findByRole("button", {
      name: "Fetch from GitHub",
    });
    expect(called().some((c) => c.startsWith("POST"))).toBe(false);
    fireEvent.click(button);
    await waitFor(() =>
      expect(called().filter((c) => c.endsWith("/pulls"))).toHaveLength(2),
    );
    const post = fetchMock.mock.calls.find(
      ([, init]) => init?.method === "POST",
    )!;
    expect(String(post[0])).toBe("/api/projects/shop/git/fetch?limit=200");
    expect(post[1]?.body).toBe('{"approved":true}');
    routes["/git/fetch"] = new Error("The network is down.");
    fireEvent.click(
      await screen.findByRole("button", { name: "Fetch from GitHub" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The network is down.",
    );
    expect(screen.getByRole("list", { name: /Commits/ })).toBeInTheDocument();
  });

  it("loads older commits up to the limit", async () => {
    show();
    const older = () =>
      screen.findByRole("button", { name: "Show older commits" });
    fireEvent.click(await older());
    await waitFor(() => expect(called().join()).toContain("limit=400"));
    fireEvent.click(await older());
    await waitFor(() => expect(called().join()).toContain("limit=500"));
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Show older commits" }),
      ).toBeNull(),
    );
  });

  it("switches project and explains an unusable one", async () => {
    show();
    await screen.findByRole("list", { name: /Commits/ });
    graph = {
      ...graph,
      available: false,
      reason: "This project is not a Git repository.",
      commits: [],
    };
    fireEvent.change(screen.getByLabelText("Project"), {
      target: { value: "blog" },
    });
    expect(await screen.findByText(/not a Git repository/)).toBeInTheDocument();
    expect(called()).toContain("GET /api/projects/blog/git?limit=200");
    expect(screen.queryByRole("list", { name: /Commits/ })).toBeNull();
  });

  it("asks for a project first", () => {
    show([projects[2]]);
    expect(screen.getByText(/Add a project/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
