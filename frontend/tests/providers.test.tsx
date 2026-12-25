import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProviderPanel from "../src/features/providers/ProviderPanel";
import { installFakeBackend, makeState } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

describe("ProviderPanel", () => {
  it("shows status and only offers actions the provider supports", () => {
    render(<ProviderPanel providers={makeState().providers} busy={false} post={vi.fn()} />);
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Manual only")).toBeInTheDocument();
    expect(screen.getByText("Managed by Centrale")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install locally" })).not.toBeInTheDocument();
    expect(screen.getByTestId("provider-caps-codex")).toHaveTextContent("Read-only");
  });

  it("asks before signing in and posts approval", async () => {
    const backend = installFakeBackend();
    const post = vi.fn(async () => {});
    render(<ProviderPanel providers={backend.state.providers} busy={false} post={post} />);
    backend.confirm.mockReturnValueOnce(false);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(backend.confirm).toHaveBeenCalledTimes(1));
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("providers/codex/login", { approved: true }));
    fireEvent.click(screen.getByRole("button", { name: "Check providers" }));
    expect(post).toHaveBeenCalledWith("refresh");
  });
});
