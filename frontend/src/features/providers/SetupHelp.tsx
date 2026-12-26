import type { Provider } from "../../api/types";

/** Key instructions for the tools that need one. */
export default function SetupHelp({ provider: p }: { provider: Provider }) {
  if (p.available) return null;
  if (p.id === "claude")
    return (
      <details data-testid="claude-setup">
        <summary>How to set up Claude Code</summary>
        <ol className="setup-steps">
          {!p.installed && <li>Install Claude Code using the guide below.</li>}
          <li>
            Create an API key in the Claude Console. API use is billed
            separately from Claude subscriptions.
          </li>
          <li>
            Save it as an environment variable named{" "}
            <code>ANTHROPIC_API_KEY</code>, then restart Centrale.
          </li>
        </ol>
      </details>
    );
  if (p.id === "opencode")
    return (
      <details data-testid="opencode-setup">
        <summary>How to set up OpenCode</summary>
        <ol className="setup-steps">
          <li>
            Create an API key with Anthropic, OpenAI, Google, DeepSeek or
            OpenRouter.
          </li>
          <li>
            Save it as an environment variable: <code>ANTHROPIC_API_KEY</code>,{" "}
            <code>OPENAI_API_KEY</code>, <code>GEMINI_API_KEY</code>,{" "}
            <code>DEEPSEEK_API_KEY</code> or <code>OPENROUTER_API_KEY</code>.
            Then restart Centrale.
          </li>
        </ol>
        <p>
          Logins and settings saved in OpenCode are not used here, and neither
          are its free models.
        </p>
      </details>
    );
  return null;
}
