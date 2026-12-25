import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProviderPanel from "../src/features/providers/ProviderPanel";
import { installFakeBackend, makeState } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

describe("ProviderPanel", () => {
  it("shows status and only offers actions the provider supports", () => {
    render(<ProviderPanel providers={makeState().providers} busy={false} post={vi.fn()} />);
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Setup required")).toBeInTheDocument();
    expect(screen.getByText("Managed by Centrale")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install locally" })).not.toBeInTheDocument();
    expect(screen.getByTestId("provider-caps-codex")).toHaveTextContent("Read-only");
  });

  it("explains the API key when an account login is not supported", () => {
    const [codex, claude] = makeState().providers;
    const blocked = { available: false, policy_blocked: true, installed: true, can_login: false };
    render(
      <ProviderPanel
        providers={[{ ...codex, ...blocked }, { ...claude, ...blocked }]}
        busy={false}
        post={vi.fn()}
      />,
    );
    expect(screen.getAllByText("API key needed")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.getByTestId("claude-setup")).toHaveTextContent("ANTHROPIC_API_KEY");
    expect(screen.getByTestId("claude-setup")).not.toHaveTextContent("Install Claude Code");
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
