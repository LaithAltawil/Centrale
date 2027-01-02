import { expect, it } from "vitest";
import type { TraceEvent } from "../src/api/types";
import { liveOutput } from "../src/features/chat/live";

const delta = (seq: number, text: string) =>
  ({
    seq,
    task_id: "t",
    kind: "message",
    body: { text, data: { event: "delta" } },
  }) as unknown as TraceEvent;

it("hides links into the private copy, even half-written ones", () => {
  const parts = [
    "See [a.py](file:///C:/tmp/x/a.py#L2) and ",
    "[b.py](file:///C:/t",
  ];
  expect(
    liveOutput(
      parts.map((t, i) => delta(i, t)),
      "t",
    ).text,
  ).toBe("See a.py and b.py");
});
