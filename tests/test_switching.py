import pytest

from netlab import SwitchSpec, get_vlans


def test_switch_vlan_membership(switches: dict[str, SwitchSpec]) -> None:
    if not switches:
        pytest.skip("No switches in current inventory")
    for sw_name, spec in switches.items():
        vlans = {v.vlan_id: v for v in get_vlans(sw_name)}
        for expected in spec.vlans:
            assert expected.id in vlans, f"VLAN {expected.id} missing on {sw_name}"
            entry = vlans[expected.id]
            expected_tagged = sorted(
                p.name for p in spec.ports if p.mode == "trunk" and expected.id in p.allowed_vlans
            )
            expected_untagged = sorted(
                p.name for p in spec.ports if p.mode == "access" and p.access_vlan == expected.id
            )
            assert sorted(entry.tagged) == expected_tagged
            assert sorted(entry.untagged) == expected_untagged
