export type RunLink = { id: string; objective: string };

export type GitRef = {
  name: string;
  kind: "branch" | "remote" | "tag" | "head";
  run?: RunLink;
};

export type GitCommit = {
  sha: string;
  /** First parent first. A parent may be older than the loaded commits. */
  parents: string[];
  author: string;
  date: string;
  subject: string;
  refs: GitRef[];
  run?: RunLink;
};

export type GitGraph = {
  available: boolean;
  reason: string;
  /** branch is null when HEAD is on no branch, sha is "" before the first commit. */
  head: { branch: string | null; sha: string };
  default_branch: string;
  /** Changed files that are not committed, or null when Git cannot tell. */
  dirty: number | null;
  shallow: boolean;
  repository: string;
  web_url: string;
  commits: GitCommit[];
  more: boolean;
};

export type CommitFile = {
  path: string;
  old_path: string;
  status: string;
  /** null for binary files. */
  added: number | null;
  removed: number | null;
  /** Looks like a credential file, so its content was left out. */
  hidden?: boolean;
};

export type CommitDetail = Omit<GitCommit, "refs" | "run"> & {
  body: string;
  files: CommitFile[];
  patch: string;
  truncated: boolean;
  note: string;
};

export type Pull = {
  number: number;
  title: string;
  url: string;
  branch: string;
  base: string;
  draft: boolean;
  fork: boolean;
  author: string;
  review: "approved" | "changes" | "pending" | "none";
  checks: "passed" | "failed" | "running" | "unknown" | "none";
  updated: string;
  run?: RunLink;
};

export type PullList = { available: boolean; reason: string; pulls: Pull[] };
