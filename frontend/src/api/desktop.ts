export type BackendConfig = {
  baseUrl: string;
  wsUrl: string;
  token: string;
};

const browserFallback = (): BackendConfig => {
  if (typeof location === "undefined") {
    return { baseUrl: "", wsUrl: "ws://127.0.0.1:8000/ws", token: "" };
  }
  const wsProto = location.protocol === "https:" ? "wss://" : "ws://";
  return {
    baseUrl: "",
    wsUrl: `${wsProto}${location.host}/ws`,
    token: "",
  };
};

let cachedConfig: BackendConfig | null = null;
let initPromise: Promise<BackendConfig> | null = null;

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export function resetDesktopConfigForTest(): void {
  cachedConfig = null;
  initPromise = null;
}

function normalizeConfig(
  raw: Partial<BackendConfig> | null | undefined,
): BackendConfig {
  const fallback = browserFallback();
  const baseUrl =
    typeof raw?.baseUrl === "string"
      ? raw.baseUrl.replace(/\/+$/, "")
      : fallback.baseUrl;
  const wsUrl =
    typeof raw?.wsUrl === "string" && raw.wsUrl ? raw.wsUrl : fallback.wsUrl;
  const token = typeof raw?.token === "string" ? raw.token : "";
  return { baseUrl, wsUrl, token };
}

export function initDesktop(): Promise<BackendConfig> {
  if (cachedConfig) return Promise.resolve(cachedConfig);
  if (initPromise) return initPromise;

  initPromise = (async () => {
    if (!isTauri()) {
      cachedConfig = browserFallback();
      return cachedConfig;
    }
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const raw = await invoke<Partial<BackendConfig>>("get_backend_config");
      cachedConfig = normalizeConfig(raw);
    } catch {
      cachedConfig = browserFallback();
    }
    return cachedConfig;
  })();

  return initPromise;
}

export function getBackendConfig(): BackendConfig {
  return cachedConfig ?? browserFallback();
}

export function apiUrl(path: string): string {
  const clean = path.replace(/^\/+/, "").replace(/^api\/+/, "");
  const { baseUrl } = getBackendConfig();
  return baseUrl ? `${baseUrl}/api/${clean}` : `/api/${clean}`;
}

export function buildWsUrl(): string {
  const { wsUrl, token } = getBackendConfig();
  if (!token) return wsUrl;
  const sep = wsUrl.includes("?") ? "&" : "?";
  return `${wsUrl}${sep}token=${encodeURIComponent(token)}`;
}

export function authHeaders(): Record<string, string> {
  const { token } = getBackendConfig();
  return token ? { "X-Centrale-Token": token } : {};
}

export async function pickFolder(
  title = "Select workspace folder",
): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const selected = await open({
      directory: true,
      multiple: false,
      title,
    });
    return typeof selected === "string" ? selected : null;
  } catch {
    return null;
  }
}

export async function confirmDialog(
  message: string,
  title = "Centrale",
): Promise<boolean> {
  if (isTauri()) {
    try {
      const { confirm: tauriConfirm } =
        await import("@tauri-apps/plugin-dialog");
      return Boolean(await tauriConfirm(message, { title, kind: "warning" }));
    } catch {
      // Fall through to browser confirm
    }
  }
  if (typeof window !== "undefined" && typeof window.confirm === "function") {
    return window.confirm(message);
  }
  return false;
}

export async function saveTextFile(
  defaultName: string,
  content: string,
): Promise<boolean> {
  if (typeof document === "undefined" || typeof Blob === "undefined") {
    return false;
  }
  try {
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = defaultName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    return true;
  } catch {
    return false;
  }
}

export async function notify(title: string, body: string): Promise<void> {
  if (isTauri()) {
    try {
      const { isPermissionGranted, requestPermission, sendNotification } =
        await import("@tauri-apps/plugin-notification");
      let granted = await isPermissionGranted();
      if (!granted) {
        const permission = await requestPermission();
        granted = permission === "granted";
      }
      if (granted) {
        sendNotification({ title, body });
      }
      return;
    } catch {
      // Ignore notification errors in headless/restricted environments
    }
  }
  if (
    typeof window !== "undefined" &&
    "Notification" in window &&
    Notification.permission === "granted"
  ) {
    try {
      new Notification(title, { body });
    } catch {
      // Ignore browser notification errors
    }
  }
}
