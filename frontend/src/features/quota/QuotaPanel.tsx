import { useEffect, useState } from "react";
import type { Provider } from "../../api/types";
import { providerName } from "../providers/names";
import QuotaMeter from "./QuotaMeter";
import { ago, noQuotaReason, periodLabel, tightest } from "./quota";

/** Re-render every minute so countdowns and ages stay true. */
function useMinute() {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => tick((n) => n + 1), 60000);
    return () => window.clearInterval(timer);
  }, []);
}

/** Sidebar summary: the tightest limit of every connected tool. */
export function QuotaSummary({
  providers,
  onOpen,
}: {
  providers: Provider[];
  onOpen: () => void;
}) {
  useMinute();
  const rows = providers.flatMap((p) => {
    const limit = p.available ? tightest(p) : undefined;
    return limit ? [{ id: p.id, limit }] : [];
  });
  if (!rows.length) return null;
  return (
    <button
      type="button"
      className="quota-summary"
      title="Open usage"
      onClick={onOpen}
      data-testid="quota-summary"
    >
      {rows.map(({ id, limit }) => (
        <QuotaMeter
          key={id}
          window={limit}
          label={providerName(id)}
          detail={`${limit.group}, ${periodLabel(limit.period).toLowerCase()}`}
        />
      ))}
    </button>
  );
}

/** Every limit each connected tool reports. */
export function QuotaPanel({ providers }: { providers: Provider[] }) {
  useMinute();
  const connected = providers.filter((p) => p.available);
  const reporting = connected.filter((p) => p.quota);
  const silent = connected.filter((p) => !p.quota);
  return (
    <article data-testid="quota-panel">
      <h2>Remaining allowance</h2>
      {!connected.length && <p>Connect a coding tool to see its limits.</p>}
      <div className="quota-grid">
        {reporting.map((p) => {
          const groups = [
            ...new Set(p.quota?.windows.map((w) => w.group) ?? []),
          ];
          return (
            <section key={p.id} aria-label={providerName(p.id)}>
              <h3>{providerName(p.id)}</h3>
              {groups.map((group) => (
                <div key={group} className="quota-group">
                  <strong>{group}</strong>
                  {p.quota?.windows
                    .filter((w) => w.group === group)
                    .map((w) => (
                      <QuotaMeter key={w.period} window={w} />
                    ))}
                </div>
              ))}
              {p.quota && (
                <small>
                  {p.quota.source === "query"
                    ? `Checked ${ago(p.quota.checked)}`
                    : `From the last run, ${ago(p.quota.checked)}`}
                </small>
              )}
            </section>
          );
        })}
      </div>
      {silent.length > 0 && (
        <dl className="quota-silent">
          {silent.map((p) => (
            <div key={p.id}>
              <dt>{providerName(p.id)}</dt>
              <dd>{noQuotaReason(p)}</dd>
            </div>
          ))}
        </dl>
      )}
    </article>
  );
}
