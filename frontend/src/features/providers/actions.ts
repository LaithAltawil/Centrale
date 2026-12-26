import { confirmDialog } from "../../api/desktop";
import { providerName } from "./names";

export const guides: Record<string, string> = {
  codex: "https://developers.openai.com/codex/cli/",
  agy: "https://antigravity.google/docs/cli/getting-started/",
  deepcode: "https://www.deepcodeplus.com/docs/getting-started",
  claude: "https://code.claude.com/docs/en/setup",
  opencode: "https://opencode.ai/docs/providers",
};

/** Asks before a tool is downloaded or its own sign-in window is opened. */
export function confirmAction(id: string, kind: string) {
  const name = providerName(id);
  return confirmDialog(
    kind === "install"
      ? `Download the official ${name} CLI into Centrale’s local app folder? This can use several hundred MB. Your global installation stays unchanged.`
      : `Open the official ${name} terminal? Enter credentials only in the provider’s own interface. Check providers after you finish.`,
    name,
  );
}
