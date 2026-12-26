import { useState } from "react";
import {
  Download,
  RefreshCw,
  ExternalLink,
  KeyRound,
  Terminal,
  CheckCircle2,
} from "lucide-react";
import { confirmDialog } from "../../api/desktop";
import type { Provider } from "../../api/types";
import StatusBadge from "../../ui/StatusBadge";
import { providerName } from "./names";

const sources: Record<string, string> = {
  codex: "https://developers.openai.com/codex/cli/",
  agy: "https://antigravity.google/docs/cli/getting-started/",
  deepcode: "https://www.deepcodeplus.com/docs/getting-started",
  claude: "https://code.claude.com/docs/en/setup",
  opencode: "https://opencode.ai/docs/providers",
};
export default function ProviderPanel({
  providers,
  busy,
  post,
}: {
  providers: Provider[];
  busy: boolean;
  post: (url: string, body?: unknown) => Promise<void>;
}) {
  const [active, setActive] = useState("");
  async function action(id: string, kind: string) {
    const message =
      kind === "install"
        ? "Download the official " +
          providerName(id) +
          " CLI into Centrale’s local app folder? This can use several hundred MB. Your global installation stays unchanged."
        : "Open the official " +
          providerName(id) +
          " terminal? Enter credentials only in the provider’s own interface. Check providers after you finish.";
    if (!(await confirmDialog(message, providerName(id)))) return;
    setActive(id);
    try {
      await post("providers/" + id + "/" + kind, { approved: true });
    } finally {
      setActive("");
    }
  }
  return (
    <>
      <div className="flex flex-wrap gap-3 items-center justify-between">
        <p>Manage local tools and sign in through each provider.</p>
        <button disabled={busy} onClick={() => post("refresh")}>
          <RefreshCw />
          Check providers
        </button>
      </div>
      <div className="provider-grid">
        {providers.map((p) => (
          <article key={p.id} className="provider-card">
            <div className="flex gap-3 items-center">
              <div className="provider-icon">
                <Terminal />
              </div>
              <div>
                <h2>{providerName(p.id)}</h2>
                <small>
                  {p.managed
                    ? "Managed by Centrale"
                    : p.installed
                      ? "System installation"
                      : "Not installed"}
                </small>
              </div>
            </div>
            <div className="flex gap-2 flex-wrap items-center">
              <StatusBadge status={p.available ? "available" : "setup"}>
                {p.available
                  ? "Ready"
                  : p.id === "deepcode"
                    ? "Manual only"
                    : p.policy_blocked
                      ? "API key needed"
                      : "Setup required"}
              </StatusBadge>
              {p.available && <small>{p.auth}</small>}
            </div>
            <p>{p.details}</p>
            {p.id === "claude" && !p.available && (
              <details data-testid="claude-setup">
                <summary>How to set up Claude Code</summary>
                <ol className="setup-steps">
                  {!p.installed && (
                    <li>Install Claude Code using the guide below.</li>
                  )}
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
            )}
            {p.id === "opencode" && !p.available && (
              <details data-testid="opencode-setup">
                <summary>How to set up OpenCode</summary>
                <ol className="setup-steps">
                  <li>
                    Create an API key with Anthropic, OpenAI, Google, DeepSeek
                    or OpenRouter.
                  </li>
                  <li>
                    Save it as an environment variable:{" "}
                    <code>ANTHROPIC_API_KEY</code>, <code>OPENAI_API_KEY</code>,{" "}
                    <code>GEMINI_API_KEY</code>, <code>DEEPSEEK_API_KEY</code>{" "}
                    or <code>OPENROUTER_API_KEY</code>. Then restart Centrale.
                  </li>
                </ol>
                <p>
                  Logins and settings saved in OpenCode are not used here, and
                  neither are its free models.
                </p>
              </details>
            )}
            {p.capabilities && (
              <div
                className="flex gap-1.5 flex-wrap"
                data-testid={`provider-caps-${p.id}`}
              >
                {p.capabilities.read_only && (
                  <span className="pill">Read-only</span>
                )}
                {p.capabilities.workspace_write && (
                  <span className="pill">Write</span>
                )}
                {p.capabilities.streaming && (
                  <span className="pill">Streaming</span>
                )}
                {p.capabilities.measured_usage && (
                  <span className="pill">Measured usage</span>
                )}
              </div>
            )}
            {p.models.length > 0 && (
              <details>
                <summary>
                  {p.models.length} {p.models.length === 1 ? "model" : "models"}
                </summary>
                <div className="flex gap-2 flex-wrap mt-3">
                  {p.models.map((m) => (
                    <span key={m} className="pill">
                      {m}
                    </span>
                  ))}
                </div>
              </details>
            )}
            <div className="flex gap-2 flex-wrap items-center mt-auto">
              {p.id !== "claude" && !p.managed && (
                <button disabled={busy} onClick={() => action(p.id, "install")}>
                  <Download />
                  {active === p.id ? "Setting up…" : "Install locally"}
                </button>
              )}
              {p.managed && (
                <span className="inline-flex items-center gap-1 text-sm ready-text">
                  <CheckCircle2 />
                  Installed
                </span>
              )}
              {p.can_login && p.managed && (
                <button disabled={busy} onClick={() => action(p.id, "login")}>
                  <KeyRound />
                  {p.id === "deepcode" ? "Set up Plus" : "Sign in"}
                </button>
              )}
              {p.id === "deepcode" && p.managed && (
                <button disabled={busy} onClick={() => action(p.id, "open")}>
                  <Terminal />
                  Open CLI
                </button>
              )}
              <a
                href={sources[p.id]}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 ml-auto text-sm underline"
              >
                Guide
                <ExternalLink />
              </a>
            </div>
          </article>
        ))}
      </div>
      <small>
        Local setup supports Windows and Linux x64. Codex, Deep Code and
        OpenCode use Node.js and npm. Deep Code runs interactively in its own
        terminal. No credentials are entered in Centrale. Centrale is not
        affiliated with these providers. You are responsible for your accounts
        and for following each provider’s terms.
      </small>
    </>
  );
}
