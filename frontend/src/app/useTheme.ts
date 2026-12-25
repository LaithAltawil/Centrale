import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "centrale-theme";
const DARK = "(prefers-color-scheme: dark)";

function savedTheme(): Theme | null {
  try {
    const saved = window.localStorage.getItem(KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // ignore storage errors
  }
  return null;
}

/** Follows the system theme until the user picks one. */
export function useTheme() {
  const [chosen, setChosen] = useState(savedTheme);
  const [system, setSystem] = useState<Theme>(() =>
    window.matchMedia(DARK).matches ? "dark" : "light",
  );
  const theme = chosen ?? system;

  useEffect(() => {
    const query = window.matchMedia(DARK);
    const update = () => setSystem(query.matches ? "dark" : "light");
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  function toggle() {
    const next = theme === "light" ? "dark" : "light";
    setChosen(next);
    try {
      window.localStorage.setItem(KEY, next);
    } catch {
      // ignore storage errors
    }
  }

  return { theme, toggle };
}
