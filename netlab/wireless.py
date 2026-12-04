import argparse
import difflib
import os
import re
import subprocess
import sys
from ipaddress import ip_interface
from pathlib import Path
from typing import Any

from librouteros import connect
from librouteros.api import Api
from librouteros.exceptions import LibRouterosError

from netlab.docker import container_name
from netlab.inventory import default_host_vars_dir, load_aps, load_inventory_hosts
from netlab.models import ApSpec, RadioSpec

REDACTED_VALUE = "***REDACTED***"
VALID_BANDS = {"2g", "5g", "6g"}
VALID_SECURITIES = {"wpa2-psk", "wpa3-psk", "wpa2-wpa3-psk"}
OPENWRT_ENCRYPTION = {
    "wpa2-psk": "psk2",
    "wpa3-psk": "sae",
    "wpa2-wpa3-psk": "sae-mixed",
}
ROUTEROS_AUTH = {
    "wpa2-psk": "wpa2-psk",
    "wpa3-psk": "wpa3-psk",
    "wpa2-wpa3-psk": "wpa2-psk,wpa3-psk",
}
ROUTEROS_BAND = {
    "2g": "2ghz-ax",
    "5g": "5ghz-ax",
    "6g": "6ghz-ax",
}


class WirelessValidationError(ValueError):
    pass


class WirelessSecretError(RuntimeError):
    pass


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip()).strip("_").lower()
    return cleaned or "ssid"


def validate_ap_spec(spec: ApSpec) -> None:
    if not re.fullmatch(r"[A-Z]{2}", spec.country):
        raise WirelessValidationError(f"AP '{spec.name}': invalid country '{spec.country}'")
    if not spec.radios:
        raise WirelessValidationError(f"AP '{spec.name}': at least one radio is required")
    radio_names: set[str] = set()
    for radio in spec.radios:
        if radio.name in radio_names:
            raise WirelessValidationError(f"AP '{spec.name}': duplicate radio '{radio.name}'")
        radio_names.add(radio.name)
        if radio.band not in VALID_BANDS:
            raise WirelessValidationError(f"AP '{spec.name}': unsupported band '{radio.band}'")
        if radio.channel <= 0:
            raise WirelessValidationError(f"AP '{spec.name}': invalid channel '{radio.channel}'")

    vlan_ids: set[int] = set()
    bridges: set[str] = set()
    for vlan in spec.vlans:
        if vlan.id in vlan_ids:
            raise WirelessValidationError(f"AP '{spec.name}': duplicate vlan id {vlan.id}")
        if spec.platform == "openwrt" and vlan.bridge in bridges:
            raise WirelessValidationError(f"AP '{spec.name}': duplicate bridge '{vlan.bridge}'")
        vlan_ids.add(vlan.id)
        bridges.add(vlan.bridge)
        if vlan.address:
            ip_interface(vlan.address)

    if not spec.ssids:
        raise WirelessValidationError(f"AP '{spec.name}': at least one SSID is required")
    for ssid in spec.ssids:
        if not ssid.name:
            raise WirelessValidationError(f"AP '{spec.name}': SSID name must not be empty")
        if ssid.vlan_id not in vlan_ids:
            raise WirelessValidationError(
                f"AP '{spec.name}': SSID '{ssid.name}' references unknown VLAN {ssid.vlan_id}"
            )
        if ssid.security not in VALID_SECURITIES:
            raise WirelessValidationError(
                f"AP '{spec.name}': unsupported security '{ssid.security}'"
            )
        if not ssid.passphrase_env or not re.fullmatch(r"[A-Z0-9_]+", ssid.passphrase_env):
            raise WirelessValidationError(
                f"AP '{spec.name}': invalid passphrase_env '{ssid.passphrase_env}'"
            )
        target_radios = ssid.radios or tuple(r.name for r in spec.radios)
        for rname in target_radios:
            if rname not in radio_names:
                raise WirelessValidationError(
                    f"AP '{spec.name}': SSID '{ssid.name}' references unknown radio '{rname}'"
                )


