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

/** Status shown as text plus an icon, never by colour alone. */
export default function StatusBadge({
  status,
  children = status,
}: {
  status: string;
  children?: ReactNode;
}) {
  const Icon = icons[status] ?? Circle;
  return (
    <span className={"pill status-badge " + status}>
      <Icon aria-hidden="true" />
      {children}
    </span>
  );
}
