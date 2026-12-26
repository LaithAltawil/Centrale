const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const steps: [Intl.RelativeTimeFormatUnit, number][] = [
  ["minute", 60],
  ["hour", 60],
  ["day", 24],
  ["week", 7],
  ["month", 30 / 7],
  ["year", 365 / 30],
];

/** "3 hours ago". Clocks that run ahead are shown as "just now". */
export function ago(date: string, now: number) {
  let value = (now - Date.parse(date)) / 1000;
  if (Number.isNaN(value)) return "";
  if (value < 60) return "just now";
  let unit: Intl.RelativeTimeFormatUnit = "second";
  for (const [next, size] of steps) {
    if (value < size) break;
    value /= size;
    unit = next;
  }
  return relative.format(-Math.floor(value), unit);
}

export function fullDate(date: string) {
  const parsed = new Date(date);
  return Number.isNaN(parsed.getTime())
    ? date
    : parsed.toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
}

/** Only links to GitHub are ever clickable. */
export const isGitHub = (url: string) => url.startsWith("https://github.com/");

export const shortSha = (sha: string) => sha.slice(0, 8);
