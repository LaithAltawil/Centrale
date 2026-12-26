import { useState } from "react";
import { KeyRound } from "lucide-react";
import { api } from "../../api/client";
import type { Provider } from "../../api/types";

/** Opens the Windows dialog, so that nobody has to search for it. */
function KeySettings() {
  const [error, setError] = useState("");
  if (!navigator.userAgent.includes("Windows")) return null;
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setError("");
          api("setup/environment", "POST").catch((e: Error) =>
            setError(e.message),
          );
        }}
      >
        <KeyRound /> Open Windows key settings
      </button>
      {error && <p role="alert">{error}</p>}
    </>
  );
}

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
            <code>ANTHROPIC_API_KEY</code>. Then quit Centrale from its tray
            icon and open it again.
          </li>
        </ol>
        <KeySettings />
      </details>
    );
  if (p.id === "opencode")
    return (
      <details data-testid="opencode-setup" open={p.installed}>
        <summary>
          {p.installed ? "Last step: add an API key" : "How to set up OpenCode"}
        </summary>
        <ol className="setup-steps">
          <li>
            Create an API key with Anthropic, OpenAI, Google, DeepSeek or
            OpenRouter.
          </li>
          <li>
            Save it as an environment variable: <code>ANTHROPIC_API_KEY</code>,{" "}
            <code>OPENAI_API_KEY</code>, <code>GEMINI_API_KEY</code>,{" "}
            <code>DEEPSEEK_API_KEY</code> or <code>OPENROUTER_API_KEY</code>.
            Then quit Centrale from its tray icon and open it again.
          </li>
        </ol>
        <KeySettings />
        <p>
          Logins and settings saved in OpenCode are not used here, and neither
          are its free models.
        </p>
      </details>
    );
  return null;
}
