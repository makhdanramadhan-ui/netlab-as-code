from pathlib import Path

import pytest

from netlab.firewall import (
    DEFAULT_FIREWALL_FILE,
    FirewallDefaultPolicy,
    FirewallPolicy,
    FirewallRule,
    LockoutError,
    load_firewall_policy,
    render_nftables,
    render_routeros_firewall,
    validate_no_lockout,
)
from netlab.inventory import load_routers
from netlab.routeros_deploy import compute_diff, desired_records


def test_firewall_policy_loads_and_validates() -> None:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    validate_no_lockout(policy)
    assert "users" in policy.zones
    assert "servers" in policy.zones
    assert policy.default_policy.input == "drop"
    assert policy.default_policy.forward == "drop"
    assert policy.default_policy.established_related is True


def test_lockout_detected_when_drop_precedes_admin_accept() -> None:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    lockout_rule = FirewallRule(
        id="drop-all-ssh",
        chain="input",
        src_zone="any",
        dst_zone="self",
        protocol="tcp",
        port="22",
        action="drop",
    )
    bad = FirewallPolicy(
        zones=policy.zones,
        admin_hosts=policy.admin_hosts,
        management_ports=policy.management_ports,
        default_policy=policy.default_policy,
        rules=(lockout_rule,) + policy.rules,
    )
    with pytest.raises(LockoutError, match="drop-all-ssh"):
        validate_no_lockout(bad)


def test_lockout_detected_when_no_admin_hosts_or_default_drop_without_rule() -> None:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    no_admins = FirewallPolicy(
        zones=policy.zones,
        admin_hosts=(),
        management_ports=policy.management_ports,
        default_policy=policy.default_policy,
        rules=policy.rules,
    )
    with pytest.raises(LockoutError, match="admin_hosts"):
        validate_no_lockout(no_admins)

    no_rules = FirewallPolicy(
        zones=policy.zones,
        admin_hosts=policy.admin_hosts,
        management_ports=policy.management_ports,
        default_policy=FirewallDefaultPolicy(input="drop", forward="drop"),
        rules=(),
    )
    with pytest.raises(LockoutError, match="default input policy"):
        validate_no_lockout(no_rules)


def test_render_nftables_for_r1() -> None:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    routers = load_routers(Path("labs/sample/host_vars"))
    nft = render_nftables(policy, routers["r1"])
    assert "policy drop;" in nft
    assert "ct state established,related accept" in nft
    assert 'iifname "eth3.10" oifname "eth3.20"' in nft
    assert "tcp dport 80 accept" in nft
    assert "tcp dport 22 drop" in nft


def test_render_routeros_firewall_and_diff_for_r3() -> None:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    routers = load_routers(Path("labs/sample/host_vars"))
    fw = render_routeros_firewall(policy, routers["r3"])
    assert fw[0] == {
        "chain": "input",
        "action": "accept",
        "connection-state": "established,related",
    }
    assert fw[-1] == {"chain": "forward", "action": "drop"}
    desired = desired_records(routers["r3"])
    assert "/ip firewall filter" in desired
    diff = compute_diff("r3", {}, desired)
    assert any("/ip firewall filter" in line for line in diff)
    assert any("action=drop chain=forward" in line for line in diff)
