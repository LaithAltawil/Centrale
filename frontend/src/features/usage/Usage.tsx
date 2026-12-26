import { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from "recharts";
import "./usage.css";
import { api } from "../../api/client";
import type { Entry, Provider, UsageSummary } from "../../api/types";
import { QuotaPanel } from "../quota/QuotaPanel";
import { providerName } from "../providers/names";
import { EmptyState, ErrorState } from "../../ui/States";

export type UsageProps = {
  projects?: Entry[];
  providers?: Provider[];
};

const compact = new Intl.NumberFormat(undefined, {
  notation: "compact",
  maximumFractionDigits: 1,
});

const dayLabel = (day: string) => {
  const date = new Date(day + "T00:00:00");
  return Number.isNaN(date.getTime())
    ? day
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
};

/** Share of measured input read from cache. Silence is not zero. */
function fromCache(row: UsageSummary["by_provider"][number]) {
  const cached = row.measured_cached_tokens;
  const base = row.measured_cache_base_tokens;
  if (cached == null || !base) return "Not reported";
  const share = Math.round((cached / base) * 100);
  return `${Math.min(share, 100)}%`;
}

/** Measured and estimated stand side by side and are never stacked or added. */
function TokenChart({
  label,
  data,
  x,
  format,
}: {
  label: string;
  data: object[];
  x: string;
  format: (value: string) => string;
}) {
  const tick = { fill: "var(--muted)", fontSize: 12 };
  return (
    <div role="img" aria-label={label + ". The table has the same numbers."}>
      <ResponsiveContainer width="100%" height={250}>
        <BarChart data={data} barGap={2}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis
            dataKey={x}
            tickFormatter={format}
            tick={tick}
            tickLine={false}
            axisLine={{ stroke: "var(--line)" }}
          />
          <YAxis
            width={48}
            tick={tick}
            tickLine={false}
            axisLine={false}
            tickFormatter={(v: number) => compact.format(v)}
          />
          <Tooltip
            cursor={{ fill: "var(--accent-soft)", opacity: 0.5 }}
            content={({ active, payload, label: at }) =>
              active && payload?.length ? (
                <div className="chart-tip">
                  <strong>{format(String(at))}</strong>
                  {payload.map((entry) => (
                    <div key={String(entry.dataKey)}>
                      <i style={{ background: entry.color }} />
                      {entry.name}
                      <b>{Number(entry.value).toLocaleString()}</b>
                    </div>
                  ))}
                </div>
              ) : null
            }
          />
          <Legend
            iconType="square"
            iconSize={10}
            itemSorter={null}
            formatter={(name) => <span className="chart-key">{name}</span>}
          />
          {(
            [
              ["measured_tokens", "Measured", "var(--chart-measured)"],
              ["estimated_tokens", "Estimated", "var(--chart-estimated)"],
            ] as const
          ).map(([key, name, fill]) => (
            <Bar
              key={key}
              dataKey={key}
              name={name}
              fill={fill}
              maxBarSize={18}
              radius={[4, 4, 0, 0]}
              isAnimationActive={false}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function Usage({ projects = [], providers = [] }: UsageProps) {
  const [project, setProject] = useState("");
  const [provider, setProvider] = useState("");
  const [days, setDays] = useState(30);
  const [data, setData] = useState<UsageSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams();
    params.set("days", String(days));
    if (project) params.set("project", project);
    if (provider) params.set("provider", provider);
    setLoading(true);
    setError("");
    api<UsageSummary>("usage?" + params.toString())
      .then((res) => {
        if (active) setData(res);
      })
      .catch((e) => {
        if (active) setError(String(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [project, provider, days]);

  const providerChoices = providers.length
    ? providers.map((p) => p.id)
    : Array.from(
        new Set((data?.by_provider ?? []).map((r) => r.provider)),
      ).sort();

  return (
    <div className="stack usage-view" data-testid="usage-view">
      <QuotaPanel providers={providers} />
      <div className="usage-filters">
        <h2>Used through Centrale</h2>
        <select
          aria-label="Filter by project"
          value={project}
          onChange={(e) => setProject(e.target.value)}
        >
          <option value="">All projects</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by provider"
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
        >
          <option value="">All providers</option>
          {providerChoices.map((id) => (
            <option key={id} value={id}>
              {providerName(id)}
            </option>
          ))}
        </select>
        <select
          aria-label="Date range"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
          <option value={365}>Last 365 days</option>
        </select>
      </div>

      <ErrorState message={error} />
      {loading && !data && <p>Loading usage ledger…</p>}

      {data && (
        <>
          <div className="usage-kpis">
            <article
              className="usage-kpi measured"
              data-testid="usage-measured"
            >
              <small>
                <span className="chart-dot measured" aria-hidden="true" />
                Measured tokens (reported by the tool)
              </small>
              <strong>{data.measured.total_tokens.toLocaleString()}</strong>
              <p>
                {data.measured.entries} entries ·{" "}
                {data.measured.input_tokens.toLocaleString()} in /{" "}
                {data.measured.output_tokens.toLocaleString()} out
              </p>
            </article>
            <article
              className="usage-kpi estimated"
              data-testid="usage-estimated"
            >
              <small>
                <span className="chart-dot estimated" aria-hidden="true" />
                Estimated tokens (a guess, never added to measured)
              </small>
              <strong>{data.estimated.total_tokens.toLocaleString()}</strong>
              <p>
                {data.estimated.entries} entries ·{" "}
                {data.estimated.input_tokens.toLocaleString()} in /{" "}
                {data.estimated.output_tokens.toLocaleString()} out
              </p>
            </article>
          </div>

          <article>
            <h2>Tokens by provider</h2>
            <p>
              Window: last {data.days} days (since{" "}
              {new Date(data.since).toLocaleDateString()})
            </p>
            {data.by_provider.length === 0 ? (
              <EmptyState>No ledger entries for this filter.</EmptyState>
            ) : (
              <>
                <TokenChart
                  label="Tokens by provider, measured and estimated"
                  data={data.by_provider}
                  x="provider"
                  format={providerName}
                />
                <div className="usage-table-wrap" tabIndex={0}>
                  <table className="usage-table">
                    <thead>
                      <tr>
                        <th>Provider</th>
                        <th>Measured</th>
                        <th>Measured entries</th>
                        <th>Estimated</th>
                        <th>Estimated entries</th>
                        <th>From cache</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_provider.map((r) => (
                        <tr key={r.provider}>
                          <td>{providerName(r.provider)}</td>
                          <td>{r.measured_tokens.toLocaleString()}</td>
                          <td>{r.measured_entries}</td>
                          <td>{r.estimated_tokens.toLocaleString()}</td>
                          <td>{r.estimated_entries}</td>
                          <td>{fromCache(r)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p>
                  <small>
                    From cache: input a tool reused from an earlier call, which
                    costs less than new input.
                  </small>
                </p>
              </>
            )}
          </article>

          {data.by_day.length > 0 && (
            <article>
              <h2>Daily usage</h2>
              <TokenChart
                label="Tokens per day, measured and estimated"
                data={data.by_day}
                x="day"
                format={dayLabel}
              />
              <details>
                <summary>Show as a table</summary>
                <div className="usage-table-wrap" tabIndex={0}>
                  <table className="usage-table">
                    <thead>
                      <tr>
                        <th>Day</th>
                        <th>Measured</th>
                        <th>Estimated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_day.map((r) => (
                        <tr key={r.day}>
                          <td>{dayLabel(r.day)}</td>
                          <td>{r.measured_tokens.toLocaleString()}</td>
                          <td>{r.estimated_tokens.toLocaleString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </article>
          )}

          {data.by_model.length > 0 && (
            <article>
              <h2>By model</h2>
              <div className="usage-table-wrap" tabIndex={0}>
                <table className="usage-table">
                  <thead>
                    <tr>
                      <th>Provider</th>
                      <th>Model</th>
                      <th>Measured</th>
                      <th>Estimated</th>
                      <th>Entries</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.by_model.map((r) => (
                      <tr key={`${r.provider}:${r.model}`}>
                        <td>{providerName(r.provider)}</td>
                        <td>{r.model || "CLI default"}</td>
                        <td>{r.measured_tokens.toLocaleString()}</td>
                        <td>{r.estimated_tokens.toLocaleString()}</td>
                        <td>{r.entries}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          )}
        </>
      )}
    </div>
  );
}