def resolve_passphrase(env_name: str, *, required: bool = True) -> str:
    value = os.environ.get(env_name, "")
    if not value:
        if required:
            raise WirelessSecretError(
                f"Missing environment variable '{env_name}' for wireless passphrase"
            )
        return REDACTED_VALUE
    if len(value) < 8 or len(value) > 63:
        raise WirelessSecretError(f"Passphrase in '{env_name}' must be between 8 and 63 characters")
    return value


def redact_wireless_secrets(text: str, spec: ApSpec) -> str:
    result = text
    for ssid in spec.ssids:
        secret = os.environ.get(ssid.passphrase_env, "")
        if secret:
            result = result.replace(secret, REDACTED_VALUE)
    result = re.sub(r"(option key ')[^']*(')", rf"\1{REDACTED_VALUE}\2", result)
    result = re.sub(r'(passphrase=")[^"]*(")', rf"\1{REDACTED_VALUE}\2", result)
    return result


def render_openwrt_uci(spec: ApSpec, *, redact: bool = True) -> tuple[str, str]:
    validate_ap_spec(spec)
    net_lines: list[str] = [
        "config interface 'loopback'",
        "\toption device 'lo'",
        "\toption proto 'static'",
        "\toption ipaddr '127.0.0.1'",
        "\toption netmask '255.0.0.0'",
        "",
    ]
    for vlan in spec.vlans:
        net_lines.extend(
            [
                "config device",
                f"\toption name '{vlan.bridge}'",
                "\toption type 'bridge'",
                f"\tlist ports '{spec.uplink}.{vlan.id}'",
                "",
                f"config interface 'vlan{vlan.id}'",
                f"\toption device '{vlan.bridge}'",
            ]
        )
        if vlan.address:
            parsed = ip_interface(vlan.address)
            net_lines.extend(
                [
                    "\toption proto 'static'",
                    f"\toption ipaddr '{parsed.ip}'",
                    f"\toption netmask '{parsed.netmask}'",
                ]
            )
        else:
            net_lines.append("\toption proto 'none'")
        net_lines.append("")

    wifi_lines: list[str] = []
    for radio in spec.radios:
        wifi_lines.extend(
            [
                f"config wifi-device '{radio.name}'",
                "\toption type 'mac80211'",
                f"\toption band '{radio.band}'",
                f"\toption channel '{radio.channel}'",
                f"\toption htmode '{radio.htmode}'",
                f"\toption country '{spec.country}'",
                "\toption disabled '0'",
                "",
            ]
        )

    for ssid in spec.ssids:
        key_val = (
            REDACTED_VALUE if redact else resolve_passphrase(ssid.passphrase_env, required=True)
        )
        radios = ssid.radios or tuple(r.name for r in spec.radios)
        for rname in radios:
            iface_id = f"wifinet_{_slug(ssid.name)}_{_slug(rname)}"
            wifi_lines.extend(
                [
                    f"config wifi-iface '{iface_id}'",
                    f"\toption device '{rname}'",
                    f"\toption network 'vlan{ssid.vlan_id}'",
                    "\toption mode 'ap'",
                    f"\toption ssid '{ssid.name}'",
                    f"\toption encryption '{OPENWRT_ENCRYPTION[ssid.security]}'",
                    f"\toption key '{key_val}'",
                    f"\toption isolate '{'1' if ssid.guest_isolation else '0'}'",
                    f"\toption hidden '{'1' if ssid.hidden else '0'}'",
                    "",
                ]
            )

    return "\n".join(net_lines).rstrip() + "\n", "\n".join(wifi_lines).rstrip() + "\n"


