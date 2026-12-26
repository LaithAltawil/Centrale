import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiUrl,
  authHeaders,
  buildWsUrl,
  confirmDialog,
  initDesktop,
  isTauri,
  resetDesktopConfigForTest,
} from "../src/api/desktop";

const invokeMock = vi.fn<
  (cmd: string, args?: Record<string, unknown>) => Promise<unknown>
>();

vi.mock("@tauri-apps/api/core", () => ({
  invoke: (cmd: string, args?: Record<string, unknown>) =>
    invokeMock(cmd, args),
}));

const tauriConfirmMock = vi.fn<
  (message: string, options?: Record<string, unknown>) => Promise<boolean>
>();

vi.mock("@tauri-apps/plugin-dialog", () => ({
  confirm: (message: string, options?: Record<string, unknown>) =>
    tauriConfirmMock(message, options),
  open: vi.fn(),
}));

type WindowWithTauri = Window & {
  __TAURI_INTERNALS__?: Record<string, unknown>;
};

function clearTauriInternals(): void {
  delete (window as WindowWithTauri).__TAURI_INTERNALS__;
}

describe("desktop bridge", () => {
  beforeEach(() => {
    resetDesktopConfigForTest();
    clearTauriInternals();
    invokeMock.mockReset();
    tauriConfirmMock.mockReset();
  });

  afterEach(() => {
    resetDesktopConfigForTest();
    clearTauriInternals();
    vi.restoreAllMocks();
  });

  it("isTauri returns false when __TAURI_INTERNALS__ is absent", () => {
    expect(isTauri()).toBe(false);
  });

  it("isTauri returns true when __TAURI_INTERNALS__ is present", () => {
    (window as WindowWithTauri).__TAURI_INTERNALS__ = {};
    expect(isTauri()).toBe(true);
  });

  it("uses relative apiUrl, host wsUrl, and empty authHeaders in browser fallback", async () => {
    const config = await initDesktop();

    expect(config.baseUrl).toBe("");
    expect(config.token).toBe("");
    expect(config.wsUrl).toMatch(/^wss?:\/\/.+\/ws$/);
    expect(invokeMock).not.toHaveBeenCalled();

    expect(apiUrl("health")).toBe("/api/health");
    expect(apiUrl("/health")).toBe("/api/health");
    expect(buildWsUrl()).toBe(config.wsUrl);
    expect(buildWsUrl()).not.toContain("token=");
    expect(authHeaders()).toEqual({});
  });

  it("loads backend config from Tauri invoke and attaches auth token", async () => {
    (window as WindowWithTauri).__TAURI_INTERNALS__ = {};
    invokeMock.mockResolvedValue({
      baseUrl: "http://127.0.0.1:43123///",
      wsUrl: "ws://127.0.0.1:43123/ws",
      token: "secret token+1",
    });

    const config = await initDesktop();

    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(invokeMock).toHaveBeenCalledWith("get_backend_config", undefined);
    expect(config).toEqual({
      baseUrl: "http://127.0.0.1:43123",
      wsUrl: "ws://127.0.0.1:43123/ws",
      token: "secret token+1",
    });
    expect(apiUrl("health")).toBe("http://127.0.0.1:43123/api/health");
    expect(authHeaders()).toEqual({ "X-Centrale-Token": "secret token+1" });
    expect(buildWsUrl()).toBe(
      "ws://127.0.0.1:43123/ws?token=secret%20token%2B1",
    );
  });

  it("appends token with ampersand when wsUrl already has query params", async () => {
    (window as WindowWithTauri).__TAURI_INTERNALS__ = {};
    invokeMock.mockResolvedValue({
      baseUrl: "http://127.0.0.1:9000",
      wsUrl: "ws://127.0.0.1:9000/ws?client=desktop",
      token: "abc123",
    });

    await initDesktop();

    expect(buildWsUrl()).toBe(
      "ws://127.0.0.1:9000/ws?client=desktop&token=abc123",
    );
  });

  it("confirmDialog falls back to window.confirm outside Tauri", async () => {
    const confirmSpy = vi
      .spyOn(window, "confirm")
      .mockReturnValueOnce(true)
      .mockReturnValueOnce(false);

    expect(await confirmDialog("Proceed?")).toBe(true);
    expect(await confirmDialog("Delete?")).toBe(false);
    expect(confirmSpy).toHaveBeenCalledTimes(2);
    expect(confirmSpy).toHaveBeenNthCalledWith(1, "Proceed?");
    expect(confirmSpy).toHaveBeenNthCalledWith(2, "Delete?");
    expect(tauriConfirmMock).not.toHaveBeenCalled();
  });
});
