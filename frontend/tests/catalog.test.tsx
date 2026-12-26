import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Catalog from "../src/features/library/Catalog";
import { installFakeBackend } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

describe("Catalog editor", () => {
  it("edits an entry, saves it and keeps the ID locked", async () => {
    const backend = installFakeBackend();
    const reload = vi.fn();
    render(<Catalog kind="skills" state={backend.state} reload={reload} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit TDD" }));
    const dialog = screen.getByRole("dialog", { name: "Edit skill" });
    expect(within(dialog).getByLabelText("ID")).toBeDisabled();
    expect(within(dialog).getByLabelText("Keywords (comma separated)")).toHaveValue("test");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "TDD 2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save skill" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(backend.find("PUT", "skills/tdd")[0].body).toMatchObject({ name: "TDD 2", keywords: ["test"] });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("refuses a duplicate ID, closes on Escape and confirms delete", async () => {
    const backend = installFakeBackend();
    render(<Catalog kind="skills" state={backend.state} reload={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "New skill" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Again" } });
    fireEvent.change(screen.getByLabelText("ID"), { target: { value: "tdd" } });
    fireEvent.submit(screen.getByRole("dialog"));
    expect(screen.getByRole("alert")).toHaveTextContent("This ID already exists");
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Edit TDD" }));
    fireEvent.click(screen.getByTestId("catalog-delete-btn"));
    await waitFor(() => expect(backend.find("DELETE", "skills/tdd")).toHaveLength(1));
  });

  it("exports a skill through the authenticated endpoint", async () => {
    const backend = installFakeBackend();
    backend.routes["GET skills/tdd/export"] = "# TDD";
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<Catalog kind="skills" state={backend.state} reload={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    click.mockRestore();
  });
});
