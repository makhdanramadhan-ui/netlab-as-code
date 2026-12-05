from dataclasses import replace
from pathlib import Path

from netlab.drivers.frr import FrrDriver
from netlab.drivers.routeros import RouterOSDriver
from netlab.inventory import (
    DEFAULT_INVENTORY_DIR,
    load_inventory_hosts,
    load_routers,
    load_switches,
)
from netlab.models import BfdSpec, InterfaceSpec, RouterSpec, SwitchPortSpec, SwitchSpec, VlanSpec
from netlab.routeros_deploy import (
    MANAGED_COMMENT,
    apply_records,
    compute_diff,
    desired_records,
    format_records,
    parse_backup_records,
)


class _FakePath:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(list(self._rows))

    def add(self, **kwargs: object) -> None:
        next_id = f"*{len(self._rows) + 1}"
        self._rows.append({".id": next_id, **kwargs})

    def remove(self, *ids: str) -> None:
        self._rows[:] = [r for r in self._rows if r.get(".id") not in ids]

    def update(self, **kwargs: object) -> None:
        target_id = kwargs.get(".id")
        for row in self._rows:
            if row.get(".id") == target_id:
                for k, v in kwargs.items():
                    if k != ".id":
                        row[k] = v


class _FakeApi:
    def __init__(self, store: dict[str, list[dict[str, object]]]) -> None:
        self._store = store

    def path(self, name: str) -> _FakePath:
        return _FakePath(self._store.setdefault(name, []))

    def close(self) -> None:
        pass


def test_load_routers_platforms_and_inventory_hosts(tmp_path: Path) -> None:
    routers = load_routers(DEFAULT_INVENTORY_DIR)
    assert routers["r1"].platform == "frr"
    assert routers["r3"].platform == "routeros"
    assert [i.name for i in routers["r3"].interfaces] == ["ether2", "ether3"]

    inv_file = tmp_path / "devices.yml"
    inv_file.write_text(
        "all:\n"
        "  children:\n"
        "    routers:\n"
        "      hosts:\n"
        "        r3:\n"
        "          ansible_host: 172.20.20.99\n"
        "          routeros_api_port: 8729\n"
        "          routeros_api_ssl: true\n",
        encoding="utf-8",
    )
    hosts = load_inventory_hosts(inv_file)
    assert hosts["r3"].ansible_host == "172.20.20.99"
    assert hosts["r3"].routeros_api_port == 8729
    assert hosts["r3"].routeros_api_ssl is True


def test_routeros_deploy_plan_apply_idempotent_and_rollback() -> None:
    spec = RouterSpec(
        name="r3",
        router_id="10.255.0.3",
        loopback="10.255.0.3/32",
        platform="routeros",
        interfaces=(
            InterfaceSpec("ether2", "10.0.0.3/31", "point-to-point", 100, False),
            InterfaceSpec("ether3", "10.0.0.6/31", "point-to-point", 100, False),
        ),
    )
    store: dict[str, list[dict[str, object]]] = {
        "/ip/address": [
            {".id": "*1", "address": "172.31.255.30/30", "interface": "ether1"},
        ]
    }
    api = _FakeApi(store)
    desired = desired_records(spec)

    diff_before = compute_diff("r3", {}, desired)
    assert any(line.startswith("+") for line in diff_before)

    assert apply_records(api, desired) is True
    assert apply_records(api, desired) is False
    assert any(r.get("interface") == "ether1" for r in store["/ip/address"])

    backup_text = "\n".join(format_records(desired))
    parsed = parse_backup_records(backup_text)
    assert format_records(parsed) == format_records(desired)

    broken_spec = RouterSpec(
        name="r3",
        router_id="10.255.0.3",
        loopback="10.255.0.3/32",
        platform="routeros",
        interfaces=(),
    )
    assert apply_records(api, desired_records(broken_spec)) is True
    assert apply_records(api, parsed) is True
    assert len([r for r in store["/ip/address"] if r.get("comment") == MANAGED_COMMENT]) == 3


