import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import ConsoleMessage, Locator, Page, sync_playwright

DASHBOARD_HOST = os.environ.get("NETLAB_HOST", "127.0.0.1").strip() or "127.0.0.1"
DASHBOARD_PORT = os.environ.get("NETLAB_PORT", "8080").strip() or "8080"
BASE_URL = f"http://{DASHBOARD_HOST}:{DASHBOARD_PORT}"
EXTERNAL_SERVER = os.environ.get("NETLAB_EXTERNAL_SERVER", "").strip() == "1"
PLAYWRIGHT_CHANNEL = os.environ.get("NETLAB_PLAYWRIGHT_CHANNEL", "").strip() or None
OUTPUT_DIR = Path("artifacts/demo/dashboard")

CURSOR_INIT_SCRIPT = r"""
(() => {
  const ensureOverlay = () => {
    if (document.getElementById("__demo-cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #__demo-cursor {
        position: fixed;
        top: 0;
        left: 0;
        width: 22px;
        height: 22px;
        border-radius: 50%;
        border: 2.5px solid #38bdf8;
        background: rgba(56, 189, 248, 0.22);
        box-shadow: 0 0 0 2px rgba(15, 23, 42, 0.45);
        pointer-events: none;
        z-index: 999999;
        transform: translate(-50%, -50%);
        transition: transform 0.25s ease, left 0.35s ease, top 0.35s ease;
        opacity: 0;
      }
      #__demo-cursor.visible {
        opacity: 1;
      }
      #__demo-cursor.clicking {
        transform: translate(-50%, -50%) scale(0.75);
        background: rgba(56, 189, 248, 0.55);
      }
      .__demo-ripple {
        position: fixed;
        width: 14px;
        height: 14px;
        border-radius: 50%;
        border: 2px solid #38bdf8;
        pointer-events: none;
        z-index: 999998;
        transform: translate(-50%, -50%) scale(1);
        animation: __demo-ripple-anim 0.55s ease-out forwards;
      }
      @keyframes __demo-ripple-anim {
        to {
          transform: translate(-50%, -50%) scale(3.2);
          opacity: 0;
        }
      }
    `;
    document.head.appendChild(style);
    const cursor = document.createElement("div");
    cursor.id = "__demo-cursor";
    document.body.appendChild(cursor);
  };
  window.__demoMove = (x, y) => {
    ensureOverlay();
    const c = document.getElementById("__demo-cursor");
    c.classList.add("visible");
    c.style.left = `${x}px`;
    c.style.top = `${y}px`;
  };
  window.__demoClickEffect = (x, y) => {
    ensureOverlay();
    const c = document.getElementById("__demo-cursor");
    c.classList.add("clicking");
    setTimeout(() => c.classList.remove("clicking"), 220);
    const r = document.createElement("div");
    r.className = "__demo-ripple";
    r.style.left = `${x}px`;
    r.style.top = `${y}px`;
    document.body.appendChild(r);
    setTimeout(() => r.remove(), 600);
  };
  const maskIps = () => {
    if (!document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) {
      if (
        node.nodeValue &&
        (node.nodeValue.includes("100.126.10.61") || node.nodeValue.includes("172.30.32.1"))
      ) {
        node.nodeValue = node.nodeValue
          .replace(/100\.126\.10\.61/g, "[masked]")
          .replace(/172\.30\.32\.1/g, "[masked]");
      }
    }
  };
  const observer = new MutationObserver(() => maskIps());
  window.addEventListener("DOMContentLoaded", () => {
    maskIps();
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  });
})();
"""


def _wait_ready(timeout: float = 25.0) -> None:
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


