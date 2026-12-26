export function splitCommandLine(line: string): string[] {
  const args: string[] = [];
  let current = "";
  let quote: "'" | '"' | null = null;
  let escaping = false;

  for (const ch of line) {
    if (escaping) {
      // Only quotes, spaces and backslashes are escaped, so Windows paths
      // such as tests\unit stay as typed.
      if (!/[\s"'\\]/.test(ch)) current += "\\";
      current += ch;
      escaping = false;
      continue;
    }
    if (ch === "\\" && quote !== "'") {
      escaping = true;
      continue;
    }
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      continue;
    }
    if (/\s/.test(ch)) {
      if (current) {
        args.push(current);
        current = "";
      }
      continue;
    }
    current += ch;
  }
  if (escaping) current += "\\";
  if (current) args.push(current);
  return args;
}

/** True when a line opens a quote and never closes it. */
export const hasOpenQuote = (line: string) =>
  /["']/.test(line.replace(/\\.|"(?:\\.|[^"\\])*"|'[^']*'/g, ""));

export function formatCommands(cmds: string[][]): string {
  return cmds
    .map((argv) =>
      argv
        .map((arg) =>
          /[\s'"]|\\\\|\\$/.test(arg)
            ? `"${arg.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`
            : arg,
        )
        .join(" "),
    )
    .join("\n");
}

export function parseCommands(raw: string): string[][] {
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map(splitCommandLine)
    .filter((argv) => argv.length > 0);
}