def test_routeros_driver_parses_neighbors_routes_and_interfaces(monkeypatch) -> None:
    store: dict[str, list[dict[str, object]]] = {
        "/routing/ospf/neighbor": [
            {
                "router-id": "10.255.0.1",
                "state": "full",
                "interface": "",
                "address": "10.0.0.2",
            }
        ],
        "/ip/route": [
            {
                "dst-address": "10.1.4.0/24",
                "active": True,
                "ospf": True,
                "distance": 110,
                "immediate-gw": "10.0.0.2%ether2",
            },
            {
                "dst-address": "10.255.0.3/32",
                "active": True,
                "connect": True,
                "distance": 0,
                "immediate-gw": "loopback0",
            },
        ],
        "/interface": [
            {".id": "*1", "name": "ether2", "disabled": False, "running": True},
            {".id": "*2", "name": "loopback0", "disabled": False, "running": True},
        ],
        "/ip/address": [
            {"address": "10.0.0.3/31", "interface": "ether2", "disabled": False},
            {"address": "10.255.0.3/32", "interface": "loopback0", "disabled": False},
        ],
    }
    monkeypatch.setattr(
        "netlab.drivers.routeros.connect",
        lambda **kwargs: _FakeApi(store),
    )

    drv = RouterOSDriver("127.0.0.1", "admin", "admin")
    nbrs = drv.get_ospf_neighbors()
    assert len(nbrs) == 1
    assert nbrs[0].neighbor_id == "10.255.0.1"
    assert nbrs[0].state == "Full"
    assert nbrs[0].interface == "ether2"

    routes = drv.get_routes()
    assert routes["10.1.4.0/24"][0].protocol == "ospf"
    assert routes["10.1.4.0/24"][0].nexthops[0].ip == "10.0.0.2"
    assert routes["10.1.4.0/24"][0].nexthops[0].interface == "ether2"

    ifaces = drv.get_interfaces()
    assert ifaces["ether2"].oper_up is True
    assert ifaces["lo"].addresses == ("10.255.0.3/32",)

    drv.set_link_state("ether2", up=False)
    assert store["/interface"][0]["disabled"] is True


def test_load_switches_and_router_subinterfaces() -> None:
    routers = load_routers(DEFAULT_INVENTORY_DIR)
    assert "sw1" not in routers
    eth3 = next(i for i in routers["r1"].interfaces if i.name == "eth3")
    assert eth3.trunk_vlans == (10, 20, 30)
    assert [s.vlan_id for s in eth3.subinterfaces] == [10, 20, 30]
    assert eth3.subinterfaces[2].isolated is True

    switches = load_switches(DEFAULT_INVENTORY_DIR)
    assert "sw1" in switches
    sw1 = switches["sw1"]
    assert sw1.platform == "routeros"
    assert [v.id for v in sw1.vlans] == [10, 20, 30]
    assert sw1.ports[0].mode == "trunk"
    assert sw1.ports[0].allowed_vlans == (10, 20, 30)


def test_routeros_switch_deploy_idempotent_and_driver(monkeypatch) -> None:
    spec = SwitchSpec(
        name="sw1",
        platform="routeros",
        vlans=(VlanSpec(10, "users"), VlanSpec(20, "servers")),
        ports=(
            SwitchPortSpec("ether2", "trunk", allowed_vlans=(10, 20)),
            SwitchPortSpec("ether3", "access", access_vlan=10),
            SwitchPortSpec("ether4", "access", access_vlan=20),
        ),
    )
    store: dict[str, list[dict[str, object]]] = {}
    api = _FakeApi(store)
    desired = desired_records(spec)
    assert apply_records(api, desired) is True
    assert apply_records(api, desired) is False

    backup_text = "\n".join(format_records(desired))
    parsed = parse_backup_records(backup_text)
    assert format_records(parsed) == format_records(desired)

    store["/interface/bridge/host"] = [
        {"mac-address": "02:00:00:00:00:10", "vid": 10, "on-interface": "ether3", "dynamic": True},
        {"mac-address": "02:00:00:00:00:10", "vid": 10, "on-interface": "ether3", "dynamic": True},
    ]
    monkeypatch.setattr("netlab.drivers.routeros.connect", lambda **kwargs: _FakeApi(store))
    drv = RouterOSDriver("127.0.0.1", "admin", "admin")
    vlans = drv.get_vlans()
    assert [v.vlan_id for v in vlans] == [10, 20]
    assert vlans[0].tagged == ("ether2",)
    assert vlans[0].untagged == ("ether3",)
    macs = drv.get_mac_table()
    assert len(macs) == 1
    assert macs[0].vlan_id == 10
    assert macs[0].interface == "ether3"


