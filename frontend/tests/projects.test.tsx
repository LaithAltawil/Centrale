import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Projects from "../src/features/projects/Projects";
import { installFakeBackend } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

describe("Projects drawer", () => {
  it("creates a project with a slug id and starts it", async () => {
    const backend = installFakeBackend();
    const reload = vi.fn(),
      start = vi.fn();
    render(<Projects state={backend.state} reload={reload} start={start} />);
    fireEvent.click(screen.getByRole("button", { name: "New project" }));
    expect(screen.getByRole("dialog", { name: "New project" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "Portal" } });
    fireEvent.click(screen.getByRole("button", { name: "Save and start" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("portal-2"));
    expect(backend.find("PUT", "projects/portal-2")[0].body).toMatchObject({ name: "Portal" });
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
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Edit Portal" }));
    fireEvent.click(screen.getByTestId("project-delete-btn"));
    await waitFor(() => expect(backend.find("DELETE", "projects/portal")).toHaveLength(1));
    expect(backend.confirm).toHaveBeenCalled();
  });
});
