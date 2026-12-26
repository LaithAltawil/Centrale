import type { Issue } from "../../api/types";

export type LinkedIssue = { number: number; url: string };

/** The issue as an objective, within the size a run accepts. */
export const issueObjective = ({ title, body, url }: Issue) =>
  `${`${title}\n\n${body}`.slice(0, 11998 - url.length)}\n\n${url}`;

const key = (runId: string) => "centrale-issue-" + runId;

/** Remembers which issue a run came from, for its pull request later. */
export function rememberIssue(
  runId: string,
  issue: LinkedIssue | null,
  objective: string,
) {
  // Removing the link from the objective unlinks the issue.
  if (issue && objective.includes(issue.url))
    window.localStorage.setItem(key(runId), String(issue.number));
}

export const issueFor = (runId: string) =>
  Number(window.localStorage.getItem(key(runId))) || null;
