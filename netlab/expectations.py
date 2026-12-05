import os
import tempfile
from ipaddress import ip_address, ip_interface
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from netlab.firewall import load_firewall_policy
from netlab.lab import parse_topology_host_ips, resolve_lab_paths


class ExpectationsError(ValueError):
    pass


class PositionHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


class ReachabilityExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    src: str = Field(min_length=1)
    dst: str = Field(min_length=1)
    expect: Literal["allow", "deny"]
    protocol: Literal["icmp", "tcp", "udp"] = "icmp"
    port: int | None = Field(default=None, ge=1, le=65535)
    rule: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _validate_protocol_port(self) -> "ReachabilityExpectation":
        if self.protocol in ("tcp", "udp") and self.port is None:
            raise ValueError(f"protocol '{self.protocol}' requires 'port'")
        if self.protocol == "icmp" and self.port is not None:
            raise ValueError("protocol 'icmp' does not accept 'port'")
        return self

    @property
    def test_id(self) -> str:
        if self.protocol == "icmp":
            return f"reach[{self.src}->{self.dst}:{self.expect}]"
        return f"reach[{self.src}->{self.dst}:{self.expect}:{self.protocol}/{self.port}]"


class PathExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    src: str = Field(min_length=1)
    dst: str = Field(min_length=1)
    routers: list[str] = Field(min_length=1)
    rule: str | None = Field(default=None, min_length=1)

    @property
    def test_id(self) -> str:
        return f"path[{self.src}->{self.dst}:{'->'.join(self.routers)}]"


class FailoverExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    src: str = Field(min_length=1)
    dst: str = Field(min_length=1)
    cut_link: str = Field(min_length=1)
    expected_path: list[str] = Field(min_length=1)
    max_convergence_s: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _validate_cut_link(self) -> "FailoverExpectation":
        if "--" not in self.cut_link:
            raise ValueError("cut_link must use '<nodeA>-<ifaceA>--<nodeB>-<ifaceB>' format")
        left, right = self.cut_link.split("--", 1)
        if "-" not in left or "-" not in right:
            raise ValueError("cut_link endpoints must include node and interface separated by '-'")
        return self

    @property
    def test_id(self) -> str:
        return f"failover[{self.src}->{self.dst}:cut={self.cut_link}]"


class VlanExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1)
    vlan_id: int = Field(ge=1, le=4094)
    switch: str | None = None
    port: str | None = None
    gateway: str | None = None

    @property
    def test_id(self) -> str:
        if self.switch:
            return f"vlan[{self.host}:{self.switch}:vlan{self.vlan_id}]"
        return f"vlan[{self.host}:vlan{self.vlan_id}]"