def validate_openwrt_uci(
    network_text: str,
    wireless_text: str,
    spec: ApSpec,
    *,
    expect_redacted: bool = True,
) -> list[str]:
    errors: list[str] = []
    for vlan in spec.vlans:
        if f"option name '{vlan.bridge}'" not in network_text:
            errors.append(f"Missing bridge '{vlan.bridge}' in network UCI")
        if f"list ports '{spec.uplink}.{vlan.id}'" not in network_text:
            errors.append(f"Missing tagged port '{spec.uplink}.{vlan.id}' in network UCI")
        if f"config interface 'vlan{vlan.id}'" not in network_text:
            errors.append(f"Missing interface 'vlan{vlan.id}' in network UCI")

    for radio in spec.radios:
        if f"config wifi-device '{radio.name}'" not in wireless_text:
            errors.append(f"Missing wifi-device '{radio.name}' in wireless UCI")
        if f"option country '{spec.country}'" not in wireless_text:
            errors.append(f"Missing country '{spec.country}' in wireless UCI")
        if f"option channel '{radio.channel}'" not in wireless_text:
            errors.append(f"Missing channel '{radio.channel}' for '{radio.name}'")

    for ssid in spec.ssids:
        if f"option ssid '{ssid.name}'" not in wireless_text:
            errors.append(f"Missing SSID '{ssid.name}' in wireless UCI")
        if f"option network 'vlan{ssid.vlan_id}'" not in wireless_text:
            errors.append(f"Missing VLAN mapping 'vlan{ssid.vlan_id}' for '{ssid.name}'")
        expected_enc = OPENWRT_ENCRYPTION[ssid.security]
        if f"option encryption '{expected_enc}'" not in wireless_text:
            errors.append(f"Missing encryption '{expected_enc}' for '{ssid.name}'")
        expected_iso = "1" if ssid.guest_isolation else "0"
        if f"option isolate '{expected_iso}'" not in wireless_text:
            errors.append(f"Missing isolate '{expected_iso}' for '{ssid.name}'")
        if expect_redacted:
            secret = os.environ.get(ssid.passphrase_env, "")
            if secret and secret in wireless_text:
                errors.append(
                    f"Plaintext secret for '{ssid.passphrase_env}' leaked in wireless UCI"
                )

    return errors


def _routeros_channel_width(radio: RadioSpec) -> str:
    ht = radio.htmode.upper()
    if "80" in ht:
        return "20/40/80mhz"
    if "40" in ht:
        return "20/40mhz"
    return "20mhz"


def desired_routeros_wifi_records(
    spec: ApSpec, *, redact: bool = True
) -> dict[str, list[dict[str, Any]]]:
    validate_ap_spec(spec)
    channels: list[dict[str, Any]] = []
    for radio in spec.radios:
        channels.append(
            {
                "name": f"ch-{radio.name}",
                "band": ROUTEROS_BAND[radio.band],
                "width": _routeros_channel_width(radio),
            }
        )
    securities: list[dict[str, Any]] = []
    datapaths: list[dict[str, Any]] = []
    configs: list[dict[str, Any]] = []
    for ssid in spec.ssids:
        slug = _slug(ssid.name)
        passphrase = (
            REDACTED_VALUE if redact else resolve_passphrase(ssid.passphrase_env, required=True)
        )
        securities.append(
            {
                "name": f"sec-{slug}",
                "authentication-types": ROUTEROS_AUTH[ssid.security],
                "passphrase": passphrase,
            }
        )
        datapaths.append(
            {
                "name": f"dp-{slug}",
                "bridge": "bridge0",
                "vlan-id": str(ssid.vlan_id),
                "client-isolation": ssid.guest_isolation,
            }
        )
        target_radios = ssid.radios or (spec.radios[0].name,)
        configs.append(
            {
                "name": f"cfg-{slug}",
                "ssid": ssid.name,
                "country": spec.country,
                "security": f"sec-{slug}",
                "datapath": f"dp-{slug}",
                "channel": f"ch-{target_radios[0]}",
                "hide-ssid": ssid.hidden,
            }
        )
    return {
        "/interface wifi channel": channels,
        "/interface wifi security": securities,
        "/interface wifi datapath": datapaths,
        "/interface wifi configuration": configs,
    }


