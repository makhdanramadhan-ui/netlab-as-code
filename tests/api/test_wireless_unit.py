from pathlib import Path

import pytest
from librouteros.exceptions import TrapError

from netlab.inventory import DEFAULT_INVENTORY_DIR, load_aps
from netlab.models import ApSpec, ApVlanSpec, RadioSpec, SsidSpec
from netlab.wireless import (
    REDACTED_VALUE,
    WirelessSecretError,
    probe_routeros_wifi_menu,
    redact_wireless_secrets,
    render_openwrt_uci,
    render_routeros_wifi,
    resolve_passphrase,
    validate_openwrt_uci,
    validate_routeros_wifi,
)


def test_load_aps_from_inventory() -> None:
    aps = load_aps(DEFAULT_INVENTORY_DIR)
    assert "ap1" in aps
    ap1 = aps["ap1"]
    assert ap1.platform == "openwrt"
    assert ap1.country == "US"
    assert [s.name for s in ap1.ssids] == ["Corp-Users", "Corp-Guest"]
    assert [s.vlan_id for s in ap1.ssids] == [10, 30]
    assert ap1.ssids[0].guest_isolation is False
    assert ap1.ssids[1].guest_isolation is True


def test_render_and_validate_openwrt_uci_with_redaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corp_secret = "CorpSecretPassphrase123!"
    guest_secret = "GuestSecretPassphrase456!"
    monkeypatch.setenv("NETLAB_WIFI_CORP_PSK", corp_secret)
    monkeypatch.setenv("NETLAB_WIFI_GUEST_PSK", guest_secret)

    ap1 = load_aps(DEFAULT_INVENTORY_DIR)["ap1"]
    net_redacted, wifi_redacted = render_openwrt_uci(ap1, redact=True)
    assert validate_openwrt_uci(net_redacted, wifi_redacted, ap1, expect_redacted=True) == []
    assert corp_secret not in wifi_redacted
    assert guest_secret not in wifi_redacted
    assert REDACTED_VALUE in wifi_redacted
    assert "option isolate '0'" in wifi_redacted
    assert "option isolate '1'" in wifi_redacted

    _, wifi_real = render_openwrt_uci(ap1, redact=False)
    assert corp_secret in wifi_real
    assert guest_secret in wifi_real
    scrubbed = redact_wireless_secrets(wifi_real, ap1)
    assert corp_secret not in scrubbed
    assert guest_secret not in scrubbed


def test_render_and_validate_routeros_wifi_and_chr_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "RouterOSWifiSecret789!"
    monkeypatch.setenv("NETLAB_WIFI_CORP_PSK", secret)
    monkeypatch.setenv("NETLAB_WIFI_GUEST_PSK", secret)

    ros_ap = ApSpec(
        name="ap-ros",
        platform="routeros",
        uplink="ether1",
        country="US",
        radios=(
            RadioSpec("radio0", "2g", 6, "HT20"),
            RadioSpec("radio1", "5g", 36, "VHT80"),
        ),
        vlans=(
            ApVlanSpec(10, "users", "bridge0"),
            ApVlanSpec(30, "guest", "bridge0"),
        ),
        ssids=(
            SsidSpec("Corp-Users", 10, "wpa3-psk", "NETLAB_WIFI_CORP_PSK", ("radio1",)),
            SsidSpec(
                "Corp-Guest",
                30,
                "wpa2-psk",
                "NETLAB_WIFI_GUEST_PSK",
                ("radio0",),
                guest_isolation=True,
            ),
        ),
    )

    rendered = render_routeros_wifi(ros_ap, redact=True)
    assert validate_routeros_wifi(rendered, ros_ap, expect_redacted=True) == []
    assert secret not in rendered
    assert REDACTED_VALUE in rendered
    assert "client-isolation=yes" in rendered
    assert "client-isolation=no" in rendered

    class _FakeApi:
        def __init__(self, has_wifi: bool) -> None:
            self._has_wifi = has_wifi

        def path(self, name: str):
            if not self._has_wifi and "wifi" in name:
                raise TrapError("no such command prefix")
            return []

    assert probe_routeros_wifi_menu(_FakeApi(has_wifi=True)) is True  # type: ignore[arg-type]
    assert probe_routeros_wifi_menu(_FakeApi(has_wifi=False)) is False  # type: ignore[arg-type]


def test_missing_passphrase_env_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("NETLAB_MISSING_TEST_PSK", raising=False)
    with pytest.raises(WirelessSecretError):
        resolve_passphrase("NETLAB_MISSING_TEST_PSK", required=True)
    assert resolve_passphrase("NETLAB_MISSING_TEST_PSK", required=False) == REDACTED_VALUE
