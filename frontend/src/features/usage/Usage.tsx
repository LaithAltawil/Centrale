import { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
} from "recharts";
import { api } from "../../api/client";
import type { Entry, Provider, UsageSummary } from "../../api/types";
import { QuotaPanel } from "../quota/QuotaPanel";
import { providerName } from "../providers/names";
import { EmptyState, ErrorState } from "../../ui/States";

export type UsageProps = {
  projects?: Entry[];
  providers?: Provider[];
};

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
    <div className="stack" data-testid="usage-view">
      <QuotaPanel providers={providers} />
      <h2>Used through Centrale</h2>
      <div className="toolbar justify-start">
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
              <small>Measured tokens (reported by CLI)</small>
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
                Estimated tokens (separate, never summed with measured)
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
                <ResponsiveContainer width="100%" height={260}>
                  <BarChart data={data.by_provider}>
                    <XAxis dataKey="provider" />
                    <YAxis />
                    <Tooltip />
                    <Legend />
                    <Bar
                      dataKey="measured_tokens"
                      name="Measured"
                      fill="var(--accent)"
                      radius={6}
                    />
                    <Bar
                      dataKey="estimated_tokens"
                      name="Estimated"
                      fill="var(--warn-line)"
                      radius={6}
                    />
                  </BarChart>
                </ResponsiveContainer>
                <div className="usage-table-wrap">
                  <table className="usage-table">
                    <thead>
                      <tr>
                        <th>Provider</th>
                        <th>Measured</th>
                        <th>Measured entries</th>
                        <th>Estimated</th>
                        <th>Estimated entries</th>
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
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </article>

          {data.by_day.length > 0 && (
            <article>
              <h2>Daily usage</h2>
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={data.by_day}>
                  <XAxis dataKey="day" />
                  <YAxis />
                  <Tooltip />
                  <Legend />
                  <Bar
                    dataKey="measured_tokens"
                    name="Measured"
                    fill="var(--accent)"
                    radius={4}
                  />
                  <Bar
                    dataKey="estimated_tokens"
                    name="Estimated"
                    fill="var(--warn-line)"
                    radius={4}
                  />
                </BarChart>
              </ResponsiveContainer>
            </article>
          )}

          {data.by_model.length > 0 && (
            <article>
              <h2>By model</h2>
              <div className="usage-table-wrap">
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
