import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Projects from "../src/features/projects/Projects";
import { installFakeBackend } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

const open = () =>
  fireEvent.click(screen.getByRole("button", { name: "Edit Portal" }));
const file = {
  path: ".centrale/workflows/release.yaml",
  name: "Release",
  digest: "abc",
  valid: true,
  error: "",
  imported: false,
  steps: [
    {
      id: "build",
      agent: "coder",
      mode: "workspace-write",
      verify_commands: [["pytest", "-k", "a b"]],
    },
  ],
};

describe("Projects setup, checks and workflow files", () => {
  it("splits commands into argument lists and shows the split", async () => {
    const backend = installFakeBackend();
    render(<Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />);
    open();
    fireEvent.change(screen.getByLabelText("Setup command"), {
      target: { value: "npm ci" },
    });
    fireEvent.change(screen.getByLabelText("Checks"), {
      target: { value: 'pytest -k "a b"\n\npytest tests\\unit' },
    });
    expect(
      screen.getByRole("list", { name: "Checks split" }),
    ).toHaveTextContent("a b");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(backend.find("PUT", "projects/portal")).toHaveLength(1),
    );
    expect(backend.find("PUT", "projects/portal")[0].body).toMatchObject({
      setup_command: ["npm", "ci"],
      checks: [
        ["pytest", "-k", "a b"],
        ["pytest", "tests\\unit"],
      ],
    });
  });

  it("does not save a command with an open quote", () => {
    const backend = installFakeBackend();
    render(<Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />);
    open();
    fireEvent.change(screen.getByLabelText("Checks"), {
      target: { value: 'pytest "a b' },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("not closed");
    expect(backend.find("PUT", "projects/portal")).toHaveLength(0);
  });

  it("shows the commands before importing and only imports on yes", async () => {
    const backend = installFakeBackend();
    backend.routes["GET projects/portal/workflow-files"] = [file];
    render(<Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />);
    open();
    const button = await screen.findByRole("button", {
      name: "Import Release",
    });
    backend.confirm.mockReturnValueOnce(false);
    fireEvent.click(button);
    await waitFor(() => expect(backend.confirm).toHaveBeenCalled());
    expect(backend.confirm.mock.calls[0][0]).toContain('pytest -k "a b"');
    const path = "projects/portal/workflow-files/import";
    expect(backend.find("POST", path)).toHaveLength(0);
    fireEvent.click(button);
    await waitFor(() => expect(backend.find("POST", path)).toHaveLength(1));
    expect(backend.find("POST", path)[0].body).toEqual({
      path: file.path,
      digest: "abc",
      approved: true,
    });
  });

  it("asks before replacing a file and stays calm on 404", async () => {
    const backend = installFakeBackend();
    backend.routes["GET projects/portal/workflow-files"] = [];
    const real = globalThis.fetch;
    const sent: unknown[] = [];
    let missing = false;
    vi.stubGlobal("fetch", (input: string, init?: RequestInit) => {
      if (missing && input.endsWith("workflow-files"))
        return Promise.resolve(
          new Response('{"detail":"Not Found"}', { status: 404 }),
        );
      if (!input.endsWith("/export")) return real(input, init);
      const body = JSON.parse(String(init?.body));
      sent.push(body);
      return Promise.resolve(
        body.overwrite
          ? new Response('{"path":"q.yaml"}')
          : new Response('{"detail":"q.yaml already exists."}', {
              status: 409,
            }),
      );
    });
    const view = render(
      <Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />,
    );
    open();
    await screen.findByText("No workflow files found.");
    fireEvent.change(screen.getByLabelText("Save a team to this project"), {
      target: { value: "quality" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save team" }));
    await screen.findByText("Saved to q.yaml.");
    expect(sent).toEqual([
      { team: "quality", approved: true, overwrite: false },
      { team: "quality", approved: true, overwrite: true },
    ]);
    expect(backend.confirm).toHaveBeenCalledTimes(2);
    view.unmount();
    missing = true;
    render(<Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />);
    open();
    await screen.findByText(/not available in this version/);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("Projects drawer", () => {
  it("creates a project with a slug id and starts it", async () => {
    const backend = installFakeBackend();
    const reload = vi.fn(),
      start = vi.fn();
    render(<Projects state={backend.state} reload={reload} start={start} />);
    fireEvent.click(screen.getByRole("button", { name: "New project" }));
    expect(
      screen.getByRole("dialog", { name: "New project" }),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Project name"), {
      target: { value: "Portal" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and start" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("portal-2"));
    expect(backend.find("PUT", "projects/portal-2")[0].body).toMatchObject({
      name: "Portal",
    });
    expect(reload).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Project saved.");
  });

  it("edits, closes on Escape and deletes after confirmation", async () => {
    const backend = installFakeBackend();
    render(<Projects state={backend.state} reload={vi.fn()} start={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit Portal" }));
    expect(screen.getByLabelText("Project name")).toHaveValue("Portal");
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Edit Portal" }));
    fireEvent.click(screen.getByTestId("project-delete-btn"));
    await waitFor(() =>
      expect(backend.find("DELETE", "projects/portal")).toHaveLength(1),
    );
    expect(backend.confirm).toHaveBeenCalled();
  });
});
