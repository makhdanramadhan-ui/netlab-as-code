import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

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

SAMPLE_OSPF_NEIGHBOR_OUTPUT = """\
Neighbor ID     Pri   State           Dead Time   Address         Interface
10.255.2.1        0   FULL/  -        00:00:36    10.20.0.2       Ethernet0/1
10.255.2.4        0   FULL/  -        00:00:35    10.20.0.7       Ethernet0/2
"""

SAMPLE_IP_ROUTE_OUTPUT = """\
Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP
       O - OSPF, IA - OSPF inter area

Gateway of last resort is not set

      10.0.0.0/8 is variably subnetted, 6 subnets, 2 masks
O        10.255.2.1/32 [110/101] via 10.20.0.2, 00:12:04, Ethernet0/1
C        10.20.0.2/31 is directly connected, Ethernet0/1
L        10.20.0.3/32 is directly connected, Ethernet0/1
O        10.20.1.0/24 [110/101] via 10.20.0.2, 00:12:04, Ethernet0/1
"""

SAMPLE_INTERFACES_OUTPUT = """\
Ethernet0/1 is up, line protocol is up
  Hardware is AmdP2, address is aabb.cc00.0301 (bia aabb.cc00.0301)
  Internet address is 10.20.0.3/31
  MTU 1500 bytes, BW 10000 Kbit/sec, DLY 1000 usec,
     reliability 255/255, txload 1/255, rxload 1/255
Loopback0 is up, line protocol is up
  Hardware is Loopback
  Internet address is 10.255.2.3/32
  MTU 1514 bytes, BW 8000000 Kbit/sec, DLY 5000 usec,
     reliability 255/255, txload 1/255, rxload 1/255
Ethernet0/3 is administratively down, line protocol is down
  Hardware is AmdP2, address is aabb.cc00.0303 (bia aabb.cc00.0303)
  MTU 1500 bytes, BW 10000 Kbit/sec, DLY 1000 usec,
     reliability 255/255, txload 1/255, rxload 1/255
"""

SAMPLE_VLAN_OUTPUT = """\
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
1    default                          active    Et0/0
10   users                            active    Et0/2, Et0/3
20   servers                          active    Et0/4
30   isolated                         active    Et0/5
"""

SAMPLE_TRUNK_OUTPUT = """\
Port        Mode             Encapsulation  Status        Native vlan
Et0/1       on               802.1q         trunking      1

Port        Vlans allowed on trunk
Et0/1       10,20,30

Port        Vlans allowed and active in management domain
Et0/1       10,20,30
"""

SAMPLE_MAC_OUTPUT = """\
          Mac Address Table
-------------------------------------------

Vlan    Mac Address       Type        Ports
----    -----------       --------    -----
  10    0050.5689.1111    DYNAMIC     Et0/2
  20    0050.5689.2222    STATIC      Et0/4
"""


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


def test_cisco_ios_parsers() -> None:
    neighbors = parse_ospf_neighbors(SAMPLE_OSPF_NEIGHBOR_OUTPUT)
    assert len(neighbors) == 2
    assert neighbors[0].neighbor_id == "10.255.2.1"
    assert neighbors[0].state == "Full"
    assert neighbors[0].interface == "Ethernet0/1"
    assert neighbors[0].address == "10.20.0.2"

    routes = parse_routes(SAMPLE_IP_ROUTE_OUTPUT)
    assert "10.255.2.1/32" in routes
    assert routes["10.255.2.1/32"][0].protocol == "ospf"
    assert routes["10.255.2.1/32"][0].metric == 101
    assert routes["10.255.2.1/32"][0].nexthops[0].ip == "10.20.0.2"
    assert routes["10.20.0.2/31"][0].protocol == "connected"

    ifaces = parse_interfaces(SAMPLE_INTERFACES_OUTPUT)
    assert ifaces["Ethernet0/1"].admin_up is True
    assert ifaces["Ethernet0/1"].oper_up is True
    assert ifaces["Ethernet0/1"].addresses == ("10.20.0.3/31",)
    assert ifaces["lo"].addresses == ("10.255.2.3/32",)
    assert ifaces["Ethernet0/3"].admin_up is False
    assert ifaces["Ethernet0/3"].oper_up is False

    vlans = parse_vlans(SAMPLE_VLAN_OUTPUT, SAMPLE_TRUNK_OUTPUT)
    by_id = {v.vlan_id: v for v in vlans}
    assert by_id[10].untagged == ("Et0/2", "Et0/3")
    assert by_id[10].tagged == ("Et0/1",)
    assert by_id[20].untagged == ("Et0/4",)

    macs = parse_mac_table(SAMPLE_MAC_OUTPUT)
    assert len(macs) == 2
    assert macs[0].mac_address == "0050.5689.1111"
    assert macs[0].vlan_id == 10
    assert macs[0].dynamic is True
    assert macs[1].local is True


def test_cisco_ios_driver_and_backup_rollback_mocked(tmp_path: Path) -> None:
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
        "show ip ospf neighbor": SAMPLE_OSPF_NEIGHBOR_OUTPUT,
        "show running-config": "hostname r3\nend\n",
        "configure replace flash:netlab-backup.cfg force": "Total number of passes: 1\n",
    }[cmd]

    with patch("netlab.drivers.cisco_ios.ConnectHandler", return_value=mock_conn):
        nbrs = driver.get_ospf_neighbors()
        assert len(nbrs) == 2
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
