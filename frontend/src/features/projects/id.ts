import type { Entry } from "../../api/types";

/** A free identifier made from the name. */
export function makeId(name: string, existing: Entry[]) {
  const base =
    name
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 75) || "project";
  let id = base;
  for (let i = 2; existing.some((entry) => entry.id === id); i++)
    id = `${base}-${i}`;
  return id;
}
