import { useState, type KeyboardEvent } from "react";
import type { LineComment } from "../../api/types";

type Line = { text: string; cls: string; file?: string; line?: number };

/** Classifies each patch line and numbers the ones present in the new file. */
function parsePatch(patch: string): Line[] {
  let file = "",
    next = 0,
    oldLeft = 0,
    newLeft = 0;
  return patch.split(/\r?\n/).map((text) => {
    if (oldLeft > 0 || newLeft > 0) {
      if (text.startsWith("\\")) return { text, cls: "diff-meta" };
      if (text.startsWith("-")) {
        oldLeft--;
        return { text, cls: "diff-del" };
      }
      if (!text.startsWith("+")) oldLeft--;
      newLeft--;
      const cls = text.startsWith("+") ? "diff-add" : "";
      return { text, cls, file, line: next++ };
    }
    const hunk = /^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(text);
    if (hunk) {
      oldLeft = Number(hunk[1] ?? 1);
      next = Number(hunk[2]);
      newLeft = Number(hunk[3] ?? 1);
      return { text, cls: "diff-hunk" };
    }
    if (text.startsWith("+++ "))
      file = text.slice(4).replace(/\t.*$/, "").replace(/^b\//, "");
    const meta = text.startsWith("+++") || text.startsWith("---");
    return { text, cls: meta ? "diff-meta" : "" };
  });
}

export default function DiffView({
  patch,
  files,
  comments,
  onComments,
}: {
  patch: string;
  files: string[];
  comments: LineComment[];
  /** Omit to show the diff without comments. */
  onComments?: (next: LineComment[]) => void;
}) {
  const lines = parsePatch(patch);
  const open = (l: Line) =>
    !!onComments && l.line !== undefined && files.includes(l.file!);
  const first = lines.findIndex(open);
  const [active, setActive] = useState(-1);
  const [editing, edit] = useState<{ at: number; text: string }>();
  const same = (c: LineComment, l: Line) =>
    c.file === l.file && c.line === l.line;

  function start(at: number) {
    const found = comments.find((c) => same(c, lines[at]));
    edit({ at, text: found?.text ?? "" });
  }
  function onKeyDown(event: KeyboardEvent<HTMLDivElement>, at: number) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      start(at);
      return;
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    let to = at + step;
    while (lines[to] && !open(lines[to])) to += step;
    if (!lines[to]) return;
    setActive(to);
    event.currentTarget
      .closest("pre")
      ?.querySelector<HTMLElement>(`[data-row="${to}"]`)
      ?.focus();
  }
  function save(l: Line, text: string) {
    const rest = comments.filter((c) => !same(c, l));
    onComments?.(
      text.trim()
        ? [...rest, { file: l.file!, line: l.line!, text: text.trim() }]
        : rest,
    );
    edit(undefined);
  }

  return (
    <pre className="diff-view" data-testid="diff-view">
      {lines.map((l, i) => {
        const can = open(l);
        const note = can && comments.find((c) => same(c, l));
        return (
          <div key={i}>
            <div
              className={l.cls ? "diff-line " + l.cls : "diff-line"}
              data-row={i}
              role={can ? "button" : undefined}
              tabIndex={
                can ? (i === (active < 0 ? first : active) ? 0 : -1) : undefined
              }
              aria-label={
                can
                  ? `Comment on ${l.file} line ${l.line}: ${l.text.slice(1)}`
                  : undefined
              }
              onClick={
                can
                  ? () => {
                      setActive(i);
                      start(i);
                    }
                  : undefined
              }
              onKeyDown={can ? (e) => onKeyDown(e, i) : undefined}
            >
              {l.text || " "}
            </div>
            {can && editing?.at === i ? (
              <div className="diff-comment">
                <textarea
                  autoFocus
                  rows={2}
                  maxLength={2000}
                  aria-label={`Comment for line ${l.line}`}
                  value={editing.text}
                  onChange={(e) => edit({ at: i, text: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") edit(undefined);
                  }}
                />
                <button
                  type="button"
                  disabled={
                    !editing.text.trim() || (!note && comments.length >= 50)
                  }
                  onClick={() => save(l, editing.text)}
                >
                  Save comment
                </button>
                <button type="button" onClick={() => edit(undefined)}>
                  Cancel
                </button>
                {!note && comments.length >= 50 && (
                  <small>You can send at most 50 comments.</small>
                )}
              </div>
            ) : (
              note && (
                <div className="diff-comment">
                  <span>{note.text}</span>
                  <button type="button" onClick={() => start(i)}>
                    Edit comment
                  </button>
                  <button type="button" onClick={() => save(l, "")}>
                    Remove comment
                  </button>
                </div>
              )
            )}
          </div>
        );
      })}
    </pre>
  );
}