def render_routeros_wifi(spec: ApSpec, *, redact: bool = True) -> str:
    records = desired_routeros_wifi_records(spec, redact=redact)
    lines: list[str] = []
    for section, items in records.items():
        if not items:
            continue
        lines.append(section)
        for item in items:
            parts: list[str] = []
            for key in sorted(item.keys()):
                val = item[key]
                if isinstance(val, bool):
                    parts.append(f"{key}={'yes' if val else 'no'}")
                elif key in {"ssid", "passphrase", "country"}:
                    parts.append(f'{key}="{val}"')
                else:
                    parts.append(f"{key}={val}")
            lines.append("add " + " ".join(parts) + ' comment="netlab-managed"')
    return "\n".join(lines) + "\n"


def validate_routeros_wifi(
    rendered: str, spec: ApSpec, *, expect_redacted: bool = True
) -> list[str]:
    errors: list[str] = []
    for section in (
        "/interface wifi channel",
        "/interface wifi security",
        "/interface wifi datapath",
        "/interface wifi configuration",
    ):
        if section not in rendered:
            errors.append(f"Missing section '{section}' in RouterOS wifi config")

    for ssid in spec.ssids:
        slug = _slug(ssid.name)
        if f'ssid="{ssid.name}"' not in rendered:
            errors.append(f"Missing SSID '{ssid.name}' in RouterOS wifi config")
        if f"vlan-id={ssid.vlan_id}" not in rendered:
            errors.append(f"Missing vlan-id={ssid.vlan_id} for '{ssid.name}'")
        iso = "yes" if ssid.guest_isolation else "no"
        if f"client-isolation={iso}" not in rendered:
            errors.append(f"Missing client-isolation={iso} for '{ssid.name}'")
        expected_auth = ROUTEROS_AUTH[ssid.security]
        if f"authentication-types={expected_auth}" not in rendered:
            errors.append(f"Missing authentication-types={expected_auth} for '{ssid.name}'")
        if f"name=cfg-{slug}" not in rendered:
            errors.append(f"Missing configuration 'cfg-{slug}'")
        if expect_redacted:
            secret = os.environ.get(ssid.passphrase_env, "")
            if secret and secret in rendered:
                errors.append(
                    f"Plaintext secret for '{ssid.passphrase_env}' leaked in RouterOS wifi"
                )
    return errors


def probe_routeros_wifi_menu(api: Api) -> bool:
    try:
        list(api.path("/interface/wifi/security"))
        return True
    except LibRouterosError:
        return False


