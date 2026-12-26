import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { installFakeBackend, makeState } from "./fakeBackend";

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

function twoProviders() {
  const state = makeState();
  state.providers[1] = {
    ...state.providers[0],
    id: "claude",
    models: [],
  };
  state.models.push({
    id: "sonnet",
    name: "Sonnet",
    provider: "claude",
    model: "sonnet",
    enabled: true,
  });
  state.agents.push(
    {
      id: "checker",
      name: "Checker",
      role: "code-reviewer",
      model: "codex",
      enabled: true,
      skills: [],
    },
    {
      id: "other",
      name: "Other",
      role: "dev",
      model: "sonnet",
      enabled: true,
      skills: [],
    },
  );
  return state;
}

const project = () =>
  fireEvent.change(screen.getByLabelText("Active project"), {
    target: { value: "portal" },
  });
const objective = (value: string) =>
  fireEvent.change(screen.getByLabelText("Objective"), { target: { value } });
const preview = () => fireEvent.click(screen.getByTestId("preview-run-btn"));

describe("run sizes", { timeout: 20000 }, () => {
  it("defaults to Quick, read only until editing is allowed", async () => {
    const backend = installFakeBackend(twoProviders());
    backend.routes["POST preview"] = {
      preview_id: "p",
      revision: "r",
      budget: 1,
      tasks: [],
    };
    await startApp();
    expect(screen.getByTestId("size-quick")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    project();
    await waitFor(() =>
      expect(screen.getByLabelText("Workspace")).toHaveValue("C:/repo"),
    );
    expect(screen.getByText(/has no checks/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add checks in Projects" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("checkbox", { name: /Allow editing files/ }),
    ).not.toBeChecked();
    objective("Fix it");
    preview();
    await waitFor(() =>
      expect(backend.find("POST", "preview")).toHaveLength(1),
    );
    expect(backend.find("POST", "preview")[0].body).toMatchObject({
      target: "coder",
      reviewer: "",
      fix_rounds: 0,
      allow_write: false,
    });
  });

  it("Standard picks a reviewer on another tool and shows why each step is there", async () => {
    const backend = installFakeBackend(twoProviders());
    backend.routes["POST preview"] = {
      preview_id: "p",
      revision: "r",
      budget: 20000,
      tasks: [
        {
          id: "work-1",
          profile: "Coder",
          provider: "codex",
          model: "",
          prompt: "x",
          manifest: [],
          mode: "workspace-write",
          limit: 10000,
          setup_command: ["npm", "ci"],
          verify_commands: [["pytest", "-q"]],
        },
        {
          id: "review",
          profile: "Other",
          provider: "claude",
          model: "",
          prompt: "y",
          manifest: [],
          mode: "read-only",
          limit: 10000,
        },
      ],
    };
    await startApp();
    project();
    await waitFor(() =>
      expect(screen.getByLabelText("Workspace")).toHaveValue("C:/repo"),
    );
    fireEvent.click(screen.getByTestId("size-standard"));
    expect(screen.getByLabelText("Reviewer")).toHaveValue("other");
    fireEvent.click(
      screen.getByRole("checkbox", { name: /Allow editing files/ }),
    );
    objective("Fix it");
    preview();
    const plan = await screen.findByTestId("run-preview");
    expect(backend.find("POST", "preview")[0].body).toMatchObject({
      target: "coder",
      reviewer: "other",
      fix_rounds: 1,
      allow_write: true,
    });
    for (const text of [
      "Can edit files",
      "npm ci",
      "pytest -q",
      "second agent checks",
      "one fix step",
    ])
      expect(plan).toHaveTextContent(text);
    // The choice can be changed, and doing so drops the old plan.
    fireEvent.change(screen.getByLabelText("Reviewer"), {
      target: { value: "checker" },
    });
    expect(screen.queryByTestId("run-preview")).not.toBeInTheDocument();
    expect(screen.getByText(/Both use Codex/)).toBeInTheDocument();
  });

  it("cannot preview Standard without a second agent", async () => {
    installFakeBackend();
    await startApp();
    fireEvent.click(screen.getByTestId("size-standard"));
    objective("Fix it");
    expect(screen.getByText(/needs a second agent/)).toBeInTheDocument();
    expect(screen.getByTestId("preview-run-btn")).toBeDisabled();
  });
});

describe("GitHub issues", { timeout: 20000 }, () => {
  const open = () =>
    fireEvent.click(
      screen.getByRole("button", { name: /Start from a GitHub issue/ }),
    );

  it("fills the objective with the issue as plain text and remembers its number", async () => {
    const backend = installFakeBackend();
    const issue = {
      number: 7,
      title: "Crash <b>on</b> save",
      body: "<img src=x onerror=alert(1)>",
      url: "https://github.com/a/b/issues/7",
      labels: ["bug"],
    };
    backend.routes["GET projects/portal/issues"] = {
      available: true,
      reason: "",
      issues: [issue, { ...issue, number: 8, title: "Other" }],
    };
    backend.routes["POST preview"] = {
      preview_id: "p",
      revision: "r",
      budget: 1,
      tasks: [],
    };
    backend.routes["POST runs"] = { id: "run-9" };
    await startApp();
    project();
    await waitFor(() =>
      expect(screen.getByLabelText("Workspace")).toHaveValue("C:/repo"),
    );
    open();
    fireEvent.change(screen.getByLabelText("Search issues"), {
      target: { value: "crash" },
    });
    expect(
      await screen.findByRole("button", { name: /#7/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /#8/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /#7/ }));
    await waitFor(() =>
      expect(screen.getByLabelText("Objective")).toHaveValue(
        `${issue.title}\n\n${issue.body}\n\n${issue.url}`,
      ),
    );
    expect(document.querySelector("img[src=x]")).toBeNull();
    preview();
    fireEvent.click(await screen.findByTestId("launch-run-btn"));
    await waitFor(() =>
      expect(window.localStorage.getItem("centrale-issue-run-9")).toBe("7"),
    );
  });

  it("shows the server's reason when issues are unavailable", async () => {
    const backend = installFakeBackend();
    backend.routes["GET projects/portal/issues"] = {
      available: false,
      reason: "Sign in with gh auth login, then try again.",
      issues: [],
    };
    await startApp();
    open();
    expect(screen.getByText(/Choose a project first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    project();
    await waitFor(() =>
      expect(screen.getByLabelText("Workspace")).toHaveValue("C:/repo"),
    );
    open();
    expect(await screen.findByText(/gh auth login/)).toBeInTheDocument();
  });
});
