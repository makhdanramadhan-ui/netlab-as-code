import os
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import yaml

from netlab.cisco_deploy import backup_cisco_config, render_cisco_config, rollback_cisco_config
from netlab.drivers import get_driver
from netlab.drivers.cisco_ios import (
    CiscoIosDriver,
    parse_interfaces,
    parse_mac_table,
    parse_ospf_neighbors,
    parse_routes,
    parse_vlans,
)
from netlab.expectations import load_expectations
from netlab.firewall import load_firewall_policy, validate_no_lockout

FIXTURES_DIR = Path("tests/fixtures/cisco_ios")


def _load_fixture(command_dir: str, stem: str) -> tuple[str, list[dict[str, Any]]]:
    base = FIXTURES_DIR / command_dir
    raw = (base / f"{stem}.raw").read_text(encoding="utf-8")
    expected = yaml.safe_load((base / f"{stem}.yml").read_text(encoding="utf-8"))
    return raw, list(expected["parsed_sample"])


def test_cisco_local_lab_intent_and_expectations() -> None:
    lab_dir = Path("labs/cisco-local")
    exp = load_expectations(lab_dir / "expectations.yml")
    assert len(exp.reachability) == 2

    policy = load_firewall_policy(lab_dir / "firewall.yml")
    validate_no_lockout(policy)


def test_golden_cisco_ios_router_config() -> None:
    lab_dir = Path("labs/cisco-local")
    rendered = render_cisco_config(
        "r3",
        host_vars_dir=lab_dir / "host_vars",
        firewall_path=lab_dir / "firewall.yml",
    )
    expected = "\n".join(
        [
            "hostname r3",
            "!",
            "interface Loopback0",
            " ip address 10.255.2.3 255.255.255.255",
            "!",
            "interface Ethernet0/1",
            " ip address 10.20.0.3 255.255.255.254",
            " ip ospf network point-to-point",
            " ip ospf cost 100",
            " no shutdown",
            "!",
            "interface Ethernet0/2",
            " ip address 10.20.0.6 255.255.255.254",
            " ip ospf network point-to-point",
            " ip ospf cost 100",
            " no shutdown",
            "!",
            "router ospf 1",
            " router-id 10.255.2.3",
            " passive-interface Loopback0",
            " network 10.255.2.3 0.0.0.0 area 0",
            " network 10.20.0.2 0.0.0.1 area 0",
            " network 10.20.0.6 0.0.0.1 area 0",
            "!",
            "ip access-list extended NETLAB_MGMT_IN",
            " permit tcp any any established",
            " remark allow-mgmt-admin-ssh",
            " permit tcp host 172.20.20.1 any eq 22",
            " remark allow-ospf-core",
            " permit ospf any any",
            " deny ip any any",
            "!",
            "interface Ethernet0/0",
            " ip access-group NETLAB_MGMT_IN in",
            "!",
            "interface Ethernet0/1",
            " ip access-group NETLAB_MGMT_IN in",
            "!",
            "interface Ethernet0/2",
            " ip access-group NETLAB_MGMT_IN in",
            "!",
            "end",
            "",
        ]
    )
    assert rendered == expected


def test_golden_cisco_ios_switch_config(tmp_path: Path) -> None:
    hv_dir = tmp_path / "host_vars"
    hv_dir.mkdir()
    (hv_dir / "sw1.yml").write_text(
        "\n".join(
            [
                "---",
                "role: switch",
                "platform: cisco_ios",
                "vlans:",
                "  - id: 10",
                "    name: users",
                "  - id: 20",
                "    name: servers",
                "interfaces:",
                "  - name: GigabitEthernet0/1",
                "    mode: trunk",
                "    allowed_vlans: [10, 20]",
                "  - name: GigabitEthernet0/2",
                "    mode: access",
                "    access_vlan: 10",
                "",
            ]
        ),
        encoding="utf-8",
    )
    rendered = render_cisco_config("sw1", host_vars_dir=hv_dir)
    expected = "\n".join(
        [
            "hostname sw1",
            "!",
            "vlan 10",
            " name users",
            "!",
            "vlan 20",
            " name servers",
            "!",
            "interface GigabitEthernet0/1",
            " switchport trunk encapsulation dot1q",
            " switchport mode trunk",
            " switchport trunk allowed vlan 10,20",
            " no shutdown",
            "!",
            "interface GigabitEthernet0/2",
            " switchport mode access",
            " switchport access vlan 10",
            " no shutdown",
            "!",
            "end",
            "",
        ]
    )
    assert rendered == expected


