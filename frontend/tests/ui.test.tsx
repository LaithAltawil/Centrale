import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTheme } from "../src/app/useTheme";
import Dialog from "../src/ui/Dialog";
import { TabPanel, Tabs } from "../src/ui/Tabs";
import StatusBadge from "../src/ui/StatusBadge";

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

function DialogHarness({ dirty }: { dirty: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      {open && (
        <Dialog
          label="Edit"
          className="drawer"
          dirty={dirty}
          onClose={() => setOpen(false)}
          onSubmit={() => {}}
        >
          {(close) => (
            <>
              <button type="button" onClick={close}>First</button>
              <button type="button">Last</button>
            </>
          )}
        </Dialog>
      )}
    </>
  );
}

function openDialog(dirty = false) {
  render(<DialogHarness dirty={dirty} />);
  const opener = screen.getByRole("button", { name: "Open" });
  opener.focus();
  fireEvent.click(opener);
  return opener;
}

describe("Dialog", () => {
  it("traps focus and returns it to the opener", () => {
    const opener = openDialog();
    const first = screen.getByRole("button", { name: "First" });
    const last = screen.getByRole("button", { name: "Last" });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    expect(last).toHaveFocus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(first).toHaveFocus();
    fireEvent.click(first);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("asks before discarding unsaved changes", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    openDialog(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(confirm).toHaveBeenCalledWith("Discard unsaved changes?"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    confirm.mockReturnValue(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

function TabsHarness() {
  const [active, setActive] = useState<"a" | "b">("a");
  return (
    <>
      <Tabs
        id="t"
        label="Test"
        active={active}
        onChange={setActive}
        items={[
          { key: "a", label: "A" },
          { key: "b", label: "B" },
        ]}
      />
      <TabPanel id="t" tab="a" active={active}>Panel A</TabPanel>
      <TabPanel id="t" tab="b" active={active}>Panel B</TabPanel>
    </>
  );
}

describe("Tabs", () => {
  it("moves with arrow keys and links each tab to its panel", () => {
    render(<TabsHarness />);
    const [a, b] = screen.getAllByRole("tab");
    for (const tab of [a, b]) {
      expect(document.getElementById(tab.getAttribute("aria-controls")!)).not.toBeNull();
    }
    fireEvent.keyDown(a, { key: "ArrowRight" });
    expect(b).toHaveFocus();
    expect(b).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("Panel B");
    fireEvent.keyDown(b, { key: "ArrowRight" });
    expect(a).toHaveFocus();
  });
});

describe("StatusBadge", () => {
  it("pairs the status text with an icon", () => {
    const { container } = render(<StatusBadge status="failed" />);
    expect(container).toHaveTextContent("failed");
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});

function ThemeHarness() {
  const { theme, toggle } = useTheme();
  return <button onClick={toggle}>{theme}</button>;
}

describe("theme", () => {
  it("follows the system until the user chooses", () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    render(<ThemeHarness />);
    expect(screen.getByRole("button")).toHaveTextContent("dark");
    expect(window.localStorage.getItem("centrale-theme")).toBeNull();
    fireEvent.click(screen.getByRole("button"));
    expect(window.localStorage.getItem("centrale-theme")).toBe("light");
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
  });
});
