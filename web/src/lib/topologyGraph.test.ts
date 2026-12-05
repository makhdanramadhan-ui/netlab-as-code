import { describe, expect, it } from "vitest";
import type { LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";
import {
  buildGraphElements,
  buildGraphStyle,
  computeAutoPositions,
  formatLinkLabel,
  formatPlatformLabel,
  hasAnyPresetPosition,
  hasPresetPositions,
  isRouterToRouterLink,
  measureNodeDimensions,
  resolveNodePositions,
  scalePresetPosition,
  unscalePresetPosition,
} from "./topologyGraph";

describe("topologyGraph", () => {
  const nodes: NodeStatus[] = [
    {
      name: "r1",
      kind: "linux",
      image: "frr",
      state: "running",
      management_ip: "172.20.20.2",
      platform: "frr",
      role: "router",
      position: { x: 430, y: 200 },
    },
    {
      name: "r3",
      kind: "mikrotik_ros",
      image: "vrnetlab/mikrotik_routeros:7.18.2",
      state: "running",
      management_ip: "172.20.20.4",
      platform: "routeros",
      role: "router",
      position: { x: 610, y: 305 },
    },
    {
      name: "h1",
      kind: "linux",
      image: "multitool",
      state: "running",
      management_ip: "172.20.20.6",
      platform: "host",
      role: "host",
      position: { x: 20, y: 40 },
    },
  ];

  const links: LinkStatus[] = [
    {
      id: "r1-eth1--r2-eth1",
      endpoints: [
        { node: "r1", interface: "eth1" },
        { node: "r2", interface: "eth1" },
      ],
      state: "up",
    },
    {
      id: "r1-eth3--h1-eth1",
      endpoints: [
        { node: "r1", interface: "eth3" },
        { node: "h1", interface: "eth1" },
      ],
      state: "down",
    },
  ];

  const neighbors: RouterNeighborSummary[] = [
    {
      router: "r1",
      full_count: 2,
      total_count: 2,
      neighbors: [],
    },
  ];

  it("maps nodes and links into Cytoscape elements with optional position hints", () => {
    expect(hasPresetPositions(nodes)).toBe(true);
    const elements = buildGraphElements(nodes, links, neighbors);
    expect(elements).toHaveLength(5);

    const r1 = elements.find((el) => el.group === "nodes" && el.data.id === "r1");
    expect(r1?.data.label).toBe("r1 (FRR)\n2/2 Full");
    expect(r1?.data.role).toBe("router");
    expect(r1?.data.platform).toBe("FRR");
    expect(r1?.position).toEqual({ x: 430, y: 200 });

    const r3 = elements.find((el) => el.group === "nodes" && el.data.id === "r3");
    expect(r3?.data.label).toBe("r3 (RouterOS)");
    expect(r3?.data.platform).toBe("RouterOS");

    const h1 = elements.find((el) => el.group === "nodes" && el.data.id === "h1");
    expect(h1?.data.role).toBe("host");
    expect(h1?.data.label).toBe("h1");

    const r1r2 = elements.find((el) => el.group === "edges" && el.data.id === "r1-eth1--r2-eth1");
    expect(r1r2?.data.state).toBe("up");
    expect(r1r2?.data.routerToRouter).toBe(true);
    expect(r1r2?.data.label).toBe("eth1 - eth1");
  });

  it("classifies router-to-router links and formats labels", () => {
    expect(isRouterToRouterLink(links[0]!)).toBe(true);
    expect(isRouterToRouterLink(links[1]!)).toBe(false);
    expect(formatLinkLabel(links[1]!)).toBe("eth3 - eth1");
  });

  it("renders switch nodes and port VLAN edge labels", () => {
    const swNodes: NodeStatus[] = [
      {
        name: "sw1",
        kind: "mikrotik_ros",
        image: "vrnetlab/mikrotik_routeros:7.18.2",
        state: "running",
        management_ip: "172.20.20.10",
        platform: "routeros",
        role: "switch",
        port_vlans: { ether3: "VLAN 10" },
      },
      { name: "h1", kind: "linux", image: "multitool", state: "running", management_ip: "172.20.20.6", platform: "host", role: "host" },
    ];
    const swLinks: LinkStatus[] = [
      {
        id: "sw1-ether3--h1-eth1",
        endpoints: [
          { node: "sw1", interface: "ether3" },
          { node: "h1", interface: "eth1" },
        ],
        state: "up",
      },
    ];
    const els = buildGraphElements(swNodes, swLinks, []);
    const sw = els.find((el) => el.group === "nodes" && el.data.id === "sw1");
    expect(sw?.data.role).toBe("switch");
    expect(sw?.data.label).toBe("sw1 (RouterOS)\nSwitch");
    const edge = els.find((el) => el.group === "edges" && el.data.id === "sw1-ether3--h1-eth1");
    expect(edge?.data.label).toBe("ether3 (VLAN 10)");
  });

  it("renders Cisco IOS platform labels", () => {
    expect(formatPlatformLabel("cisco_ios")).toBe("Cisco IOS");
    const ciscoNodes: NodeStatus[] = [
      {
        name: "r3",
        kind: "cisco_iol",
        image: "cisco_iol:local-licensed",
        state: "running",
        management_ip: "172.20.20.13",
        platform: "cisco_ios",
        role: "router",
      },
    ];
    const els = buildGraphElements(ciscoNodes, [], []);
    const r3 = els.find((el) => el.group === "nodes" && el.data.id === "r3");
    expect(r3?.data.platform).toBe("Cisco IOS");
    expect(r3?.data.label).toBe("r3 (Cisco IOS)");
  });

  it("builds theme-specific Cytoscape stylesheets for dark and light modes", () => {
    const darkStyle = buildGraphStyle("dark");
    const lightStyle = buildGraphStyle("light");
    const darkEdge = darkStyle.find((rule) => rule.selector === "edge");
    const lightEdge = lightStyle.find((rule) => rule.selector === "edge");

    expect(darkEdge?.style).toMatchObject({
      color: "#cbd5e1",
      "text-background-color": "#0f172a",
    });
    expect(lightEdge?.style).toMatchObject({
      color: "#0f172a",
      "text-background-color": "#ffffff",
    });
  });

  it("keeps AP node labels compact so they do not overflow their box", () => {
    const apNodes: NodeStatus[] = [
      {
        name: "ap1",
        kind: "linux",
        image: "openwrt",
        state: "running",
        management_ip: "172.20.20.11",
        platform: "openwrt",
        role: "ap",
        ssids: [
          {
            name: "Corp-Users",
            vlan_id: 10,
            security: "wpa2-psk",
            radios: ["radio0"],
            guest_isolation: false,
          },
          {
            name: "Corp-Guest",
            vlan_id: 30,
            security: "wpa2-psk",
            radios: ["radio0"],
            guest_isolation: true,
          },
        ],
      },
    ];
    const els = buildGraphElements(apNodes, [], []);
    const ap = els.find((el) => el.group === "nodes" && el.data.id === "ap1");
    expect(ap?.data.label).toBe("ap1 (OpenWrt)\n2 SSIDs");
  });

  it("derives node dimensions from label content with consistent padding", () => {
    const swSize = measureNodeDimensions("sw1 (RouterOS)\nSwitch", "switch");
    const apSize = measureNodeDimensions("ap1 (OpenWrt)\n2 SSIDs", "ap");
    const r1Size = measureNodeDimensions("r1 (FRR)\n2/2 Full", "router");
    const r3Size = measureNodeDimensions("r3 (RouterOS)\n2/2 Full", "router");
    const hostSize = measureNodeDimensions("h1", "host");
    const branchHostSize = measureNodeDimensions("h_br1", "host");

    expect(swSize.width).toBeGreaterThan(r1Size.width);
    expect(apSize.width).toBeGreaterThan(r1Size.width);
    expect(r3Size.width).toBeGreaterThan(r1Size.width);
    expect(swSize.height).toBe(r1Size.height);
    expect(swSize.height).toBeGreaterThan(hostSize.height);
    expect(branchHostSize.width).toBeGreaterThanOrEqual(hostSize.width);
  });

  it("computes non-overlapping layered positions for labs without preset positions", () => {
    const branchNodes: NodeStatus[] = [
      { name: "core1", kind: "linux", image: "frr", state: "not_found", management_ip: null, platform: "frr", role: "router" },
      { name: "br1", kind: "linux", image: "frr", state: "not_found", management_ip: null, platform: "frr", role: "router" },
      { name: "br2", kind: "linux", image: "frr", state: "not_found", management_ip: null, platform: "frr", role: "router" },
      { name: "br3", kind: "mikrotik_ros", image: "ros", state: "not_found", management_ip: null, platform: "routeros", role: "router" },
      { name: "h_br1", kind: "linux", image: "mt", state: "not_found", management_ip: null, platform: "host", role: "host" },
      { name: "h_br2", kind: "linux", image: "mt", state: "not_found", management_ip: null, platform: "host", role: "host" },
      { name: "h_br3", kind: "linux", image: "mt", state: "not_found", management_ip: null, platform: "host", role: "host" },
    ];
    const branchLinks: LinkStatus[] = [
      { id: "c-b1", endpoints: [{ node: "core1", interface: "eth1" }, { node: "br1", interface: "eth1" }], state: "unknown" },
      { id: "c-b2", endpoints: [{ node: "core1", interface: "eth2" }, { node: "br2", interface: "eth1" }], state: "unknown" },
      { id: "c-b3", endpoints: [{ node: "core1", interface: "eth3" }, { node: "br3", interface: "ether2" }], state: "unknown" },
      { id: "b1-h1", endpoints: [{ node: "br1", interface: "eth2" }, { node: "h_br1", interface: "eth1" }], state: "unknown" },
      { id: "b2-h2", endpoints: [{ node: "br2", interface: "eth2" }, { node: "h_br2", interface: "eth1" }], state: "unknown" },
      { id: "b3-h3", endpoints: [{ node: "br3", interface: "ether3" }, { node: "h_br3", interface: "eth1" }], state: "unknown" },
    ];
    expect(hasPresetPositions(branchNodes)).toBe(false);
    const pos = computeAutoPositions(branchNodes, branchLinks);
    expect(pos.size).toBe(7);
    expect(pos.get("core1")!.x).toBeLessThan(pos.get("br1")!.x);
    expect(pos.get("br1")!.x).toBeLessThan(pos.get("h_br1")!.x);
    expect(pos.get("br1")!.y).not.toBe(pos.get("br2")!.y);
    expect(pos.get("br2")!.y).not.toBe(pos.get("br3")!.y);
  });

  it("unscales dragged coordinates and resolves partial preset positions", () => {
    const original = { x: 200, y: 120 };
    const scaled = scalePresetPosition(original);
    expect(unscalePresetPosition(scaled)).toEqual(original);

    const partialNodes: NodeStatus[] = [
      {
        name: "core1",
        kind: "linux",
        image: "frr",
        state: "stopped",
        management_ip: null,
        platform: "frr",
        role: "router",
        position: { x: 250, y: 150 },
      },
      {
        name: "br1",
        kind: "linux",
        image: "frr",
        state: "stopped",
        management_ip: null,
        platform: "frr",
        role: "router",
      },
    ];
    const partialLinks: LinkStatus[] = [
      {
        id: "c-b1",
        endpoints: [
          { node: "core1", interface: "eth1" },
          { node: "br1", interface: "eth1" },
        ],
        state: "unknown",
      },
    ];
    expect(hasPresetPositions(partialNodes)).toBe(false);
    expect(hasAnyPresetPosition(partialNodes)).toBe(true);
    const resolved = resolveNodePositions(partialNodes, partialLinks);
    expect(resolved.get("core1")).toEqual(scalePresetPosition({ x: 250, y: 150 }));
    expect(resolved.get("br1")).toBeDefined();
  });
});
