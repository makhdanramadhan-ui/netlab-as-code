import os
import subprocess
from pathlib import Path

import pytest

from netlab import ApSpec, SwitchSpec, get_vlans, load_aps, ping
from netlab.wireless import (
    REDACTED_VALUE,
    apply_openwrt_container,
    plan_openwrt_container,
    render_openwrt_uci,
    render_redacted_artifacts,
    validate_openwrt_uci,
)
from tests.conftest import wait_until


@pytest.fixture(scope="session")
def aps() -> dict[str, ApSpec]:
    all_aps = load_aps()
    inv_env = os.environ.get("NETLAB_INVENTORY")
    if not inv_env:
        return all_aps
    inv_path = Path(inv_env)
    if not inv_path.exists():
        return all_aps
    from netlab import load_inventory_hosts

    inv_hosts = load_inventory_hosts(inv_path)
    return {name: spec for name, spec in all_aps.items() if name in inv_hosts}


def test_wireless_rendered_config_and_redaction(aps: dict[str, ApSpec], tmp_path: Path) -> None:
    if not aps:
        pytest.skip("No access points in current inventory")
    for ap in aps.values():
        written = render_redacted_artifacts(ap, tmp_path)
        assert written
        combined = "\n".join(a.read_text(encoding="utf-8") for a in written)
        assert REDACTED_VALUE in combined
        for artifact in written:
            text = artifact.read_text(encoding="utf-8")
            for ssid in ap.ssids:
                secret = os.environ.get(ssid.passphrase_env, "")
                if secret:
                    assert secret not in text
        if ap.platform == "openwrt":
            net_uci, wifi_uci = render_openwrt_uci(ap, redact=True)
            assert validate_openwrt_uci(net_uci, wifi_uci, ap, expect_redacted=True) == []


def test_wireless_idempotent_apply_and_plan_redaction(
    aps: dict[str, ApSpec], has_lab_hosts: bool
) -> None:
    if not has_lab_hosts or "ap1" not in aps:
        pytest.skip("OpenWrt lab AP container not present in current inventory")
    ap1 = aps["ap1"]
    assert plan_openwrt_container(ap1) == []
    assert apply_openwrt_container(ap1) is False


def test_wireless_guest_isolation_configured(aps: dict[str, ApSpec], has_lab_hosts: bool) -> None:
    if not has_lab_hosts or "ap1" not in aps:
        pytest.skip("OpenWrt lab AP container not present in current inventory")
    res = subprocess.run(
        ["docker", "exec", "clab-netlab-ap1", "uci", "show", "wireless"],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "Corp-Users" in out
    assert "Corp-Guest" in out
    assert "isolate='1'" in out
    assert "isolate='0'" in out


def test_wireless_wired_side_vlan_bridging(
    aps: dict[str, ApSpec],
    switches: dict[str, SwitchSpec],
    has_lab_hosts: bool,
) -> None:
    if not has_lab_hosts or "ap1" not in aps or "sw1" not in switches:
        pytest.skip("Lab AP and switch containers not present in current inventory")

    sw_vlans = {v.vlan_id: v for v in get_vlans("sw1")}
    for ssid in aps["ap1"].ssids:
        assert ssid.vlan_id in sw_vlans
        assert "ether7" in sw_vlans[ssid.vlan_id].tagged

    assert wait_until(lambda: ping("h1", "10.1.1.2", count=2, timeout=2), timeout=20.0)
    assert wait_until(lambda: ping("h4", "10.1.20.2", count=2, timeout=2), timeout=20.0)
    assert wait_until(lambda: ping("h5", "10.1.30.2", count=2, timeout=2), timeout=20.0)
    assert not ping("h5", "10.1.1.2", count=2, timeout=1)
    assert not ping("h5", "10.1.20.2", count=2, timeout=1)


def test_over_the_air_association() -> None:
    ota_client = os.environ.get("NETLAB_OTA_CLIENT", "").strip()
    ota_ssid = os.environ.get("NETLAB_OTA_SSID", "").strip()
    if not ota_client or not ota_ssid:
        pytest.skip(
            "Over-the-air association requires real AP hardware and a wireless client host "
            "(NETLAB_OTA_CLIENT and NETLAB_OTA_SSID not set)"
        )
    res = subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            ota_client,
            "nmcli",
            "-t",
            "-f",
            "ACTIVE,SSID",
            "dev",
            "wifi",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"yes:{ota_ssid}" in res.stdout.splitlines()
