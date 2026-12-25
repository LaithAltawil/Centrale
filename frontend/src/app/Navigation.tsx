import { pages, type Page } from "./pages";

export default function Navigation({
  page,
  navigate,
}: {
  page: Page;
  navigate: (page: Page) => void;
}) {
  return (
    <aside>
      <div className="brand">
        <img src="/centrale.png" alt="" width="36" height="36" />
        Centrale
      </div>
      <nav aria-label="Main">
        {Object.entries(pages).map(([key, Icon]) => (
          <div key={key}>
            {key === "agents" && <small>Configuration</small>}
            <button
              className={page === key ? "active" : ""}
              aria-current={page === key ? "page" : undefined}
              onClick={() => navigate(key as Page)}
            >
              <Icon />
              {key}
            </button>
          </div>
        ))}
      </nav>
    </aside>
  );
}
