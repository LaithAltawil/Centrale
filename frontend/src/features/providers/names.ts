export const providerName = (id: string) =>
  (
    ({
      codex: "Codex",
      agy: "Antigravity",
      deepcode: "Deep Code",
      claude: "Claude Code",
    }) as Record<string, string>
  )[id] ?? id;
