import { Moon, RefreshCw, Sun } from "lucide-react";
import type { Provider } from "../api/types";
import { QuotaSummary } from "../features/quota/QuotaPanel";
import Logo from "../ui/Logo";
import { labels, sectionOf, sections, type Page } from "./pages";
import type { Theme } from "./useTheme";
import "./nav.css";

export default function Navigation({
  page,
  navigate,
  providers,
  status,
  offline,
  theme,
  toggleTheme,
  refresh,
}: {
  page: Page;
  navigate: (page: Page) => void;
  providers: Provider[];
  status: string;
  offline: boolean;
  theme: Theme;
  toggleTheme: () => void;
  refresh: () => void;
}) {
  const current = sectionOf(page);
  return (
    <aside>
      <div className="brand">
        <Logo />
        centrale
      </div>
      <nav aria-label="Main">
        {sections.map((section) => (
          <button
            key={section.label}
            className={section === current ? "active" : ""}
            aria-current={section === current ? "page" : undefined}
            onClick={() => navigate(section.pages[0])}
          >
            <section.icon />
            <span>{section.label}</span>
          </button>
        ))}
      </nav>
      <QuotaSummary providers={providers} onOpen={() => navigate("usage")} />
      <div className="sidebar-foot">
        <span className={offline ? "connection offline" : "connection"}>
          {status}
        </span>
        <button
          type="button"
          title={
            theme === "light" ? "Switch to dark theme" : "Switch to light theme"
          }
          aria-label="Toggle theme"
          data-testid="theme-toggle"
          onClick={toggleTheme}
        >
          {theme === "light" ? <Moon /> : <Sun />}
        </button>
        <button
          type="button"
          title="Refresh"
          aria-label="Refresh"
          onClick={refresh}
        >
          <RefreshCw />
        </button>
      </div>
    </aside>
  );
}

/** Pages inside the current section, such as Teams and Agents in Library. */
export function SubNavigation({
  page,
  navigate,
}: {
  page: Page;
  navigate: (page: Page) => void;
}) {
  const section = sectionOf(page);
  if (section.pages.length < 2) return null;
  return (
    <nav className="subnav" aria-label={section.label}>
      {section.pages.map((key) => (
        <button
          key={key}
          className={key === page ? "active" : ""}
          aria-current={key === page ? "page" : undefined}
          onClick={() => navigate(key)}
        >
          {labels[key]}
        </button>
      ))}
    </nav>
  );
}
