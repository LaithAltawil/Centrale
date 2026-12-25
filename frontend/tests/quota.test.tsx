import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Provider, Quota } from "../src/api/types";
import { QuotaPanel, QuotaSummary } from "../src/features/quota/QuotaPanel";
import { levelOf, percentLeft, resetsIn } from "../src/features/quota/quota";

const quota = (...remaining: number[]): Quota => ({
  source: "query",
  checked: new Date().toISOString(),
  windows: remaining.map((r, i) => ({
    group: "Gemini Models",
    period: i ? "weekly" : "5h",
    remaining: r,
    resets_at: null,
  })),
});
const provider = (id: string, extra: Partial<Provider> = {}): Provider => ({
  id,
  installed: true,
  available: true,
  auth: "",
  details: "",
  models: [],
  ...extra,
});

describe("remaining allowance", () => {
  it("summarises the limit that runs out first and opens usage", () => {
    const open = vi.fn();
    render(
      <QuotaSummary
        providers={[
          provider("agy", { quota: quota(0.99, 0.129) }),
          provider("codex", { auth_type: "api_key" }),
          provider("claude", { available: false, quota: quota(0.5) }),
        ]}
        onOpen={open}
      />,
    );
    const meters = screen.getAllByRole("meter");
    expect(meters).toHaveLength(1);
    expect(meters[0]).toHaveAttribute("aria-valuenow", "12");
    expect(screen.getByLabelText("Low:")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("quota-summary"));
    expect(open).toHaveBeenCalled();
  });

  it("shows every limit, and says so when a provider reports none", () => {
    render(
      <QuotaPanel
        providers={[
          provider("agy", { quota: quota(1, 0) }),
          provider("codex", { auth_type: "api_key" }),
        ]}
      />,
    );
    expect(screen.getAllByRole("meter")).toHaveLength(2);
    expect(screen.getByLabelText("Used up:")).toBeInTheDocument();
    expect(screen.getByText(/no allowance to show/)).toBeInTheDocument();
  });

  it("never rounds up and formats resets", () => {
    const w = quota(0.209).windows[0];
    expect([percentLeft(w), levelOf(w)]).toEqual([20, "low"]);
    const at = (minutes: number) => new Date(minutes * 60000).toISOString();
    expect(resetsIn(at(1500), 0)).toBe("resets in 1d 1h");
    expect(resetsIn(at(95), 0)).toBe("resets in 1h 35m");
    expect(resetsIn(at(0), 0)).toBe("reset due");
    expect(resetsIn("nonsense", 0)).toBe("");
  });
});
