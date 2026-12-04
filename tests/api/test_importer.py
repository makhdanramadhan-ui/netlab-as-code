from pathlib import Path

import pytest
import yaml

from netlab.expectations import load_expectations
from netlab.firewall import load_firewall_policy, validate_no_lockout
from netlab.importer import ImportInputError, import_config_dir, import_pkt, parse_cisco_config
from netlab.inventory import load_routers, load_switches
from scripts.import_lab import main as import_cli_main

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "import"


def test_import_pkt_fixture_generates_valid_lab(tmp_path: Path) -> None:
    pkt_file = FIXTURES_DIR / "branch_ospf.pkt"
    res = import_pkt(pkt_file, "pkt-branch", labs_dir=tmp_path)

    assert res.lab_name == "pkt-branch"
    assert set(res.routers) == {"r1", "r2"}
    assert set(res.hosts) == {"pc1", "pc2"}
    assert (res.lab_dir / "topology.clab.yml").exists()
    assert (res.lab_dir / "hosts.yml").exists()
    assert (res.lab_dir / "daemons").exists()
    assert res.report_path.exists()

    topo = yaml.safe_load((res.lab_dir / "topology.clab.yml").read_text(encoding="utf-8"))
    links = topo["topology"]["links"]
    assert {"endpoints": ["r1:eth1", "r2:eth1"]} in links
    assert {"endpoints": ["r1:eth2", "pc1:eth1"]} in links
    assert {"endpoints": ["r2:eth2", "pc2:eth1"]} in links

    routers = load_routers(res.lab_dir / "host_vars")
    assert routers["r1"].router_id == "10.255.10.1"
    assert routers["r1"].loopback == "10.255.10.1/32"
    assert routers["r1"].interfaces[0].name == "eth1"
    assert routers["r1"].interfaces[0].address == "10.10.0.1/30"
    assert routers["r1"].interfaces[0].ospf_cost == 10
    assert routers["r1"].interfaces[1].passive is True

    policy = load_firewall_policy(res.lab_dir / "firewall.yml")
    validate_no_lockout(policy)

    exp = load_expectations(res.lab_dir / "expectations.yml", res.lab_dir / "firewall.yml")
    assert exp.hosts == {"pc1": "192.168.10.10/24", "pc2": "192.168.20.10/24"}
    pairs = {(r.src, r.dst, r.expect) for r in exp.reachability}
    assert ("pc1", "pc2", "allow") in pairs
    assert ("pc2", "pc1", "allow") in pairs

    report = res.report_path.read_text(encoding="utf-8")
    assert "`GigabitEthernet0/0` | `eth1`" in report
    assert "`GigabitEthernet0/1` | `eth2`" in report


def test_import_config_dir_fixture_infers_links(tmp_path: Path) -> None:
    res = import_config_dir(FIXTURES_DIR / "configs", "cfg-ospf", labs_dir=tmp_path)

    assert set(res.routers) == {"r1", "r2"}
    topo = yaml.safe_load((res.lab_dir / "topology.clab.yml").read_text(encoding="utf-8"))
    assert {"endpoints": ["r1:eth1", "r2:eth1"]} in topo["topology"]["links"]
    assert any(
        "ip link add eth2 type dummy" in cmd for cmd in topo["topology"]["nodes"]["r1"]["exec"]
    )

    routers = load_routers(res.lab_dir / "host_vars")
    assert routers["r1"].interfaces[0].address == "10.20.0.1/30"
    assert routers["r2"].interfaces[0].address == "10.20.0.2/30"

    policy = load_firewall_policy(res.lab_dir / "firewall.yml")
    validate_no_lockout(policy)


def test_import_full_configs_maps_features_and_reports_unsupported(tmp_path: Path) -> None:
    res = import_config_dir(FIXTURES_DIR / "configs_full", "cfg-full", labs_dir=tmp_path)

    routers = load_routers(res.lab_dir / "host_vars")
    r_edge = routers["r-edge"]
    assert r_edge.static_routes[0].prefix == "0.0.0.0/0"
    assert r_edge.static_routes[0].next_hop == "10.30.0.2"
    assert r_edge.interfaces[0].ospf_network == "point-to-point"
    assert r_edge.interfaces[0].passive is False
    assert [s.vlan_id for s in r_edge.interfaces[1].subinterfaces] == [10, 20]

    switches = load_switches(res.lab_dir / "host_vars")
    sw = switches["sw-access"]
    assert [v.id for v in sw.vlans] == [10, 20]
    assert sw.ports[0].name == "ether2"
    assert sw.ports[0].mode == "trunk"
    assert sw.ports[1].mode == "access"
    assert sw.ports[1].access_vlan == 10

    policy = load_firewall_policy(res.lab_dir / "firewall.yml")
    validate_no_lockout(policy)
    acl_ids = {r.id for r in policy.rules}
    assert any("acl-r-edge-10-" in rid for rid in acl_ids)
    assert any("acl-r-edge-edge_filter-" in rid for rid in acl_ids)

    report = res.report_path.read_text(encoding="utf-8")
    assert "router eigrp 100" in report
    assert "standby 1 ip 192.168.10.254" in report
    assert "ip nat outside" in report
    assert "ip dhcp pool LAN10" in report
    assert "switchport port-security" in report


@pytest.mark.parametrize(
    "line",
    [
        "router eigrp 100",
        "standby 1 ip 192.168.10.254",
        "ip nat outside",
        "ip dhcp pool LAN10",
        "switchport port-security",
    ],
)
def test_unsupported_feature_recorded_individually(line: str) -> None:
    cfg = parse_cisco_config(f"hostname R1\ninterface GigabitEthernet0/0\n {line}\nend\n", "r1.cfg")
    assert any(line in entry.line for entry in cfg.unsupported)


def test_import_router_platform_routeros(tmp_path: Path) -> None:
    res = import_config_dir(
        FIXTURES_DIR / "configs",
        "cfg-ros",
        labs_dir=tmp_path,
        router_platform="routeros",
    )
    routers = load_routers(res.lab_dir / "host_vars")
    assert routers["r1"].platform == "routeros"
    assert routers["r1"].interfaces[0].name == "ether2"
    assert routers["r1"].interfaces[1].name == "ether3"


def test_import_cli_exit_codes(tmp_path: Path) -> None:
    assert import_cli_main(["pkt", "--file", str(tmp_path / "missing.pkt"), "--name", "bad"]) == 1
    assert import_cli_main(["config", "--dir", str(tmp_path / "missing"), "--name", "bad"]) == 1
    with pytest.raises(ImportInputError):
        import_config_dir(tmp_path / "missing", "bad", labs_dir=tmp_path)
