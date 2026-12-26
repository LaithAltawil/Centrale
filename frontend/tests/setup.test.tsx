import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/app/App";
import { installFakeBackend, makeState } from "./fakeBackend";

const strength = (id: string) => ({ id, name: id, choices: ["codex", "sonnet"], note: "", version: 1 });

function fresh() {
  const state = makeState();
  state.projects = [];
  state.models.push({ id: "sonnet", name: "Sonnet", provider: "claude", model: "sonnet", enabled: true });
  return Object.assign(state, { strengths: ["research", "code", "review"].map(strength) });
}
const next = (name: RegExp | string = "Continue") => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  window.localStorage.clear();
  vi.stubGlobal("scrollTo", vi.fn());
});
afterEach(() => vi.unstubAllGlobals());

describe("setup", { timeout: 20000 }, () => {
  it("leads from an empty app to a prepared first run that has not started", async () => {
    const state = fresh();
    const backend = installFakeBackend(state);
    const saved = { id: "shop", name: "Shop", workspace: "C:/shop", objective: "", instructions: "", skills: [], agents: [], roles: [], checks: [["npm", "test"]] };
    backend.routes["POST setup/inspect"] = { name: "Shop", setup_command: ["npm", "ci"], checks: [["npm", "test"]], missing: ["npm"], guide: "AGENTS.md" };
    backend.routes["PUT projects/shop"] = saved;
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Every model has a strength" })).toBeInTheDocument();
    expect(screen.getByText(/You are responsible for your accounts/)).toBeInTheDocument();
    next("Get started");
    expect(screen.getByRole("heading", { name: "Connect your AI tools" })).toHaveFocus();
    expect(within(screen.getByTestId("tool-codex")).getByText("Ready")).toBeInTheDocument();
    next();

    fireEvent.change(screen.getByLabelText("Repository folder"), { target: { value: "C:/shop" } });
    next("Use this folder");
    expect(await screen.findByLabelText(/Tests to run after a change/)).toHaveValue("npm test");
    expect(screen.getByText(/npm was not found on this computer/)).toBeInTheDocument();
    state.projects = [saved] as never;
    next("Add project");
    expect(await screen.findByText("C:/shop")).toBeInTheDocument();
    expect(backend.find("PUT", "projects/shop")[0].body).toMatchObject({
      workspace: "C:/shop",
      setup_command: ["npm", "ci"],
      checks: [["npm", "test"]],
    });
    // The project now exists, and setup still goes on.
    next();

    fireEvent.change(screen.getByLabelText("Best at review"), { target: { value: "sonnet" } });
    await waitFor(() => expect(backend.find("PUT", "strengths/review")).toHaveLength(1));
    expect(backend.find("PUT", "strengths/review")[0].body).toMatchObject({ choices: ["sonnet", "codex"] });
    next();

    next(/Ask a question/);
    expect(await screen.findByLabelText("Objective")).toHaveValue(
      "Explain how this project works: what it does, its main parts and how they fit together.",
    );
    expect(screen.getByLabelText("Active project")).toHaveValue("shop");
    expect(screen.getByRole("checkbox", { name: /Allow editing files/ })).not.toBeChecked();
    expect(backend.find("POST", "runs")).toHaveLength(0);
    expect(window.localStorage.getItem("centrale-setup-done")).toBe("yes");
  });

  it("shows why a folder cannot be used and offers the sample", async () => {
    const state = fresh();
    const backend = installFakeBackend(state);
    const real = window.fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
      String(url).includes("setup/inspect")
        ? Promise.resolve(new Response(JSON.stringify({ detail: "This folder is not a Git repository." }), { status: 422 }))
        : real(url, init),
    );
    backend.routes["POST setup/sample"] = { id: "sample-project", name: "Sample ticket shop", workspace: "C:/data/sample-project" };
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Get started" }));
    next();
    fireEvent.change(screen.getByLabelText("Repository folder"), { target: { value: "C:/x" } });
    next("Use this folder");
    expect(await screen.findByText(/not a Git repository/)).toBeInTheDocument();
    next("Use the sample");
    expect(await screen.findByText("Sample ticket shop")).toBeInTheDocument();
  });

  it("opens the guide when skipped, once, and can be run again", async () => {
    installFakeBackend(fresh());
    const first = render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Skip setup" }));
    const list = await screen.findByTestId("checklist");
    expect(list).toHaveTextContent("1 of 5 done");
    fireEvent.click(screen.getByRole("button", { name: /Run setup again/ }));
    expect(await screen.findByTestId("setup")).toBeInTheDocument();
    first.unmount();
    render(<App />);
    expect(await screen.findByLabelText("Objective")).toBeInTheDocument();
    expect(screen.queryByTestId("setup")).not.toBeInTheDocument();
  });
});

describe("getting started on Home", { timeout: 20000 }, () => {
  it("names the next step and can be hidden for good", async () => {
    installFakeBackend();
    const first = render(<App />);
    expect(await screen.findByTestId("next-goal")).toHaveTextContent("Next: Tell Centrale how to test it");
    fireEvent.click(screen.getByRole("button", { name: "Hide getting started" }));
    expect(screen.queryByTestId("next-goal")).not.toBeInTheDocument();
    first.unmount();
    render(<App />);
    expect(await screen.findByLabelText("Objective")).toBeInTheDocument();
    expect(screen.queryByTestId("next-goal")).not.toBeInTheDocument();
  });
});
