import type { Size } from "../composer/useComposer";

/** A run to prepare on Home. The user still reviews the plan and starts it. */
export type Start = {
  size: Size;
  objective: string;
  write?: boolean;
  project?: string;
};