def _wait_primary_path_ready(timeout: float = 40.0) -> None:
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

    def on_response(resp: object) -> None:
        if getattr(resp, "status", 0) == 404:
            errors.append(f"http.404: {getattr(resp, 'url', '')}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)


def _click_with_cursor(
    page: Page,
    locator: Locator,
    events: list[dict[str, object]],
    started_at: float,
    label: str,
) -> None:
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    if box is None:
        raise AssertionError(f"Missing bounding box for {label}")
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    page.evaluate("([x, y]) => window.__demoMove(x, y)", [cx, cy])
    page.wait_for_timeout(450)
    page.evaluate("([x, y]) => window.__demoClickEffect(x, y)", [cx, cy])
    events.append({"t": round(time.monotonic() - started_at, 2), "event": label})
    locator.click()


def _record_clip(
    browser: object,
    name: str,
    errors: list[str],
    events_out: dict[str, list[dict[str, object]]],
    fn: object,
) -> None:
    raw_dir = OUTPUT_DIR / f"_raw_{name}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    context = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        record_video_dir=str(raw_dir),
        record_video_size={"width": 1920, "height": 1080},
    )
    context.add_init_script(CURSOR_INIT_SCRIPT)
    page = context.new_page()
    _attach_error_listeners(page, errors)
    started_at = time.monotonic()
    events: list[dict[str, object]] = []
    trim_start = fn(page, started_at, events)
    context.close()

    videos = list(raw_dir.glob("*.webm"))
    if not videos:
        raise AssertionError(f"No video recorded for {name}")
    dest_webm = OUTPUT_DIR / f"{name}.webm"
    shutil.move(str(videos[0]), str(dest_webm))
    shutil.rmtree(raw_dir, ignore_errors=True)
    events_out[name] = [{"t": 0.0, "event": f"trim_start={trim_start:.2f}"}] + events


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    proc = (
        None
        if EXTERNAL_SERVER
        else subprocess.Popen(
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
    )

    errors: list[str] = []
    all_events: dict[str, list[dict[str, object]]] = {}
    try:
        _wait_ready()
        _wait_primary_path_ready()
        with sync_playwright() as p:
            launch_kwargs = {"channel": PLAYWRIGHT_CHANNEL} if PLAYWRIGHT_CHANNEL else {}
            browser = p.chromium.launch(**launch_kwargs)

            def clip_labs(page: Page, started_at: float, events: list[dict[str, object]]) -> float:
                page.goto(f"{BASE_URL}/labs", wait_until="networkidle")
                page.get_by_role("heading", name="Labs", exact=True).wait_for(timeout=10000)
                main_area = page.locator("main")
                main_area.get_by_text("Sample Multi-Vendor Lab", exact=True).wait_for(timeout=10000)
                main_area.get_by_text("Branch Hub-and-Spoke Lab", exact=True).wait_for(
                    timeout=10000
                )
                main_area.get_by_text("Cisco IOS Import Demo", exact=True).wait_for(timeout=10000)
                trim_start = max(0.0, time.monotonic() - started_at)
                events.append({"t": round(trim_start, 2), "event": "labs_loaded"})
                page.wait_for_timeout(2400)

                lab_select = page.get_by_label("Switch active lab")
                _click_with_cursor(page, lab_select, events, started_at, "switch_lab_branch")
                lab_select.select_option("branch")
                page.wait_for_timeout(1200)

                topo_link = page.get_by_role("link", name="Topology", exact=True)
                _click_with_cursor(page, topo_link, events, started_at, "navigate_topology_branch")
                page.locator('[data-testid="topology-graph"][data-node-count="7"]').wait_for(
                    timeout=15000
                )
                page.wait_for_timeout(1800)

                _click_with_cursor(page, lab_select, events, started_at, "switch_lab_sample")
                lab_select.select_option("sample")
                page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                    timeout=15000
                )
                page.wait_for_timeout(1200)

                labs_link = page.get_by_role("link", name="Labs", exact=True)
                _click_with_cursor(page, labs_link, events, started_at, "navigate_labs")
                page.get_by_role("heading", name="Labs", exact=True).wait_for(timeout=10000)
                page.wait_for_timeout(1000)
                open_btn = main_area.get_by_role("button", name="Open", exact=True).first
                _click_with_cursor(page, open_btn, events, started_at, "open_sample_lab")
                page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                    timeout=15000
                )
                page.wait_for_timeout(1500)
                return trim_start

            def clip_topology(
                page: Page, started_at: float, events: list[dict[str, object]]
            ) -> float:
                page.goto(f"{BASE_URL}/topology", wait_until="networkidle")
                page.locator('[data-testid="topology-graph"][data-node-count="11"]').wait_for(
                    timeout=20000
                )
                page.get_by_text("Full/-").first.wait_for(timeout=45000)
                page.get_by_text("Wireless Access Points").first.wait_for(timeout=10000)
                trim_start = max(0.0, time.monotonic() - started_at)
                events.append({"t": round(trim_start, 2), "event": "topology_loaded"})
                page.wait_for_timeout(2000)
                for node_label in (
                    "r1 (running)",
                    "r3 (running)",
                    "sw1 (running)",
                    "ap1 (running)",
                ):
                    btn = page.get_by_role("button", name=node_label, exact=True)
                    _click_with_cursor(page, btn, events, started_at, f"select_{node_label}")
                    page.wait_for_timeout(2200)

                light_btn = page.get_by_role("button", name="Switch to light theme")
                _click_with_cursor(page, light_btn, events, started_at, "theme_light")
                page.locator('html[data-theme="light"]').wait_for(timeout=5000)
                page.wait_for_timeout(2000)

                dark_btn = page.get_by_role("button", name="Switch to dark theme")
                _click_with_cursor(page, dark_btn, events, started_at, "theme_dark")
                page.locator('html[data-theme="dark"]').wait_for(timeout=5000)
                page.wait_for_timeout(1600)
                return trim_start

            def clip_routing(
                page: Page, started_at: float, events: list[dict[str, object]]
            ) -> float:
                page.goto(f"{BASE_URL}/routing", wait_until="networkidle")
                page.get_by_role("heading", name="Routing", exact=True).wait_for(timeout=10000)
                page.get_by_text("10.1.4.0/24").first.wait_for(timeout=15000)
                page.get_by_text("VLAN Table (sw1)").first.wait_for(timeout=15000)
                trim_start = max(0.0, time.monotonic() - started_at)
                events.append({"t": round(trim_start, 2), "event": "routing_r1_loaded"})
                page.wait_for_timeout(2000)
                router_select = page.get_by_label("Select router")
                _click_with_cursor(page, router_select, events, started_at, "select_router_r3")
                router_select.select_option("r3")
                page.get_by_text("OSPF Neighbors (r3)").wait_for(timeout=10000)
                page.wait_for_timeout(2500)
                _click_with_cursor(page, router_select, events, started_at, "select_router_r1")
                router_select.select_option("r1")
                page.get_by_text("OSPF Neighbors (r1)").wait_for(timeout=10000)
                page.wait_for_timeout(1200)
                page.get_by_text("VLAN Table (sw1)").scroll_into_view_if_needed()
                events.append(
                    {
                        "t": round(time.monotonic() - started_at, 2),
                        "event": "scroll_to_switch_tables",
                    }
                )
                page.wait_for_timeout(3000)
                return trim_start

            def clip_policy_tests(
                page: Page, started_at: float, events: list[dict[str, object]]
            ) -> float:
                page.goto(f"{BASE_URL}/policy", wait_until="networkidle")
                page.get_by_role("heading", name="Policy", exact=True).wait_for(timeout=10000)
                page.get_by_text("allow-users-to-servers-http").first.wait_for(timeout=10000)
                trim_start = max(0.0, time.monotonic() - started_at)
                events.append({"t": round(trim_start, 2), "event": "policy_initial_not_covered"})
                page.wait_for_timeout(2800)
                tests_link = page.get_by_role("link", name="Tests", exact=True)
                _click_with_cursor(page, tests_link, events, started_at, "navigate_tests")
                page.get_by_role("heading", name="Tests", exact=True).wait_for(timeout=10000)
                page.wait_for_timeout(1200)
                run_btn = page.get_by_role("button", name="Run tests", exact=True).first
                _click_with_cursor(page, run_btn, events, started_at, "click_run_tests")
                page.get_by_role("button", name="Running tests...", exact=True).wait_for(
                    timeout=10000
                )
                page.get_by_role("button", name="Run tests", exact=True).first.wait_for(
                    timeout=150000
                )
                page.get_by_text("succeeded", exact=True).first.wait_for(timeout=10000)
                page.get_by_text(re.compile(r"^\d+/\d+ passed$")).first.wait_for(timeout=15000)
                events.append(
                    {"t": round(time.monotonic() - started_at, 2), "event": "tests_completed"}
                )
                page.wait_for_timeout(2500)
                policy_link = page.get_by_role("link", name="Policy", exact=True)
                _click_with_cursor(page, policy_link, events, started_at, "navigate_policy_after")
                page.get_by_text("passed").first.wait_for(timeout=10000)
                events.append(
                    {
                        "t": round(time.monotonic() - started_at, 2),
                        "event": "policy_updated_passed",
                    }
                )
                page.wait_for_timeout(3000)
                return trim_start

            def clip_chaos(page: Page, started_at: float, events: list[dict[str, object]]) -> float:
                page.goto(f"{BASE_URL}/chaos", wait_until="networkidle")
                page.get_by_label("Lab: running").wait_for(timeout=15000)
                page.get_by_text("Stream: connected", exact=True).wait_for(timeout=15000)
                link_chip = page.locator("button", has_text="r1-eth1--r2-eth1")
                link_chip.wait_for(timeout=15000)
                trim_start = max(0.0, time.monotonic() - started_at)
                events.append({"t": round(trim_start, 2), "event": "chaos_ready"})
                page.wait_for_timeout(2000)
                chaos_btn = page.get_by_role("button", name="Run convergence test")
                _click_with_cursor(page, chaos_btn, events, started_at, "click_run_chaos")
                page.locator(
                    'button[data-link-state="down"]', has_text="r1-eth1--r2-eth1"
                ).wait_for(timeout=20000)
                events.append(
                    {"t": round(time.monotonic() - started_at, 2), "event": "link_cut_down"}
                )
                page.locator('[data-testid="chaos-convergence-ms"], [role="alert"]').first.wait_for(
                    timeout=120000
                )
                alert = page.locator('[role="alert"]')
                if alert.count() > 0:
                    raise AssertionError(f"Chaos page error: {alert.first.inner_text()}")
                page.locator('button[data-link-state="up"]', has_text="r1-eth1--r2-eth1").wait_for(
                    timeout=20000
                )
                convergence_text = page.locator('[data-testid="chaos-convergence-ms"]').inner_text()
                events.append(
                    {
                        "t": round(time.monotonic() - started_at, 2),
                        "event": f"link_restored_converged ({convergence_text})",
                    }
                )
                page.wait_for_timeout(3500)
                return trim_start

            _record_clip(browser, "01_dashboard_labs", errors, all_events, clip_labs)
            _record_clip(browser, "02_dashboard_topology", errors, all_events, clip_topology)
            _record_clip(browser, "03_dashboard_routing", errors, all_events, clip_routing)
            _record_clip(
                browser, "04_dashboard_policy_tests", errors, all_events, clip_policy_tests
            )
            _record_clip(browser, "05_dashboard_chaos", errors, all_events, clip_chaos)
            browser.close()

        if errors:
            raise AssertionError(f"Browser errors detected: {errors}")

        (OUTPUT_DIR / "dashboard_events.json").write_text(
            json.dumps(all_events, indent=2), encoding="utf-8"
        )
        return 0
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
