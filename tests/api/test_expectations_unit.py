from pathlib import Path

import pytest

from netlab.expectations import (
    ExpectationsError,
    load_expectations,
    resolve_host_ip,
)
from netlab.firewall import load_firewall_policy, validate_no_lockout
from netlab.inventory import load_routers
from netlab.lab import resolve_lab_paths
from scripts.new_lab import scaffold_lab


def test_sample_expectations_valid_and_complete() -> None:
    paths = resolve_lab_paths("sample")
    exp = load_expectations(paths.expectations_file)
    assert len(exp.reachability) >= 20
    assert len(exp.paths) == 1
    assert exp.paths[0].routers == ["r1", "r2", "r4"]
    assert len(exp.failover) == 1
    assert exp.failover[0].cut_link == "r1-eth1--r2-eth1"
    assert len(exp.vlans) == 4
    assert resolve_host_ip("h2", exp, paths.topology_file) == "10.1.4.10"
    assert resolve_host_ip("10.1.1.1", exp, paths.topology_file) == "10.1.1.1"


def test_expectations_validation_error_includes_file_and_key(tmp_path: Path) -> None:
    bad = tmp_path / "expectations.yml"
    bad.write_text(
        "reachability:\n  - src: h1\n    dst: h2\n    expect: allow\n    protocol: tcp\n",
        encoding="utf-8",
    )
    with pytest.raises(ExpectationsError) as exc_info:
        load_expectations(bad)
    msg = str(exc_info.value)
    assert str(bad) in msg
    assert "reachability.0" in msg
    assert "port" in msg


def test_expectations_rejects_unknown_keys(tmp_path: Path) -> None:
    bad = tmp_path / "expectations.yml"
    bad.write_text("bogus_key: 123\n", encoding="utf-8")
    with pytest.raises(ExpectationsError) as exc_info:
        load_expectations(bad)
    assert "bogus_key" in str(exc_info.value)


def test_branch_lab_valid() -> None:
    paths = resolve_lab_paths("branch")
    exp = load_expectations(paths.expectations_file)
    routers = load_routers(paths.host_vars_dir)
    assert set(routers.keys()) == {"br1", "br2", "br3", "core1"}
    assert routers["br3"].platform == "routeros"
    validate_no_lockout(load_firewall_policy(paths.firewall_file))
    assert len(exp.reachability) == 5
    assert len(exp.paths) == 2


def test_new_lab_scaffolder_creates_valid_lab(tmp_path: Path) -> None:
    created = scaffold_lab("demo", labs_dir=tmp_path)
    exp = load_expectations(created / "expectations.yml")
    routers = load_routers(created / "host_vars")
    assert set(routers.keys()) == {"r1", "r2"}
    validate_no_lockout(load_firewall_policy(created / "firewall.yml"))
    assert len(exp.reachability) == 2
    assert exp.paths[0].routers == ["r1", "r2"]


def test_expectations_rejects_unknown_firewall_rule(tmp_path: Path) -> None:
    fw = tmp_path / "firewall.yml"
    fw.write_text(
        "rules:\n"
        "  - id: r1\n"
        "    chain: forward\n"
        "    src_zone: any\n"
        "    dst_zone: any\n"
        "    protocol: icmp\n"
        "    action: accept\n",
        encoding="utf-8",
    )
    bad = tmp_path / "expectations.yml"
    bad.write_text(
        "reachability:\n  - src: h1\n    dst: h2\n    expect: allow\n    rule: missing-rule\n",
        encoding="utf-8",
    )
    with pytest.raises(ExpectationsError) as exc_info:
        load_expectations(bad, firewall_file=fw)
    msg = str(exc_info.value)
    assert str(bad) in msg
    assert "reachability.0.rule" in msg
    assert "missing-rule" in msg
