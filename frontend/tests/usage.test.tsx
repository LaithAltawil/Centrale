import type { ReactNode } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Usage from "../src/features/usage/Usage";
import { resetDesktopConfigForTest } from "../src/api/desktop";
import type { UsageSummary } from "../src/api/types";

vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children: ReactNode }) => (
    <div data-testid="recharts-container">{children}</div>
  ),
  BarChart: ({ children }: { children: ReactNode }) => (
    <div data-testid="recharts-barchart">{children}</div>
  ),
  Bar: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Tooltip: () => null,
  Legend: () => null,
  CartesianGrid: () => null,
}));

function makeSummary(days: number): UsageSummary {
  return {
    days,
    since: "2026-11-24T00:00:00.000Z",
    measured: {
      input_tokens: 1000,
      output_tokens: 234,
      total_tokens: 1234,
      entries: 3,
    },
    estimated: {
      input_tokens: 4000,
      output_tokens: 567,
      total_tokens: 4567,
      entries: 2,
    },
    by_provider: [
      {
        provider: "codex",
        measured_input_tokens: 1000,
        measured_output_tokens: 234,
        measured_tokens: 1234,
        measured_entries: 3,
        estimated_input_tokens: 4000,
        estimated_output_tokens: 567,
        estimated_tokens: 4567,
        estimated_entries: 2,
        entries: 5,
      },
    ],
    by_model: [
      {
        provider: "codex",
        model: "gpt-6-luna",
        measured_input_tokens: 1000,
        measured_output_tokens: 234,
        measured_tokens: 1234,
        measured_entries: 3,
        estimated_input_tokens: 4000,
        estimated_output_tokens: 567,
        estimated_tokens: 4567,
        estimated_entries: 2,
        entries: 5,
      },
    ],
    by_day: [
      {
        day: "2026-12-23",
        measured_input_tokens: 1000,
        measured_output_tokens: 234,
        measured_tokens: 1234,
        measured_entries: 3,
        estimated_input_tokens: 4000,
        estimated_output_tokens: 567,
        estimated_tokens: 4567,
        estimated_entries: 2,
        entries: 5,
      },
    ],
  };
}

describe("Usage", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    resetDesktopConfigForTest();
    fetchMock.mockReset();
    fetchMock.mockImplementation((input) => {
      const url = String(input);
      const match = /days=(\d+)/.exec(url);
      const days = match ? Number(match[1]) : 30;
      return Promise.resolve(
        new Response(JSON.stringify(makeSummary(days)), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("displays measured and estimated token totals separately without summing", async () => {
    render(<Usage />);

    const measuredCard = await screen.findByTestId("usage-measured");
    const estimatedCard = screen.getByTestId("usage-estimated");

    expect(measuredCard).toHaveTextContent((1234).toLocaleString());
    expect(measuredCard).toHaveTextContent("3 entries");
    expect(measuredCard).not.toHaveTextContent((5801).toLocaleString());

    expect(estimatedCard).toHaveTextContent((4567).toLocaleString());
    expect(estimatedCard).toHaveTextContent("2 entries");
    expect(estimatedCard).not.toHaveTextContent((5801).toLocaleString());

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/usage?days=30",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("re-queries /api/usage with updated days when Date range changes", async () => {
    render(<Usage />);

    await screen.findByTestId("usage-measured");
    fetchMock.mockClear();

    fireEvent.change(screen.getByLabelText("Date range"), {
      target: { value: "90" },
    });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/usage?days=90",
        expect.objectContaining({ method: "GET" }),
      );
    });
    expect(await screen.findByText(/Window: last 90 days/)).toBeInTheDocument();
  });
});
