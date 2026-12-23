import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";
import type { Run } from "./main";
export default function Usage({ runs }: { runs: Run[] }) {
  const tasks = runs.flatMap((r) => r.tasks);
  const rows = Array.from(new Set(tasks.map((t) => t.provider))).map(
    (provider) => {
      const group = tasks.filter((t) => t.provider === provider);
      return {
        provider,
        tokens: group.reduce((a, t) => a + (t.tokens ?? 0), 0),
        tasks: group.length,
        sources: [...new Set(group.map((t) => t.source || "unreported"))].join(
          ", ",
        ),
      };
    },
  );
  return (
    <article>
      <h2>Tokens by provider</h2>
      <p>
        {runs.length} sessions · {tasks.length} tasks ·{" "}
        {tasks.filter((t) => t.tokens == null).length} missing token counts
      </p>
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={rows}>
          <XAxis dataKey="provider" />
          <YAxis />
          <Tooltip />
          <Bar dataKey="tokens" fill="#515bea" radius={6} />
        </BarChart>
      </ResponsiveContainer>
      {rows.map((r) => (
        <p key={r.provider}>
          {r.provider} · {r.tasks} tasks · {r.tokens.toLocaleString()} tokens ·{" "}
          {r.sources}
        </p>
      ))}
    </article>
  );
}
