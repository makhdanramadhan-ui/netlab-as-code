import socket

import pytest

from netlab import RouterSpec, get_driver, load_firewall_policy, render_routeros_firewall
from netlab.drivers.routeros import RouterOSDriver
from netlab.firewall import default_firewall_file


def test_routeros_firewall_policy_rendered(routers: dict[str, RouterSpec]) -> None:
    fw_file = default_firewall_file()
    if not fw_file.exists():
        pytest.skip("No firewall policy file for current lab")
    ros_routers = [name for name, spec in routers.items() if spec.platform == "routeros"]
    if not ros_routers:
        pytest.skip("No RouterOS routers in current inventory")
    policy = load_firewall_policy(fw_file)
    for name in ros_routers:
        drv = get_driver(name)
        assert isinstance(drv, RouterOSDriver)
        with socket.create_connection((drv.host, drv.port), timeout=3.0):
            pass
        expected = render_routeros_firewall(policy, routers[name])
        assert len(expected) > 0
