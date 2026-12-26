import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { installFakeBackend } from "./fakeBackend";

async function startApp() {
  document.body.innerHTML = '<div id="root"></div>';
  vi.resetModules();
  await act(async () => {
    await import("../src/main");
  });
  await screen.findByLabelText("Objective");
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("main flow", { timeout: 20000 }, () => {
  it("composes, previews and launches a run", async () => {
    const backend = installFakeBackend();
    backend.routes["POST preview"] = {
      preview_id: "p1",
      revision: "r1",
      budget: 1234,
      tasks: [{ id: "t", profile: "Coder", provider: "codex", model: "", prompt: "Do it", manifest: [] }],
    };
    backend.routes["POST runs"] = { id: "run-1" };
    await startApp();

    const previewButton = screen.getByTestId("preview-run-btn");
    expect(previewButton).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: " Ship it " } });
    fireEvent.click(screen.getByTestId("size-full"));
    fireEvent.change(screen.getByLabelText("Target"), { target: { value: "coder" } });
    fireEvent.click(previewButton);

    const preview = await screen.findByTestId("run-preview");
    expect(preview).toHaveTextContent(/Budget: 1\D?234 tokens/);
    expect(backend.find("POST", "preview")[0].body).toMatchObject({
      objective: "Ship it",
      target: "coder",
      allow_write: false,
    });

    fireEvent.click(screen.getByTestId("launch-run-btn"));
    await waitFor(() => expect(backend.find("POST", "runs")).toHaveLength(1));
    expect(backend.confirm).toHaveBeenCalled();
    expect(backend.find("POST", "runs")[0].body).toMatchObject({ approved: true, preview_id: "p1" });
    await screen.findByRole("heading", { name: "All runs" });
  });

  it("discards a preview when the objective changes and keeps the draft across pages", async () => {
    const backend = installFakeBackend();
    backend.routes["POST preview"] = { preview_id: "p1", revision: "r", budget: 1, tasks: [] };
    await startApp();
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "One" } });
    fireEvent.click(screen.getByTestId("size-full"));
    fireEvent.change(screen.getByLabelText("Target"), { target: { value: "coder" } });
    fireEvent.click(screen.getByTestId("preview-run-btn"));
    await screen.findByTestId("run-preview");
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "Two" } });
    expect(screen.queryByTestId("run-preview")).not.toBeInTheDocument();

    fireEvent.click(within(document.querySelector("aside")!).getByRole("button", { name: "Settings" }));
    expect(screen.getByRole("heading", { name: "Providers", level: 1 })).toBeInTheDocument();
    fireEvent.click(within(document.querySelector("aside")!).getByRole("button", { name: "Home" }));
    expect(screen.getByLabelText("Objective")).toHaveValue("Two");
  });

  it("keeps advisor choices while the objective changes and flags stale advice", async () => {
    const backend = installFakeBackend();
    backend.routes["POST suggest"] = { members: ["coder"], reviewer: "", reasons: { coder: "Writes code" } };
    await startApp();
    const objective = screen.getByLabelText("Objective");
    fireEvent.click(screen.getByTestId("size-full"));
    fireEvent.change(objective, { target: { value: "Fix" } });
    fireEvent.change(await screen.findByLabelText("Team advisor"), { target: { value: "codex" } });
    fireEvent.change(objective, { target: { value: "Fix bug" } });
    expect(screen.getByLabelText("Team advisor")).toHaveValue("codex");
    fireEvent.click(screen.getByRole("button", { name: /Build recommendation/ }));
    await screen.findByText("Writes code");
    expect(screen.queryByTestId("advisor-stale")).not.toBeInTheDocument();
    fireEvent.change(objective, { target: { value: "Fix other bug" } });
    expect(screen.getByText("Writes code")).toBeInTheDocument();
    expect(screen.getByTestId("advisor-stale")).toHaveTextContent("objective changed");
    expect(screen.getByRole("button", { name: "Save and select team" })).toBeDisabled();
  });
});

describe("navigation", { timeout: 20000 }, () => {
  it("exposes a landmark and marks the current page", async () => {
    installFakeBackend();
    await startApp();
    const nav = screen.getByRole("navigation", { name: "Main" });
    const current = () => nav.querySelector('[aria-current="page"]');
    expect(current()).toHaveTextContent("Home");
    fireEvent.click(within(nav).getByRole("button", { name: "Runs" }));
    expect(current()).toHaveTextContent("Runs");
  });
});