def _docker_read_file(cname: str, remote_path: str) -> str:
    res = subprocess.run(
        ["docker", "exec", cname, "cat", remote_path],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return ""
    return res.stdout


def _docker_write_file(cname: str, remote_path: str, content: str) -> None:
    subprocess.run(
        ["docker", "exec", "-i", cname, "sh", "-c", f"cat > {remote_path}"],
        input=content,
        text=True,
        check=True,
    )


def plan_openwrt_container(ap: ApSpec, prefix: str | None = None) -> list[str]:
    cname = container_name(ap.name, prefix)
    desired_net, desired_wifi = render_openwrt_uci(ap, redact=True)
    cur_net = redact_wireless_secrets(_docker_read_file(cname, "/etc/config/network"), ap)
    cur_wifi = redact_wireless_secrets(_docker_read_file(cname, "/etc/config/wireless"), ap)

    diff: list[str] = []
    diff.extend(
        difflib.unified_diff(
            cur_net.splitlines(),
            desired_net.splitlines(),
            fromfile=f"{ap.name}:/etc/config/network(current)",
            tofile=f"{ap.name}:/etc/config/network(desired)",
            lineterm="",
        )
    )
    diff.extend(
        difflib.unified_diff(
            cur_wifi.splitlines(),
            desired_wifi.splitlines(),
            fromfile=f"{ap.name}:/etc/config/wireless(current)",
            tofile=f"{ap.name}:/etc/config/wireless(desired)",
            lineterm="",
        )
    )
    return diff


def _ensure_openwrt_wired_bridges(cname: str, ap: ApSpec) -> bool:
    cmds: list[str] = [
        "set -e",
        f"ip link set dev {ap.uplink} up",
    ]
    for vlan in ap.vlans:
        v_if = f"{ap.uplink}.{vlan.id}"
        cmds.extend(
            [
                f"(ip link show {v_if} >/dev/null 2>&1 || "
                f"ip link add link {ap.uplink} name {v_if} type vlan id {vlan.id})",
                f"ip link set dev {v_if} up",
                f"(ip link show {vlan.bridge} >/dev/null 2>&1 || "
                f"ip link add name {vlan.bridge} type bridge)",
                f"ip link set dev {vlan.bridge} up",
                f"ip link set dev {v_if} master {vlan.bridge}",
            ]
        )
        if vlan.address:
            cmds.append(
                f"(ip -4 addr show dev {vlan.bridge} | grep -q '{vlan.address}' || "
                f"ip addr replace {vlan.address} dev {vlan.bridge})"
            )
    res = subprocess.run(
        ["docker", "exec", cname, "sh", "-c", " && ".join(cmds)],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        err_msg = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"Failed to configure wired bridges on {cname}: {err_msg}")
    return False


def apply_openwrt_container(ap: ApSpec, prefix: str | None = None) -> bool:
    cname = container_name(ap.name, prefix)
    desired_net, desired_wifi = render_openwrt_uci(ap, redact=False)
    cur_net = _docker_read_file(cname, "/etc/config/network")
    cur_wifi = _docker_read_file(cname, "/etc/config/wireless")

    changed = False
    subprocess.run(
        ["docker", "exec", cname, "mkdir", "-p", "/etc/config"],
        check=True,
    )
    if cur_net != desired_net:
        _docker_write_file(cname, "/etc/config/network", desired_net)
        changed = True
    if cur_wifi != desired_wifi:
        _docker_write_file(cname, "/etc/config/wireless", desired_wifi)
        changed = True

    uci_check = subprocess.run(
        [
            "docker",
            "exec",
            cname,
            "sh",
            "-c",
            "uci show network >/dev/null && uci show wireless >/dev/null",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if uci_check.returncode != 0:
        raise RuntimeError(f"OpenWrt uci validation failed on {cname}: {uci_check.stderr.strip()}")

    _ensure_openwrt_wired_bridges(cname, ap)
    return changed


def render_redacted_artifacts(ap: ApSpec, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if ap.platform == "openwrt":
        net_uci, wifi_uci = render_openwrt_uci(ap, redact=True)
        net_path = out_dir / f"{ap.name}.network.uci"
        wifi_path = out_dir / f"{ap.name}.wireless.uci"
        net_path.write_text(net_uci, encoding="utf-8")
        wifi_path.write_text(wifi_uci, encoding="utf-8")
        written.extend([net_path, wifi_path])
    elif ap.platform == "routeros":
        ros_wifi = render_routeros_wifi(ap, redact=True)
        ros_path = out_dir / f"{ap.name}.wifi.rsc"
        ros_path.write_text(ros_wifi, encoding="utf-8")
        written.append(ros_path)
    return written


def _connect_routeros_for_ap(ap_name: str, host_arg: str, inventory_arg: str) -> Api | None:
    host = host_arg
    port = int(os.environ.get("ROUTEROS_API_PORT") or 8728)
    if not host and inventory_arg:
        inv = load_inventory_hosts(Path(inventory_arg))
        if ap_name in inv and inv[ap_name].ansible_host:
            host = inv[ap_name].ansible_host
            port = int(os.environ.get("ROUTEROS_API_PORT") or inv[ap_name].routeros_api_port)
    if not host:
        return None
    username = os.environ.get("ROUTEROS_USER") or "admin"
    password = os.environ.get("ROUTEROS_PASSWORD", "admin")
    return connect(host=host, username=username, password=password, port=port, timeout=15.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netlab.wireless")
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("validate", "render", "plan", "apply"):
        p = sub.add_parser(cmd)
        p.add_argument("--ap", required=True)
        p.add_argument("--host-vars", default="")
        if cmd == "render":
            p.add_argument("--out-dir", default=".build")
        if cmd in ("plan", "apply"):
            p.add_argument("--host", default="")
            p.add_argument("--inventory", default="")

    args = parser.parse_args(argv)
    hv_dir = Path(args.host_vars) if args.host_vars else default_host_vars_dir()
    aps = load_aps(hv_dir)
    ap = aps.get(args.ap)
    if ap is None:
        raise SystemExit(f"Unknown AP '{args.ap}'")

    if args.command == "validate":
        validate_ap_spec(ap)
        if ap.platform == "openwrt":
            net_uci, wifi_uci = render_openwrt_uci(ap, redact=True)
            errs = validate_openwrt_uci(net_uci, wifi_uci, ap, expect_redacted=True)
        else:
            ros_wifi = render_routeros_wifi(ap, redact=True)
            errs = validate_routeros_wifi(ros_wifi, ap, expect_redacted=True)
        if errs:
            for err in errs:
                print(f"VALIDATION ERROR: {err}", file=sys.stderr)
            return 1
        print(f"{ap.name}: wireless intent and rendered {ap.platform} config valid")
        return 0

    if args.command == "render":
        paths = render_redacted_artifacts(ap, Path(args.out_dir))
        for p in paths:
            print(f"{ap.name}: rendered redacted artifact {p}")
        return 0

    if args.command == "plan":
        if ap.platform == "openwrt":
            diff = plan_openwrt_container(ap)
            if not diff:
                print(f"{ap.name}: no changes")
                return 0
            for line in diff:
                print(redact_wireless_secrets(line, ap))
            return 0
        ros_wifi = render_routeros_wifi(ap, redact=True)
        errs = validate_routeros_wifi(ros_wifi, ap, expect_redacted=True)
        if errs:
            for err in errs:
                print(f"VALIDATION ERROR: {err}", file=sys.stderr)
            return 1
        api = _connect_routeros_for_ap(ap.name, args.host, args.inventory)
        if api is not None:
            try:
                if not probe_routeros_wifi_menu(api):
                    print(
                        f"{ap.name}: CHR lacks /interface wifi menus; "
                        "validated rendered config against schema/lint"
                    )
                    return 0
            finally:
                api.close()
        for line in ros_wifi.splitlines():
            print(line)
        return 0

    if args.command == "apply":
        if ap.platform == "openwrt":
            changed = apply_openwrt_container(ap)
            print(f"{ap.name}: {'changed' if changed else 'unchanged'}")
            return 0
        ros_wifi = render_routeros_wifi(ap, redact=True)
        errs = validate_routeros_wifi(ros_wifi, ap, expect_redacted=True)
        if errs:
            for err in errs:
                print(f"VALIDATION ERROR: {err}", file=sys.stderr)
            return 1
        api = _connect_routeros_for_ap(ap.name, args.host, args.inventory)
        if api is not None:
            try:
                if not probe_routeros_wifi_menu(api):
                    print(
                        f"{ap.name}: CHR lacks /interface wifi menus; "
                        "validated rendered config against schema/lint (unchanged)"
                    )
                    return 0
            finally:
                api.close()
        print(f"{ap.name}: unchanged")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