def test_bfd_routeros_and_frr_rendering_and_driver(monkeypatch) -> None:
    import yaml
    from jinja2 import Environment, FileSystemLoader

    routers = load_routers(DEFAULT_INVENTORY_DIR)
    assert routers["r1"].interfaces[0].bfd == BfdSpec(
        enabled=True, min_rx_ms=100, min_tx_ms=100, multiplier=3
    )
    assert routers["r3"].interfaces[0].bfd is None
    ros_bfd = replace(
        routers["r3"],
        interfaces=tuple(replace(iface, bfd=BfdSpec()) for iface in routers["r3"].interfaces),
    )

    r1_vars = yaml.safe_load(Path("labs/sample/host_vars/r1.yml").read_text(encoding="utf-8"))
    env = Environment(loader=FileSystemLoader("templates"), trim_blocks=True, lstrip_blocks=True)
    frr_conf = env.get_template("frr.conf.j2").render(inventory_hostname="r1", **r1_vars)
    assert " ip ospf bfd\n ip ospf bfd profile netlab-eth1" in frr_conf
    assert (
        "profile netlab-eth1\n"
        "  receive-interval 100\n"
        "  transmit-interval 100\n"
        "  detect-multiplier 3"
    ) in frr_conf

    store: dict[str, list[dict[str, object]]] = {}
    api = _FakeApi(store)
    desired = desired_records(ros_bfd)
    assert desired["/routing bfd configuration"] == [
        {"interfaces": "ether2", "min-rx": "100ms", "min-tx": "100ms", "multiplier": 3},
        {"interfaces": "ether3", "min-rx": "100ms", "min-tx": "100ms", "multiplier": 3},
    ]
    assert apply_records(api, desired) is True
    assert apply_records(api, desired) is False

    store["/routing/bfd/session"] = [
        {"interface": "ether2", "remote-address": "10.0.0.2", "state": "up"},
        {"remote-address": "10.0.0.7%ether3", "state": "up"},
    ]
    monkeypatch.setattr("netlab.drivers.routeros.connect", lambda **kwargs: _FakeApi(store))
    ros_drv = RouterOSDriver("127.0.0.1", "admin", "admin")
    ros_peers = ros_drv.get_bfd_peers()
    assert [(p.interface, p.peer, p.status) for p in ros_peers] == [
        ("ether2", "10.0.0.2", "up"),
        ("ether3", "10.0.0.7", "up"),
    ]

    monkeypatch.setattr(
        "netlab.drivers.frr.vtysh_json",
        lambda node, cmd, prefix=None: [
            {"interface": "eth1", "peer": "10.0.0.1", "status": "up"},
            {"interface": "eth2", "peer": "10.0.0.3", "status": "up"},
        ],
    )
    frr_peers = FrrDriver("r1").get_bfd_peers()
    assert [(p.interface, p.peer, p.status) for p in frr_peers] == [
        ("eth1", "10.0.0.1", "up"),
        ("eth2", "10.0.0.3", "up"),
    ]


def test_ospf_timers_inventory_and_frr_rendering() -> None:
    import yaml
    from jinja2 import Environment, FileSystemLoader

    routers = load_routers(Path("labs/sample/host_vars"))
    r1 = routers["r1"]
    assert r1.ospf is not None
    assert r1.ospf.spf_throttle is not None
    assert (
        r1.ospf.spf_throttle.delay_ms,
        r1.ospf.spf_throttle.initial_hold_ms,
        r1.ospf.spf_throttle.max_hold_ms,
    ) == (0, 50, 500)
    assert r1.ospf.lsa_throttle_ms == 500
    assert r1.ospf.lsa_min_arrival_ms == 100

    sample_inv = yaml.safe_load(Path("labs/sample/hosts.yml").read_text(encoding="utf-8"))
    r1_vars = yaml.safe_load(Path("labs/sample/host_vars/r1.yml").read_text(encoding="utf-8"))
    env = Environment(loader=FileSystemLoader("templates"), trim_blocks=True, lstrip_blocks=True)
    frr_conf = env.get_template("frr.conf.j2").render(
        inventory_hostname="r1",
        ospf=sample_inv["all"]["vars"]["ospf"],
        **r1_vars,
    )
    assert (
        "router ospf\n"
        " ospf router-id 10.255.0.1\n"
        " timers throttle spf 0 50 500\n"
        " timers throttle lsa all 500\n"
        " timers lsa min-arrival 100\n"
        " passive-interface lo\n"
    ) in frr_conf
