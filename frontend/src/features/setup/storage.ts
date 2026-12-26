/** Small yes/no answers that belong to this window, not to a project. */
export function remembered(key: string) {
  try {
    return window.localStorage.getItem("centrale-" + key) === "yes";
  } catch {
    return false;
  }
}

export function remember(key: string) {
  try {
    window.localStorage.setItem("centrale-" + key, "yes");
  } catch {
    // ignore storage errors
  }
}
