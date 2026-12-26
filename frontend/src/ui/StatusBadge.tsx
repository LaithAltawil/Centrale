import type { ReactNode } from "react";
import {
  AlertTriangle,
  Ban,
  Check,
  Circle,
  Clock,
  LoaderCircle,
  Pause,
  X,
  type LucideIcon,
} from "lucide-react";

import { statusLabel } from "./status";

const icons: Record<string, LucideIcon> = {
  queued: Clock,
  pending: Clock,
  running: LoaderCircle,
  retrying: LoaderCircle,
  awaiting_approval: AlertTriangle,
  paused: Pause,
  completed: Check,
  approved: Check,
  available: Check,
  failed: X,
  rejected: Ban,
  cancelled: Ban,
  blocked: Ban,
};

export const statusIcon = (status: string) => icons[status] ?? Circle;

/** Status shown as text plus an icon, never by colour alone. */
export default function StatusBadge({
  status,
  children = statusLabel(status),
}: {
  status: string;
  children?: ReactNode;
}) {
  const Icon = statusIcon(status);
  return (
    <span className={"pill status-badge " + status}>
      <Icon aria-hidden="true" />
      {children}
    </span>
  );
}
