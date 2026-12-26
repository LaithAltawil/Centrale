import { Check } from "lucide-react";
import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";

/** Setup steps, shown until the first run exists. */
export default function FirstRun({
  state,
  navigate,
  startSample,
}: {
  state: AppState;
  navigate: (page: Page) => void;
  startSample?: () => void;
}) {
  const connected = state.providers.some((p) => p.available);
  const hasProject = state.projects.length > 0;
  const title = (text: string, done: boolean) => (
    <strong className={done ? "done flex items-center gap-2" : ""}>
      {done && <Check aria-label="Done:" />}
      {text}
    </strong>
  );
  return (
    <article className="first-run" data-testid="first-run">
      <h2>Set up Centrale</h2>
      <ol>
        <li>
          {title("Connect a coding tool", connected)}
          <p>
            Centrale runs tools such as Codex and Antigravity that are signed in
            on this computer.
          </p>
          {!connected && (
            <button
              type="button"
              className="primary"
              onClick={() => navigate("providers")}
            >
              Open providers
            </button>
          )}
        </li>
        <li>
          {title("Add a project", hasProject)}
          <p>Point to a Git repository and save the rules your team follows.</p>
          {!hasProject && (
            <button type="button" onClick={() => navigate("projects")}>
              Add project
            </button>
          )}
        </li>
        <li>
          {title("Try a read-only review", false)}
          <p>The team reads your code and reports back. No files change.</p>
          {connected && startSample && (
            <button type="button" onClick={startSample}>
              Use the review example
            </button>
          )}
        </li>
      </ol>
      <small className="block mt-4">
        Centrale is independent and not affiliated with any provider. You are
        responsible for your accounts, charges and following the provider’s
        terms. Review all output.
      </small>
    </article>
  );
}
