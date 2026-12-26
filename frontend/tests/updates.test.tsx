import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UpdateNotice, UpdateSettings } from "../src/features/updates/Updates";
import { installFakeBackend } from "./fakeBackend";

const url = "https://github.com/LaithAltawil/Centrale/releases/tag/v0.9.1";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("new versions", () => {
  it("asks GitHub only after the user chose it", async () => {
    const { routes, find } = installFakeBackend();
    routes["GET updates"] = { current: "0.9.0", latest: "0.9.1", url };
    const first = render(<UpdateNotice />);
    expect(find("GET", "updates")).toHaveLength(0);
    first.unmount();

    const settings = render(<UpdateSettings />);
    expect(find("GET", "updates")).toHaveLength(0);
    fireEvent.click(screen.getByLabelText("Also check when Centrale opens"));
    settings.unmount();

    render(<UpdateNotice />);
    expect(await screen.findByRole("link", { name: /See what changed/ })).toHaveAttribute("href", url);
    expect(find("GET", "updates")).toHaveLength(1);
  });

  it("says when there is nothing newer", async () => {
    const { routes } = installFakeBackend();
    routes["GET updates"] = { current: "0.9.0", latest: "0.9.0", url: "" };
    render(<UpdateSettings />);
    fireEvent.click(screen.getByRole("button", { name: "Check for a new version" }));
    expect(await screen.findByText(/No newer version found/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
