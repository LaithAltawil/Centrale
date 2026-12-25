import { useEffect, useRef, useState, type ReactNode } from "react";
import { confirmDialog } from "../api/desktop";

const FOCUSABLE =
  'a[href], button:not(:disabled), input:not(:disabled):not([hidden]), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

/**
 * Modal drawer: traps focus, returns it to the opener, closes on Escape and
 * asks before throwing away unsaved changes.
 */
export default function Dialog({
  label,
  className,
  dirty = false,
  busy = false,
  onClose,
  onSubmit,
  children,
}: {
  label: string;
  className: string;
  dirty?: boolean;
  busy?: boolean;
  onClose: () => void;
  onSubmit: () => void;
  children: (close: () => void) => ReactNode;
}) {
  const panel = useRef<HTMLFormElement>(null);
  // Read during the first render, before autoFocus moves focus into the panel.
  const [opener] = useState(() => document.activeElement as HTMLElement | null);
  const asking = useRef(false);

  async function close() {
    if (busy || asking.current) return;
    asking.current = true;
    const ok =
      !dirty ||
      (await confirmDialog("Discard unsaved changes?", "Unsaved changes"));
    asking.current = false;
    if (ok) onClose();
  }

  const closeRef = useRef(close);
  useEffect(() => {
    closeRef.current = close;
  });

  useEffect(() => {
    const node = panel.current;
    if (node && !node.contains(document.activeElement)) {
      node.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        void closeRef.current();
        return;
      }
      if (event.key !== "Tab" || !node) return;
      const items = Array.from(node.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (!items.length) return;
      const first = items[0],
        last = items[items.length - 1],
        active = document.activeElement;
      const outside = !node.contains(active);
      if (event.shiftKey && (active === first || outside)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || outside)) {
        event.preventDefault();
        first.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (opener?.isConnected) opener.focus();
    };
  }, [opener]);

  return (
    <div className="shade">
      <form
        ref={panel}
        className={className}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        {children(() => void close())}
      </form>
    </div>
  );
}
