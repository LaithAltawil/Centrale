import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TeamAdvisor from "../src/features/advisor/TeamAdvisor";
import { installFakeBackend } from "./fakeBackend";

afterEach(() => vi.unstubAllGlobals());

describe("TeamAdvisor", () => {
  it("builds a local recommendation and saves the team", async () => {
    const backend = installFakeBackend();
    backend.routes["POST suggest"] = {
      members: ["coder"],
      reviewer: "",
      reasons: { coder: "Writes code" },
    };
    const accept = vi.fn();
    render(
      <TeamAdvisor
        state={backend.state}
        project=""
        objective="Fix bug"
        accept={accept}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: /Build recommendation/ }),
    );
    expect(await screen.findByText("Writes code")).toBeInTheDocument();
    expect(backend.confirm).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Model for coder")).toHaveValue("codex");
    fireEvent.click(
      screen.getByRole("button", { name: "Save and select team" }),
    );
    await waitFor(() => expect(accept).toHaveBeenCalled());
    const put = backend.calls.find((c) => c.method === "PUT")!;
    expect(put.body).toMatchObject({
      members: ["coder"],
      budget: 60000,
      assignments: { coder: "codex" },
    });
  });

  it("requires confirmation before using a provider advisor", async () => {
    const backend = installFakeBackend();
    backend.confirm.mockReturnValue(false);
    render(
      <TeamAdvisor
        state={backend.state}
        project=""
        objective="Fix bug"
        accept={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByLabelText("Team advisor"), {
      target: { value: "codex" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: /Build recommendation/ }),
    );
    await waitFor(() => expect(backend.confirm).toHaveBeenCalled());
    expect(backend.find("POST", "suggest")).toHaveLength(0);
  });

  it("leaves auto agents to Strengths unless the user pins a model", async () => {
    const backend = installFakeBackend();
    backend.state.agents[0].model = "auto";
    backend.routes["POST suggest"] = {
      members: ["coder"],
      reviewer: "",
      reasons: { coder: "Writes code" },
    };
    const accept = vi.fn();
    render(
      <TeamAdvisor
        state={backend.state}
        project=""
        objective="Fix bug"
        accept={accept}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: /Build recommendation/ }),
    );
    const select = await screen.findByLabelText("Model for coder");
    expect(select).toHaveDisplayValue("Auto · now Codex default");
    const save = screen.getByRole("button", { name: "Save and select team" });
    fireEvent.click(save);
    await waitFor(() => expect(accept).toHaveBeenCalled());
    const puts = () => backend.calls.filter((c) => c.method === "PUT");
    expect(puts()[0].body).toMatchObject({ assignments: {} });
    expect((puts()[0].body as { assignments: object }).assignments).toEqual({});

    fireEvent.click(
      screen.getByRole("button", { name: /Build recommendation/ }),
    );
    fireEvent.change(await screen.findByLabelText("Model for coder"), {
      target: { value: "codex" },
    });
    expect(
      screen.getByText("This fixed model overrides Strengths."),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Save and select team" }),
    );
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1].body).toMatchObject({ assignments: { coder: "codex" } });
  });
});
