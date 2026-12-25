import type { KeyboardEvent, ReactNode } from "react";

export type TabItem<K extends string> = { key: K; label: string };

export function Tabs<K extends string>({
  id,
  label,
  items,
  active,
  onChange,
}: {
  id: string;
  label: string;
  items: TabItem<K>[];
  active: K;
  onChange: (key: K) => void;
}) {
  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const at = items.findIndex((item) => item.key === active);
    const to = {
      ArrowRight: (at + 1) % items.length,
      ArrowLeft: (at + items.length - 1) % items.length,
      Home: 0,
      End: items.length - 1,
    }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    onChange(items[to].key);
    event.currentTarget.querySelectorAll("button")[to]?.focus();
  }
  return (
    <div
      className="inspector-tabs"
      role="tablist"
      aria-label={label}
      onKeyDown={onKeyDown}
    >
      {items.map((item) => (
        <button
          type="button"
          role="tab"
          key={item.key}
          id={`${id}-tab-${item.key}`}
          aria-controls={`${id}-panel-${item.key}`}
          aria-selected={active === item.key}
          tabIndex={active === item.key ? 0 : -1}
          className={active === item.key ? "tab active" : "tab"}
          data-testid={`${id}-tab-${item.key}`}
          onClick={() => onChange(item.key)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** Stays in the DOM while hidden so every tab's aria-controls resolves. */
export function TabPanel({
  id,
  tab,
  active,
  children,
}: {
  id: string;
  tab: string;
  active: string;
  children: ReactNode;
}) {
  const shown = tab === active;
  return (
    <div
      role="tabpanel"
      id={`${id}-panel-${tab}`}
      aria-labelledby={`${id}-tab-${tab}`}
      className={shown ? "stack" : undefined}
      data-testid={shown ? `panel-${tab}` : undefined}
      hidden={!shown}
    >
      {shown && children}
    </div>
  );
}
