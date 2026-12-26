import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";

/**
 * Posts an export or pull request. The server blocks possible secrets and
 * failed checks; each needs its own explicit yes. Returns undefined on a no.
 */
export async function postGuarded<T>(
  url: string,
  body: Record<string, unknown>,
  question: string,
): Promise<{ result: T } | undefined> {
  let sent = body;
  for (;;) {
    try {
      return { result: await api<T>(url, "POST", sent) };
    } catch (e) {
      const detail = String(e);
      if (
        detail.includes("Export blocked: possible secrets") &&
        !sent.allow_secrets
      ) {
        const names = /possible secrets in (.+?)\. Review/.exec(detail)?.[1];
        const yes = await confirmDialog(
          `These changes may contain secrets${names ? ` in ${names}` : ""}. ${question} anyway?`,
          "Possible secrets",
        );
        if (!yes) return;
        sent = { ...sent, allow_secrets: true };
      } else if (
        detail.includes("Export blocked: checks failed") &&
        !sent.allow_failed
      ) {
        const problem = detail.slice(detail.indexOf("checks failed"));
        const yes = await confirmDialog(
          `This work did not pass: ${problem.replace(/\.$/, "")}. ${question} anyway?`,
          "Checks failed",
        );
        if (!yes) return;
        sent = { ...sent, allow_failed: true };
      } else throw e;
    }
  }
}