class LabExpectations(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hosts: dict[str, str] = Field(default_factory=dict)
    positions: dict[str, PositionHint] = Field(default_factory=dict)
    reachability: list[ReachabilityExpectation] = Field(default_factory=list)
    paths: list[PathExpectation] = Field(default_factory=list)
    failover: list[FailoverExpectation] = Field(default_factory=list)
    vlans: list[VlanExpectation] = Field(default_factory=list)


def _format_validation_error(path: Path, exc: ValidationError) -> str:
    lines: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<root>"
        msg = err.get("msg", "invalid value")
        lines.append(f"{path}: {loc}: {msg}")
    return "\n".join(lines)


def _validate_rule_refs(
    exp: LabExpectations,
    exp_path: Path,
    firewall_file: Path | None,
) -> None:
    refs: list[tuple[str, int, str]] = []
    for idx, item in enumerate(exp.reachability):
        if item.rule is not None:
            refs.append(("reachability", idx, item.rule))
    for idx, item in enumerate(exp.paths):
        if item.rule is not None:
            refs.append(("paths", idx, item.rule))
    if not refs:
        return

    fw_path = firewall_file if firewall_file is not None else exp_path.parent / "firewall.yml"
    if not fw_path.exists():
        section, idx, rule_id = refs[0]
        raise ExpectationsError(
            f"{exp_path}: {section}.{idx}.rule: firewall policy not found at {fw_path} "
            f"to validate rule '{rule_id}'"
        )
    known_rules = {r.id for r in load_firewall_policy(fw_path).rules}
    errors = [
        f"{exp_path}: {section}.{idx}.rule: unknown firewall rule '{rule_id}' (not in {fw_path})"
        for section, idx, rule_id in refs
        if rule_id not in known_rules
    ]
    if errors:
        raise ExpectationsError("\n".join(errors))


def load_expectations(
    path: Path | None = None,
    firewall_file: Path | None = None,
) -> LabExpectations:
    target = path if path is not None else resolve_lab_paths().expectations_file
    if not target.exists():
        if path is not None:
            raise ExpectationsError(f"{target}: file not found")
        return LabExpectations()

    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ExpectationsError(f"{target}: invalid YAML: {exc}") from exc

    if raw is None:
        return LabExpectations()
    if not isinstance(raw, dict):
        raise ExpectationsError(f"{target}: <root>: expected YAML mapping")

    try:
        exp = LabExpectations.model_validate(raw)
    except ValidationError as exc:
        raise ExpectationsError(_format_validation_error(target, exc)) from exc

    resolved_fw = firewall_file
    if resolved_fw is None and path is None:
        resolved_fw = resolve_lab_paths().firewall_file
    _validate_rule_refs(exp, target, resolved_fw)
    return exp


def resolve_host_ip(
    target: str,
    expectations: LabExpectations,
    topology_file: Path | None = None,
) -> str:
    try:
        ip_address(target)
        return target
    except ValueError:
        pass

    if target in expectations.hosts:
        raw_ip = expectations.hosts[target]
        try:
            return str(ip_interface(raw_ip).ip)
        except ValueError as exc:
            raise ExpectationsError(f"hosts.{target}: invalid IP '{raw_ip}'") from exc

    topo = topology_file or resolve_lab_paths().topology_file
    topo_ips = parse_topology_host_ips(topo)
    if target in topo_ips:
        return topo_ips[target]

    raise ExpectationsError(f"Cannot resolve host '{target}' to an IP address")


def _roundtrip_yaml() -> YAML:
    ryaml = YAML()
    ryaml.preserve_quotes = True
    return ryaml


def _atomic_write_yaml(ryaml: YAML, data: CommentedMap, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            ryaml.dump(data, handle)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def save_positions(path: Path, positions: dict[str, PositionHint]) -> dict[str, PositionHint]:
    ryaml = _roundtrip_yaml()
    if path.exists():
        loaded = ryaml.load(path.read_text(encoding="utf-8"))
        if loaded is None:
            data = CommentedMap()
        elif isinstance(loaded, CommentedMap):
            data = loaded
        elif isinstance(loaded, dict):
            data = CommentedMap(loaded)
        else:
            raise ExpectationsError(f"{path}: <root>: expected YAML mapping")
    else:
        data = CommentedMap()
        ryaml.explicit_start = True

    existing = data.get("positions")
    if isinstance(existing, CommentedMap):
        pos_map = existing
    elif isinstance(existing, dict):
        pos_map = CommentedMap(existing)
        data["positions"] = pos_map
    else:
        pos_map = CommentedMap()
        if "hosts" in data:
            keys = list(data.keys())
            data.insert(keys.index("hosts") + 1, "positions", pos_map)
        else:
            data["positions"] = pos_map

    for node_name, hint in positions.items():
        entry = CommentedMap([("x", hint.x), ("y", hint.y)])
        entry.fa.set_flow_style()
        pos_map[node_name] = entry

    try:
        validated = LabExpectations.model_validate(dict(data))
    except ValidationError as exc:
        raise ExpectationsError(_format_validation_error(path, exc)) from exc

    _atomic_write_yaml(ryaml, data, path)
    return dict(validated.positions)


def delete_positions(path: Path) -> None:
    if not path.exists():
        return
    ryaml = _roundtrip_yaml()
    loaded = ryaml.load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or "positions" not in loaded:
        return
    data = loaded if isinstance(loaded, CommentedMap) else CommentedMap(loaded)
    del data["positions"]
    _atomic_write_yaml(ryaml, data, path)
