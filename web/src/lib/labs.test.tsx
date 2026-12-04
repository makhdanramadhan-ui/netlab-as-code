import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { LabSummary } from "../api/types";
import { Sidebar } from "../components/Sidebar";
import {
  formatLabSourceLabel,
  MAX_IMPORT_BYTES,
  shouldShowOnboarding,
  splitLabsByCategory,
  validateImportForm,
  validateLabName,
} from "./labs";

describe("labs helpers", () => {
  it("validates lab names against backend rules", () => {
    expect(validateLabName("")).toBe("Lab name is required.");
    expect(validateLabName("BadName")).toContain("lowercase");
    expect(validateLabName("1abc")).toContain("lowercase");
    expect(validateLabName("a")).toContain("2-32");
    expect(validateLabName("campus-core-01")).toBeNull();
  });

  it("validates import form fields and file constraints", () => {
    const empty = validateImportForm({ name: "", kind: "pkt", files: [] });
    expect(empty.name).toBeDefined();
    expect(empty.files).toBeDefined();

    const wrongExt = validateImportForm({
      name: "campus-1",
      kind: "pkt",
      files: [new File(["data"], "router.cfg", { type: "text/plain" })],
    });
    expect(wrongExt.name).toBeUndefined();
    expect(wrongExt.files).toContain(".pkt");

    const validPkt = validateImportForm({
      name: "campus-1",
      kind: "pkt",
      files: [new File(["pkt"], "branch.pkt", { type: "application/octet-stream" })],
    });
    expect(validPkt).toEqual({});

    const validConfigs = validateImportForm({
      name: "campus-2",
      kind: "configs",
      files: [
        new File(["hostname r1"], "r1.cfg", { type: "text/plain" }),
        new File(["hostname sw1"], "sw1.txt", { type: "text/plain" }),
      ],
    });
    expect(validConfigs).toEqual({});

    const oversized = new File(["x"], "huge.pkt");
    Object.defineProperty(oversized, "size", { value: MAX_IMPORT_BYTES + 1 });
    const tooBig = validateImportForm({
      name: "campus-3",
      kind: "pkt",
      files: [oversized],
    });
    expect(tooBig.files).toContain("20 MB");
  });

  it("computes onboarding visibility from active lab and dismissal", () => {
    expect(shouldShowOnboarding(null, false)).toBe(true);
    expect(shouldShowOnboarding({ name: "sample", running: false }, false)).toBe(true);
    expect(shouldShowOnboarding({ name: "sample", running: true }, false)).toBe(false);
    expect(shouldShowOnboarding({ name: "sample", running: false }, true)).toBe(false);
  });

  it("labels example labs and splits categories", () => {
    const labs: LabSummary[] = [
      {
        name: "sample",
        title: "Sample",
        description: "Demo",
        example: true,
        source: "example",
        nodes: 11,
        links: 11,
        running: true,
        active: true,
        has_import_report: false,
      },
      {
        name: "campus",
        title: "Campus",
        description: "Imported",
        example: false,
        source: "imported",
        nodes: 4,
        links: 3,
        running: false,
        active: false,
        has_import_report: true,
      },
    ];
    expect(formatLabSourceLabel(labs[0]!)).toBe("Example");
    expect(formatLabSourceLabel(labs[1]!)).toBe("Imported");
    const { examples, userLabs } = splitLabsByCategory(labs);
    expect(examples.map((l) => l.name)).toEqual(["sample"]);
    expect(userLabs.map((l) => l.name)).toEqual(["campus"]);
  });
});

describe("Sidebar lab switcher", () => {
  it("renders active lab state and triggers switch callback", () => {
    const onSwitchLab = vi.fn();
    const labs: LabSummary[] = [
      {
        name: "sample",
        title: "Sample",
        description: "Main demo",
        example: true,
        source: "example",
        nodes: 11,
        links: 11,
        running: true,
        active: true,
        has_import_report: false,
      },
      {
        name: "branch",
        title: "Branch",
        description: "Branch demo",
        example: true,
        source: "example",
        nodes: 5,
        links: 4,
        running: false,
        active: false,
        has_import_report: false,
      },
    ];

    render(
      <Sidebar
        activeRoute="/topology"
        onNavigate={vi.fn()}
        labs={labs}
        activeLabName="sample"
        activeLabRunning={true}
        switchingLab={false}
        onSwitchLab={onSwitchLab}
        wsState="connected"
        theme="dark"
        onToggleTheme={vi.fn()}
        drawerOpen={false}
        onCloseDrawer={vi.fn()}
      />,
    );

    const select = screen.getByLabelText("Switch active lab") as HTMLSelectElement;
    expect(select.value).toBe("sample");
    fireEvent.change(select, { target: { value: "branch" } });
    expect(onSwitchLab).toHaveBeenCalledWith("branch");
  });
});