def test_cisco_ios_parsers_against_ntc_fixtures() -> None:
    ospf_raw, ospf_expected = _load_fixture(
        "show_ip_ospf_neighbor", "cisco_ios_show_ip_ospf_neighbor"
    )
    neighbors = parse_ospf_neighbors(ospf_raw)
    assert len(neighbors) == len(ospf_expected)
    for got, exp in zip(neighbors, ospf_expected, strict=True):
        assert got.neighbor_id == exp["neighbor_id"]
        assert got.interface == exp["interface"]
        assert got.address == exp["ip_address"]
        exp_state = "Full" if exp["state"].split("/")[0].strip().lower() == "full" else exp["state"]
        assert got.state == exp_state

    route_raw, route_expected = _load_fixture("show_ip_route", "cisco_ios_show_ip_route")
    routes = parse_routes(route_raw)
    for exp in route_expected:
        prefix = f"{exp['network']}/{exp['prefix_length']}"
        assert prefix in routes
        matching = [
            r
            for r in routes[prefix]
            if any(
                nh.ip == (exp["nexthop_ip"] or None) and nh.interface == exp["nexthop_if"]
                for nh in r.nexthops
            )
        ]
        assert matching

    ifaces_raw, ifaces_expected = _load_fixture("show_interfaces", "cisco_ios_show_interfaces")
    ifaces = parse_interfaces(ifaces_raw)
    latest_ifaces = {exp["interface"]: exp for exp in ifaces_expected}
    for name, exp in latest_ifaces.items():
        item = ifaces[name]
        assert item.admin_up == ("administratively down" not in exp["link_status"].lower())
        assert item.oper_up == (
            exp["link_status"].lower() == "up" and exp["protocol_status"].lower().startswith("up")
        )
        if exp["ip_address"] and exp["prefix_length"]:
            assert item.addresses == (f"{exp['ip_address']}/{exp['prefix_length']}",)

    brief_raw, brief_expected = _load_fixture(
        "show_ip_interface_brief", "cisco_ios_show_ip_interface_brief"
    )
    brief_ifaces = parse_interfaces("", brief_raw)
    latest_brief = {exp["interface"]: exp for exp in brief_expected}
    for name, exp in latest_brief.items():
        item = brief_ifaces[name]
        assert item.admin_up == ("administratively down" not in exp["status"].lower())
        assert item.oper_up == (exp["status"].lower() == "up" and exp["proto"].lower() == "up")

    vlan_raw, vlan_expected = _load_fixture("show_vlan", "cisco_ios_show_vlan")
    vlans = parse_vlans(vlan_raw)
    by_id = {v.vlan_id: v for v in vlans}
    for exp in vlan_expected:
        vid = int(exp["vlan_id"])
        assert vid in by_id
        assert by_id[vid].untagged == tuple(sorted(exp["interfaces"]))

    mac_raw, mac_expected = _load_fixture(
        "show_mac-address-table", "cisco_ios_show_mac-address-table"
    )
    macs = parse_mac_table(mac_raw)
    assert len(macs) == len(mac_expected)
    for got, exp in zip(macs, mac_expected, strict=True):
        assert got.mac_address == exp["destination_address"]
        exp_vid = int(exp["vlan_id"]) if str(exp["vlan_id"]).isdigit() else 1
        assert got.vlan_id == exp_vid
        exp_port = exp["destination_port"][0] if exp["destination_port"] else ""
        assert got.interface == exp_port
        assert got.dynamic == (exp["type"].lower() == "dynamic")
        assert got.local == (exp["type"].lower() == "static")


def test_cisco_ios_driver_and_backup_rollback_mocked(tmp_path: Path) -> None:
    ospf_raw, ospf_expected = _load_fixture(
        "show_ip_ospf_neighbor", "cisco_ios_show_ip_ospf_neighbor"
    )
    inv_file = tmp_path / "hosts.yml"
    inv_file.write_text(
        "\n".join(
            [
                "---",
                "all:",
                "  hosts:",
                "    r3:",
                "      ansible_host: 192.0.2.14",
                "      ansible_port: 2222",
                "",
            ]
        ),
        encoding="utf-8",
    )
    driver = get_driver(
        "r3",
        host_vars_dir=Path("labs/cisco-local/host_vars"),
        inventory_path=inv_file,
    )
    assert isinstance(driver, CiscoIosDriver)
    assert driver.host == "192.0.2.14"
    assert driver.port == 2222

    mock_conn = MagicMock()
    mock_conn.send_command.side_effect = lambda cmd: {
        "show ip ospf neighbor": ospf_raw,
        "show running-config": "hostname r3\nend\n",
        "configure replace flash:netlab-backup.cfg force": "Total number of passes: 1\n",
    }[cmd]

    with patch("netlab.drivers.cisco_ios.ConnectHandler", return_value=mock_conn):
        nbrs = driver.get_ospf_neighbors()
        assert len(nbrs) == len(ospf_expected)
        driver.set_link_state("Ethernet0/1", False)
        mock_conn.send_config_set.assert_called_once_with(["interface Ethernet0/1", "shutdown"])

    backup_file = tmp_path / "r3.cfg"
    with patch("netlab.cisco_deploy.ConnectHandler", return_value=mock_conn):
        saved = backup_cisco_config("192.0.2.14", 2222, "admin", "admin", "admin", backup_file)
        assert saved.read_text(encoding="utf-8") == "hostname r3\nend\n"
        rb_out = rollback_cisco_config("192.0.2.14", 2222, "admin", "admin", "admin")
        assert "Total number of passes: 1" in rb_out


