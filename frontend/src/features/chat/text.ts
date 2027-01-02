export type Block = { code: boolean; text: string };

/** Splits out fenced code blocks. An open fence runs to the end, as while streaming. */
export function blocks(text: string): Block[] {
  const out: Block[] = [];
  let lines: string[] = [];
  let fence = "";
  function flush(code: boolean) {
    const body = lines.join("\n");
    const kept = code ? body : body.replace(/^\n+|\n+$/g, "");
    if (code || kept) out.push({ code, text: kept });
    lines = [];
  }
  for (const line of text.split(/\r?\n/)) {
    const mark = /^\s*(`{3,}|~{3,})/.exec(line)?.[1];
    if (!fence && mark) {
      flush(false);
      fence = mark;
    } else if (fence && mark?.startsWith(fence) && line.trim() === mark) {
      flush(true);
      fence = "";
    } else lines.push(line);
  }
  flush(!!fence);
  return out;
}
