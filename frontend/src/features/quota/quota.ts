import type { Provider, QuotaWindow } from "../../api/types";

export const periodLabel = (period: QuotaWindow["period"]) =>
  period === "5h" ? "5-hour limit" : "Weekly limit";

/** Rounds down, so a nearly used allowance never looks better than it is. */
export const percentLeft = (w: QuotaWindow) => Math.floor(w.remaining * 100);

export type Level = "ok" | "low" | "empty";
export const levelOf = (w: QuotaWindow): Level =>
  percentLeft(w) <= 0 ? "empty" : percentLeft(w) <= 20 ? "low" : "ok";

export function resetsIn(iso: string | null, now = Date.now()) {
  if (!iso) return "";
  const minutes = Math.round((Date.parse(iso) - now) / 60000);
  if (!Number.isFinite(minutes)) return "";
  if (minutes <= 0) return "reset due";
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (days) return `resets in ${days}d ${hours}h`;
  if (hours) return `resets in ${hours}h ${minutes % 60}m`;
  return `resets in ${minutes}m`;
}

export function ago(iso: string, now = Date.now()) {
  const minutes = Math.floor((now - Date.parse(iso)) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.floor(hours / 24)} d ago`;
}

/** The allowance that will run out first. */
export const tightest = (provider: Provider) =>
  provider.quota?.windows.reduce((a, b) => (b.remaining < a.remaining ? b : a));

/** Why there is no meter, in words. */
export function noQuotaReason(provider: Provider) {
  if (provider.auth_type === "api_key" || provider.auth_type === "cloud")
    return "Pay as you go with an API key, so there is no allowance to show.";
  if (provider.id === "claude") return "Appears after the first run.";
  return "This tool has not reported an allowance yet.";
}