def test_ansible_playbooks_syntax_check() -> None:
    if os.name == "nt":
        return
    for pb in ("playbooks/plan.yml", "playbooks/apply.yml", "playbooks/deploy.yml"):
        res = subprocess.run(
            [
                "uv",
                "run",
                "ansible-playbook",
                "--syntax-check",
                "-i",
                "labs/cisco-local/hosts.yml",
                pb,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr


def test_golden_cisco_ios_router_bfd_config(tmp_path: Path) -> None:
    hv_dir = tmp_path / "host_vars"
    hv_dir.mkdir()
    (hv_dir / "c1.yml").write_text(
        "---\n"
        "platform: cisco_ios\n"
        "router_id: 10.255.2.1\n"
        "loopback: 10.255.2.1/32\n"
        "interfaces:\n"
        "  - name: Ethernet0/1\n"
        "    address: 10.20.0.0/31\n"
        "    ospf_network: point-to-point\n"
        "    ospf_cost: 10\n"
        "    bfd: true\n"
        "  - name: Ethernet0/2\n"
        "    address: 10.20.0.2/31\n"
        "    ospf_network: point-to-point\n"
        "    ospf_cost: 20\n"
        "    bfd:\n"
        "      min_rx: 150\n"
        "      min_tx: 150\n"
        "      multiplier: 4\n",
        encoding="utf-8",
    )
    rendered = render_cisco_config(
        "c1",
        host_vars_dir=hv_dir,
        firewall_path=tmp_path / "missing_firewall.yml",
    )
    assert (
        "interface Ethernet0/1\n"
        " ip address 10.20.0.0 255.255.255.254\n"
        " ip ospf network point-to-point\n"
        " ip ospf cost 10\n"
        " bfd interval 100 min_rx 100 multiplier 3\n"
        " ip ospf bfd\n"
        " no shutdown\n"
    ) in rendered
    assert (
        "interface Ethernet0/2\n"
        " ip address 10.20.0.2 255.255.255.254\n"
        " ip ospf network point-to-point\n"
        " ip ospf cost 20\n"
        " bfd interval 150 min_rx 150 multiplier 4\n"
        " ip ospf bfd\n"
        " no shutdown\n"
    ) in rendered


def test_golden_cisco_ios_router_ospf_timers_config(tmp_path: Path) -> None:
    (tmp_path / "hosts.yml").write_text(
        "---\n"
        "all:\n"
        "  vars:\n"
        "    ospf:\n"
        "      spf_throttle:\n"
        "        delay_ms: 0\n"
        "        initial_hold_ms: 50\n"
        "        max_hold_ms: 500\n"
        "      lsa_min_arrival_ms: 100\n",
        encoding="utf-8",
    )
    hv_dir = tmp_path / "host_vars"
    hv_dir.mkdir()
    (hv_dir / "c1.yml").write_text(
        "---\n"
        "platform: cisco_ios\n"
        "router_id: 10.255.2.1\n"
        "loopback: 10.255.2.1/32\n"
        "interfaces:\n"
        "  - name: Ethernet0/1\n"
        "    address: 10.20.0.0/31\n"
        "    ospf_network: point-to-point\n",
        encoding="utf-8",
    )
    rendered = render_cisco_config(
        "c1",
        host_vars_dir=hv_dir,
        firewall_path=tmp_path / "missing_firewall.yml",
    )
    assert (
        "router ospf 1\n"
        " router-id 10.255.2.1\n"
        " timers throttle spf 0 50 500\n"
        " timers lsa arrival 100\n"
        " passive-interface Loopback0\n"
    ) in rendered
