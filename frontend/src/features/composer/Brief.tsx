import type { Preview } from "../../api/types";
import { providerName } from "../providers/names";

const COMPANIES: Record<string, string> = {
  codex: "OpenAI",
  claude: "Anthropic",
  agy: "Google",
  deepcode: "DeepSeek",
};

/** Who receives the brief, said by company and tool. */
function receivers(tasks: Preview["tasks"]) {
  const names = tasks.map((t) => {
    const company =
      COMPANIES[t.provider] ??
      (t.model.includes("/")
        ? t.model.split("/")[0]
        : "the company behind the chosen model");
    return `${company} (${providerName(t.provider)})`;
  });
  return [...new Set(names)].join(", ");
}

export default function Brief({ preview }: { preview: Preview }) {
  if (!preview.brief) return null;
  return (
    <div className="plan-brief">
      <details>
        <summary>
          Shared brief, the same for every step (
          {preview.brief.length.toLocaleString()} characters)
        </summary>
        <pre>{preview.brief}</pre>
      </details>
      <small>Sent to tools from: {receivers(preview.tasks)}.</small>
    </div>
  );
}
