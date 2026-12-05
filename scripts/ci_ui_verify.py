import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import ConsoleMessage, Page, sync_playwright

DASHBOARD_HOST = os.environ.get("NETLAB_HOST", "127.0.0.1").strip() or "127.0.0.1"
DASHBOARD_PORT = os.environ.get("NETLAB_PORT", "8080").strip() or "8080"
BASE_URL = f"http://{DASHBOARD_HOST}:{DASHBOARD_PORT}"
ARTIFACTS_DIR = Path("artifacts")


def _wait_ready(timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/lab", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("Dashboard server failed to become ready")


def _wait_primary_path_ready(timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/routers/r1/routes", timeout=3.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                entries = data.get("routes", {}).get("10.1.4.0/24", [])
                if any(
                    entry.get("selected")
                    and any(
                        nh.get("active") and nh.get("ip") == "10.0.0.1"
                        for nh in entry.get("nexthops", [])
                    )
                    for entry in entries
                ):
                    return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("Primary path via 10.0.0.1 did not recover before chaos run")


def _attach_error_listeners(page: Page, errors: list[str]) -> None:
    def on_console(msg: ConsoleMessage) -> None:
        if msg.type == "error":
            errors.append(f"console.error: {msg.text}")

    def on_pageerror(err: Exception) -> None:
        errors.append(f"pageerror: {err}")

    def on_response(resp) -> None:
        if resp.status == 404:
            errors.append(f"http.404: {resp.url}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)


def _assert_no_horizontal_overflow(page: Page, label: str) -> None:
    dims = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            innerWidth: window.innerWidth,
        })"""
    )
    if dims["scrollWidth"] > dims["innerWidth"]:
        raise AssertionError(
            f"Horizontal overflow on {label}: "
            f"scrollWidth={dims['scrollWidth']} > innerWidth={dims['innerWidth']}"
        )


def _assert_sidebar_full_height(page: Page, label: str) -> None:
    dims = page.evaluate(
        """() => {
            const sidebar = document.querySelector('#primary-sidebar');
            const rect = sidebar ? sidebar.getBoundingClientRect() : null;
            return {
                sidebarHeight: rect ? Math.round(rect.height) : 0,
                docHeight: document.documentElement.scrollHeight,
            };
        }"""
    )
    if dims["sidebarHeight"] + 1 < dims["docHeight"]:
        raise AssertionError(
            f"Sidebar shorter than document on {label}: "
            f"sidebarHeight={dims['sidebarHeight']} < docHeight={dims['docHeight']}"
        )


def _assert_inspector_tables_fit(page: Page, label: str) -> None:
    overflows = page.evaluate(
        """() => {
            const panel = document.querySelector('.inspector-panel');
            if (!panel) return [];
            const pRect = panel.getBoundingClientRect();
            const bad = [];
            panel.querySelectorAll('.table-wrap').forEach((wrap) => {
                const tbl = wrap.querySelector('table');
                if (!tbl) return;
                const tRect = tbl.getBoundingClientRect();
                if (tbl.scrollWidth > wrap.clientWidth + 1 || tRect.right > pRect.right + 1) {
                    bad.push({
                        tableScrollWidth: tbl.scrollWidth,
                        wrapClientWidth: wrap.clientWidth,
                        tableRight: Math.round(tRect.right),
                        panelRight: Math.round(pRect.right),
                    });
                }
            });
            return bad;
        }"""
    )
    if overflows:
        raise AssertionError(f"Inspector table overflows panel on {label}: {overflows}")


def _assert_graph_edge_labels_clear(page: Page, label: str) -> None:
    overlaps = page.evaluate(
        """() => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            if (!cy) return [{ error: 'missing cytoscape instance' }];
            const zoom = cy.zoom();
            const nodeBoxes = cy.nodes().map((n) => ({
                id: n.id(),
                bb: n.renderedBoundingBox({ includeLabels: false }),
            }));
            const edgeBoxes = cy.edges().map((e) => {
                const mid = e.renderedMidpoint();
                const text = String(e.data('displayLabel') || e.data('label') || '');
                const offsetY = (Number(e.data('labelOffsetY')) || 0) * zoom;
                const fontSize = (parseFloat(e.style('font-size')) || 18) * zoom;
                const maxW = (parseFloat(e.style('text-max-width')) || 130) * zoom;
                const linesRaw = text.split('\\n');
                const longest = Math.max(...linesRaw.map((l) => l.length), 1);
                const singleW = longest * fontSize * 0.56;
                const estW = Math.min(singleW, maxW) + 8 * zoom;
                const lines = Math.max(linesRaw.length, Math.ceil(singleW / maxW));
                const estH = lines * fontSize * 1.2 + 8 * zoom;
                const cyMidY = mid.y + offsetY;
                return {
                    id: e.id(),
                    bb: {
                        x1: mid.x - estW / 2,
                        x2: mid.x + estW / 2,
                        y1: cyMidY - estH / 2,
                        y2: cyMidY + estH / 2,
                    },
                };
            });
            const hits = [];
            const overlapsBox = (a, b) =>
                a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;
            for (let i = 0; i < nodeBoxes.length; i++) {
                for (let j = i + 1; j < nodeBoxes.length; j++) {
                    if (overlapsBox(nodeBoxes[i].bb, nodeBoxes[j].bb)) {
                        hits.push({ nodeA: nodeBoxes[i].id, nodeB: nodeBoxes[j].id });
                    }
                }
            }
            for (const e of edgeBoxes) {
                for (const n of nodeBoxes) {
                    if (overlapsBox(e.bb, n.bb)) {
                        hits.push({ edge: e.id, node: n.id });
                    }
                }
            }
            for (let i = 0; i < edgeBoxes.length; i++) {
                for (let j = i + 1; j < edgeBoxes.length; j++) {
                    if (overlapsBox(edgeBoxes[i].bb, edgeBoxes[j].bb)) {
                        hits.push({ edgeA: edgeBoxes[i].id, edgeB: edgeBoxes[j].id });
                    }
                }
            }
            return hits;
        }"""
    )
    if overlaps:
        raise AssertionError(f"Graph edge label overlaps on {label}: {overlaps}")


def _assert_graph_readability(
    page: Page,
    label: str,
    min_node_px: float = 11.0,
    max_node_px: float = 18.0,
    min_edge_px: float = 9.0,
    min_coverage_w: float = 0.70,
) -> None:
    metrics = page.evaluate(
        """() => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            if (!cy || cy.nodes().length === 0 || cy.edges().length === 0) {
                return null;
            }
            const zoom = cy.zoom();
            const bb = cy.elements().renderedBoundingBox({ includeLabels: false });
            const nodeFontPx = (parseFloat(cy.nodes().first().style('font-size')) || 0) * zoom;
            const edgeFontPx = (parseFloat(cy.edges().first().style('font-size')) || 0) * zoom;
            const coverageW = el.clientWidth > 0 ? bb.w / el.clientWidth : 0;
            return {
                zoom: Number(zoom.toFixed(4)),
                nodeFontPx: Number(nodeFontPx.toFixed(2)),
                edgeFontPx: Number(edgeFontPx.toFixed(2)),
                coverageW: Number(coverageW.toFixed(3)),
            };
        }"""
    )
    if not metrics:
        raise AssertionError(f"Missing Cytoscape graph metrics on {label}")
    if metrics["nodeFontPx"] < min_node_px:
        raise AssertionError(
            f"Node labels too small on {label}: {metrics['nodeFontPx']}px < {min_node_px}px"
        )
    if metrics["nodeFontPx"] > max_node_px + 0.05:
        raise AssertionError(
            f"Node labels too large on {label}: {metrics['nodeFontPx']}px > {max_node_px}px"
        )
    if metrics["edgeFontPx"] < min_edge_px:
        raise AssertionError(
            f"Edge labels too small on {label}: {metrics['edgeFontPx']}px < {min_edge_px}px"
        )
    if metrics["coverageW"] < min_coverage_w:
        raise AssertionError(
            f"Graph width coverage too low on {label}: {metrics['coverageW']} < {min_coverage_w}"
        )


def _assert_cytoscape_graph(page: Page, expected_theme: str, expected_nodes: int) -> None:
    state = page.evaluate(
        """() => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            return {
                theme: document.documentElement.getAttribute('data-theme'),
                nodes: cy ? cy.nodes().length : -1,
                edges: cy ? cy.edges().length : -1,
            };
        }"""
    )
    if state["theme"] != expected_theme:
        raise AssertionError(f"Expected theme {expected_theme}, got {state['theme']}")
    if state["nodes"] != expected_nodes or state["edges"] <= 0:
        raise AssertionError(
            f"Expected {expected_nodes} nodes and >0 edges in {expected_theme} theme, got {state}"
        )


def _assert_drag_persist_and_reset(page: Page, node_id: str, expected_nodes: int) -> None:
    reset_btn = page.get_by_role("button", name="Reset layout", exact=True)
    reset_btn.wait_for(timeout=5000)
    if not reset_btn.is_disabled():
        raise AssertionError("Expected Reset layout to be disabled before dragging")

    coords = page.evaluate(
        """(nodeId) => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            if (!cy || !el) return null;
            const node = cy.getElementById(nodeId);
            if (!node || node.length === 0) return null;
            const rect = el.getBoundingClientRect();
            const rpos = node.renderedPosition();
            const mpos = node.position();
            return {
                screenX: rect.left + rpos.x,
                screenY: rect.top + rpos.y,
                modelX: mpos.x,
                modelY: mpos.y,
            };
        }""",
        node_id,
    )
    if not coords:
        raise AssertionError(f"Could not locate node '{node_id}' on graph")

    page.mouse.move(coords["screenX"], coords["screenY"])
    page.mouse.down()
    page.mouse.move(coords["screenX"] + 60, coords["screenY"] + 40, steps=8)
    page.mouse.up()

    status = page.locator('[data-testid="layout-status"]')
    status.wait_for(timeout=10000)
    page.get_by_text("Layout saved", exact=True).wait_for(timeout=10000)

    dragged_pos = page.evaluate(
        """(nodeId) => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            const node = cy && cy.getElementById(nodeId);
            return node ? node.position() : null;
        }""",
        node_id,
    )
    if not dragged_pos or (
        abs(dragged_pos["x"] - coords["modelX"]) < 5
        and abs(dragged_pos["y"] - coords["modelY"]) < 5
    ):
        raise AssertionError(f"Node '{node_id}' did not move after drag: {coords} -> {dragged_pos}")

    page.reload(wait_until="networkidle")
    page.locator(f'[data-testid="topology-graph"][data-node-count="{expected_nodes}"]').wait_for(
        timeout=15000
    )
    page.wait_for_timeout(300)

    reloaded_pos = page.evaluate(
        """(nodeId) => {
            const el = document.querySelector('[data-testid="topology-graph"]');
            const cy = el && el._cyreg && el._cyreg.cy;
            const node = cy && cy.getElementById(nodeId);
            return node ? node.position() : null;
        }""",
        node_id,
    )
    if (
        not reloaded_pos
        or abs(reloaded_pos["x"] - dragged_pos["x"]) > 4
        or abs(reloaded_pos["y"] - dragged_pos["y"]) > 4
    ):
        raise AssertionError(
            "Dragged position did not persist across reload: "
            f"expected {dragged_pos}, got {reloaded_pos}"
        )

    reset_btn = page.get_by_role("button", name="Reset layout", exact=True)
    if reset_btn.is_disabled():
        raise AssertionError("Expected Reset layout to be enabled after saving dragged position")
    reset_btn.click()
    page.get_by_role("button", name="Confirm reset", exact=True).click()
    page.get_by_text("Layout reset", exact=True).wait_for(timeout=10000)
    page.wait_for_timeout(300)
    if not page.get_by_role("button", name="Reset layout", exact=True).is_disabled():
        raise AssertionError("Expected Reset layout to be disabled after resetting")


def main() -> int:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    video_dir = ARTIFACTS_DIR / "video"
    video_dir.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "netlab.dashboard.app:app",
            "--host",
            DASHBOARD_HOST,
            "--port",
            DASHBOARD_PORT,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    errors: list[str] = []
    try:
        _wait_ready()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            _attach_error_listeners(page, errors)

            page.goto(f"{BASE_URL}/", wait_until="networkidle")
            page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                timeout=20000
            )
            page.get_by_text("Full/-").first.wait_for(timeout=45000)
            page.get_by_text("Wireless Access Points").first.wait_for(timeout=10000)
            page.get_by_text("Corp-Users (VLAN 10)").first.wait_for(timeout=10000)
            _assert_sidebar_full_height(page, "Topology 1440x900")
            _assert_inspector_tables_fit(page, "Topology 1440x900")
            _assert_graph_edge_labels_clear(page, "Topology 1440x900")
            _assert_graph_readability(page, "Topology 1440x900")
            page.screenshot(path=str(ARTIFACTS_DIR / "topology-1440x900.png"), full_page=True)

            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(300)
            _assert_inspector_tables_fit(page, "Topology 1280x800")
            _assert_graph_edge_labels_clear(page, "Topology 1280x800")
            _assert_graph_readability(page, "Topology 1280x800")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(300)

            _assert_cytoscape_graph(page, "dark", 11)
            page.get_by_role("button", name="Switch to light theme").click()
            page.locator('html[data-theme="light"]').wait_for(timeout=5000)
            _assert_cytoscape_graph(page, "light", 11)
            page.get_by_role("button", name="Switch to dark theme").click()
            page.locator('html[data-theme="dark"]').wait_for(timeout=5000)
            _assert_cytoscape_graph(page, "dark", 11)

            page.set_viewport_size({"width": 390, "height": 844})
            page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                timeout=10000
            )
            page.get_by_role("button", name="Open navigation menu").click()
            page.locator("#primary-sidebar.sidebar-open").wait_for(timeout=5000)
            page.get_by_role("button", name="Close navigation menu").click()
            page.locator("#primary-sidebar:not(.sidebar-open)").wait_for(timeout=5000)
            _assert_no_horizontal_overflow(page, "Topology 390x844")
            page.screenshot(path=str(ARTIFACTS_DIR / "topology-390x844.png"), full_page=True)

            page.get_by_role("button", name="Open navigation menu").click()
            page.locator("#primary-sidebar.sidebar-open").wait_for(timeout=5000)
            page.get_by_role("link", name="Labs", exact=True).click()
            page.get_by_role("heading", name="Labs", exact=True).wait_for(timeout=10000)
            _assert_no_horizontal_overflow(page, "Labs 390x844")
            page.set_viewport_size({"width": 1440, "height": 900})

            page.get_by_role("link", name="Labs", exact=True).click()
            page.get_by_role("heading", name="Labs", exact=True).wait_for(timeout=10000)
            main_area = page.locator("main")
            main_area.get_by_text("sample", exact=False).first.wait_for(timeout=10000)
            main_area.get_by_text("branch", exact=False).first.wait_for(timeout=10000)
            main_area.get_by_text("Example", exact=True).first.wait_for(timeout=10000)
            page.screenshot(path=str(ARTIFACTS_DIR / "labs-1440x900.png"), full_page=True)

            page.get_by_label("Switch active lab").select_option("branch")
            page.get_by_role("link", name="Topology", exact=True).click()
            page.locator('[data-testid="topology-graph"][data-node-count="7"]').wait_for(
                timeout=15000
            )
            page.wait_for_timeout(300)
            _assert_graph_edge_labels_clear(page, "Topology branch 1440x900")
            _assert_graph_readability(page, "Topology branch 1440x900")
            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(300)
            _assert_graph_edge_labels_clear(page, "Topology branch 1280x800")
            _assert_graph_readability(page, "Topology branch 1280x800")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(300)
            _assert_drag_persist_and_reset(page, "core1", 7)
            page.get_by_label("Switch active lab").select_option("sample")
            page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                timeout=15000
            )

            page.get_by_role("link", name="Overview", exact=True).click()
            page.get_by_text("Inspect & Verify", exact=True).wait_for(timeout=10000)

            page.get_by_role("link", name="Routing", exact=True).click()
            page.get_by_role("heading", name="Routing", exact=True).wait_for(timeout=10000)
            page.get_by_text("10.1.4.0/24").first.wait_for(timeout=15000)
            page.get_by_text("10.0.0.1").first.wait_for(timeout=15000)
            page.get_by_text("Full/-").first.wait_for(timeout=15000)
            page.get_by_text("VLAN Table (sw1)").first.wait_for(timeout=15000)
            page.screenshot(path=str(ARTIFACTS_DIR / "routing-1440x900.png"), full_page=True)

            page.get_by_role("link", name="Tests", exact=True).click()
            page.get_by_role("heading", name="Tests", exact=True).wait_for(timeout=10000)
            page.get_by_role("button", name="Run tests", exact=True).click()
            page.get_by_role("button", name="Running tests...", exact=True).wait_for(timeout=10000)
            page.get_by_role("button", name="Run tests", exact=True).wait_for(timeout=120000)
            page.get_by_text("succeeded", exact=True).first.wait_for(timeout=10000)
            page.get_by_text(re.compile(r"^\d+/\d+ passed$")).first.wait_for(timeout=15000)
            _assert_sidebar_full_height(page, "Tests 1440x900")
            page.screenshot(path=str(ARTIFACTS_DIR / "tests-1440x900.png"), full_page=True)

            page.get_by_role("link", name="Policy", exact=True).click()
            page.get_by_role("heading", name="Policy", exact=True).wait_for(timeout=10000)
            page.get_by_text("allow-users-to-servers-http").first.wait_for(timeout=10000)
            page.get_by_text("deny-users-to-servers-ssh").first.wait_for(timeout=10000)
            page.get_by_text("passed").first.wait_for(timeout=10000)
            page.screenshot(path=str(ARTIFACTS_DIR / "policy-1440x900.png"), full_page=True)

            page.get_by_role("link", name="Control", exact=True).click()
            page.get_by_role("heading", name="Control", exact=True).wait_for(timeout=10000)
            for label in ("Up", "Deploy", "Down"):
                btn = page.get_by_role("button", name=label, exact=True)
                btn.wait_for(timeout=5000)
                if not btn.is_enabled():
                    raise AssertionError(f"Expected Control button '{label}' to be enabled")
            page.screenshot(path=str(ARTIFACTS_DIR / "control-1440x900.png"), full_page=True)
            context.close()

            _wait_primary_path_ready()
            chaos_context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                record_video_dir=str(video_dir),
                record_video_size={"width": 1440, "height": 900},
            )
            video_started_at = time.monotonic()
            chaos_page = chaos_context.new_page()
            _attach_error_listeners(chaos_page, errors)
            chaos_page.goto(f"{BASE_URL}/chaos", wait_until="networkidle")
            chaos_page.get_by_label("Lab: running").wait_for(timeout=15000)
            chaos_page.get_by_text("Stream: connected", exact=True).wait_for(timeout=15000)
            link_chip = chaos_page.locator("button", has_text="r1-eth1--r2-eth1")
            link_chip.wait_for(timeout=15000)
            if link_chip.get_attribute("data-link-state") != "up":
                raise AssertionError("Expected r1-eth1--r2-eth1 to start up")
            chaos_page.wait_for_timeout(400)
            trim_start = max(0.0, time.monotonic() - video_started_at)
            (video_dir / "trim_start.txt").write_text(f"{trim_start:.2f}", encoding="utf-8")

            chaos_page.get_by_role("button", name="Run convergence test").click()
            chaos_page.locator(
                'button[data-link-state="down"]', has_text="r1-eth1--r2-eth1"
            ).wait_for(timeout=20000)
            result_or_error = chaos_page.locator(
                '[data-testid="chaos-convergence-ms"], [role="alert"]'
            ).first
            result_or_error.wait_for(timeout=120000)
            alert = chaos_page.locator('[role="alert"]')
            if alert.count() > 0:
                raise AssertionError(f"Chaos page error: {alert.first.inner_text()}")
            chaos_page.locator(
                'button[data-link-state="up"]', has_text="r1-eth1--r2-eth1"
            ).wait_for(timeout=20000)

            convergence_text = chaos_page.locator(
                '[data-testid="chaos-convergence-ms"]'
            ).inner_text()
            if "ms" not in convergence_text:
                raise AssertionError(f"Unexpected convergence text: {convergence_text}")
            print(f"CI Chaos measurement (r1-eth1--r2-eth1): {convergence_text}")

            chaos_page.wait_for_timeout(2000)
            chaos_page.screenshot(path=str(ARTIFACTS_DIR / "chaos-1440x900.png"), full_page=True)
            chaos_context.close()
            browser.close()

        if errors:
            raise AssertionError(f"Browser errors detected: {errors}")

        videos = list(video_dir.glob("*.webm"))
        if not videos:
            raise AssertionError("No chaos video recorded")
        print(f"UI verification succeeded. Recorded video: {videos[0]}")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
