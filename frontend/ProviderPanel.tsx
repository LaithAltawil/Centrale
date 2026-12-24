import { useState } from "react";
import {
  Download,
  RefreshCw,
  ExternalLink,
  KeyRound,
  Terminal,
  CheckCircle2,
} from "lucide-react";
import type { Provider } from "./registry";
import { confirmDialog } from "./desktop";

export const providerName = (id: string) =>
  (
    ({
      codex: "Codex",
      agy: "Antigravity",
      deepcode: "Deep Code",
      claude: "Claude Code",
    }) as Record<string, string>
  )[id] ?? id;
const sources: Record<string, string> = {
  codex: "https://developers.openai.com/codex/cli/",
  agy: "https://antigravity.google/docs/cli/getting-started/",
  deepcode: "https://www.deepcodeplus.com/docs/getting-started",
  claude: "https://code.claude.com/docs/en/setup",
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
              <span className={"pill " + (p.available ? "available" : "")}>
                {p.available
                  ? "Ready"
                  : p.id === "deepcode" || p.id === "claude"
                    ? "Manual only"
                    : "Setup required"}
              </span>
              {p.available && <small>{p.auth}</small>}
            </div>
            <p>{p.details}</p>
            {p.capabilities && (
              <div className="flex gap-1.5 flex-wrap" data-testid={`provider-caps-${p.id}`}>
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
                <summary>{p.models.length} models</summary>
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
                <span className="inline-flex items-center gap-1 text-sm text-emerald-700">
                  <CheckCircle2 />
                  Installed
                </span>
              )}
              {p.id !== "claude" && p.managed && (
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
                className="inline-flex items-center gap-1 ml-auto text-sm text-indigo-700"
              >
                Guide
                <ExternalLink />
              </a>
            </div>
          </article>
        ))}
      </div>
      <small>
        Local setup supports Windows and Linux x64. Codex and Deep Code use
        Node.js and npm. Deep Code runs interactively in its own terminal. No
        credentials are entered in Centrale.
      </small>
    </>
  );
}
