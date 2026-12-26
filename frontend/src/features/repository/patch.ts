import type { CommitFile } from "./types";

/**
 * The part of a patch that belongs to each file, or "" when it is not in there.
 * Changed lines always start with a space, + or -, so they cannot be mistaken
 * for a header.
 */
export function splitPatch(patch: string, files: CommitFile[]) {
  const parts = patch ? patch.split(/^(?=diff --git )/m) : [];
  let next = 0;
  return files.map(({ path }) => {
    const at = parts.findIndex((part, i) => {
      if (i < next) return false;
      const title = part.slice(0, part.indexOf("\n")).trimEnd();
      return title.endsWith(` b/${path}`);
    });
    if (at < 0) return "";
    next = at + 1;
    return parts[at];
  });
}
