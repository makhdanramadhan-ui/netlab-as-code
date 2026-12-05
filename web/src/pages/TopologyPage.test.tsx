import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiClientError } from "../api/client";
import type { StateSnapshotEvent } from "../api/types";
import { TopologyPage } from "./TopologyPage";

vi.mock("../components/TopologyGraph", () => ({
  TopologyGraph: () => <div data-testid="topology-graph-mock" />,
}));

function makeSnapshot(withPositions: boolean): StateSnapshotEvent {
  return {
    running: false,
    nodes: [
      {
        name: "r1",
        kind: "linux",
        image: "frr",
        state: "stopped",
        management_ip: "172.20.20.2",
        platform: "frr",
        role: "router",
        position: withPositions ? { x: 200, y: 120 } : null,
      },
      {
        name: "h1",
        kind: "linux",
        image: "multitool",
        state: "stopped",
        management_ip: "172.20.20.3",
        platform: "host",
        role: "host",
        position: null,
      },
    ],
    links: [],
    neighbors: [],
  };
}

describe("TopologyPage layout controls", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("disables Reset layout when no positions are saved", () => {
    vi.spyOn(api, "getRouterInterfaces").mockResolvedValue({
      router: "r1",
      router_id: "10.255.0.1",
      loopback: "10.255.0.1/32",
      interfaces: [],
    });

    render(
      <TopologyPage
        activeLabName="branch"
        snapshot={makeSnapshot(false)}
        loading={false}
        error={null}
        theme="dark"
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const resetBtn = screen.getByRole("button", { name: "Reset layout" }) as HTMLButtonElement;
    expect(resetBtn.disabled).toBe(true);
  });

  it("confirms and deletes saved positions on Reset layout", async () => {
    vi.spyOn(api, "getRouterInterfaces").mockResolvedValue({
      router: "r1",
      router_id: "10.255.0.1",
      loopback: "10.255.0.1/32",
      interfaces: [],
    });
    const deleteSpy = vi.spyOn(api, "deleteLabPositions").mockResolvedValue(undefined);
    const onRefresh = vi.fn().mockResolvedValue(undefined);

    render(
      <TopologyPage
        activeLabName="branch"
        snapshot={makeSnapshot(true)}
        loading={false}
        error={null}
        theme="dark"
        onRefresh={onRefresh}
      />,
    );

    const resetBtn = screen.getByRole("button", { name: "Reset layout" }) as HTMLButtonElement;
    expect(resetBtn.disabled).toBe(false);

    fireEvent.click(resetBtn);
    const confirmBtn = screen.getByRole("button", { name: "Confirm reset" });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("branch");
      expect(onRefresh).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByTestId("layout-status").textContent).toBe("Layout reset");
  });

  it("surfaces API error envelope message when Reset layout fails", async () => {
    vi.spyOn(api, "getRouterInterfaces").mockResolvedValue({
      router: "r1",
      router_id: "10.255.0.1",
      loopback: "10.255.0.1/32",
      interfaces: [],
    });
    vi.spyOn(api, "deleteLabPositions").mockRejectedValue(
      new ApiClientError(404, "lab_not_found", "Lab 'branch' not found"),
    );

    render(
      <TopologyPage
        activeLabName="branch"
        snapshot={makeSnapshot(true)}
        loading={false}
        error={null}
        theme="dark"
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Reset layout" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm reset" }));

    await waitFor(() => {
      expect(screen.getByTestId("layout-status").textContent).toBe("Lab 'branch' not found");
    });
  });
});
