from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from logitech_receiver.device import Device
from solaar.ui import config_panel
from solaar.ui import window


class Receiver:
    path = "/synthetic/receiver"
    may_unpair = True

    def __init__(self):
        self.slots = {1}

    def __contains__(self, number):
        return number in self.slots


@pytest.fixture
def device():
    device = Device.__new__(Device)
    device.receiver = Receiver()
    device.number = 1
    device.wpid = "DEMO"
    device.handle = None
    device.close = Mock()
    return device


@pytest.mark.parametrize("online", [True, False])
def test_refresh_valid_device(monkeypatch, device, online):
    device.online = online
    device._settings = [SimpleNamespace(name="sample")]
    device._feature_settings_checked = True
    device._persister = Mock()
    box = Mock(_last_device=(device.receiver.path, device.number))
    control = Mock()
    read = Mock()
    monkeypatch.setattr(config_panel, "_box", box)
    monkeypatch.setattr(config_panel, "_items", {(device.receiver.path, device.number, "sample"): control})
    monkeypatch.setattr(config_panel, "_read_async", read)

    config_panel.update(device)

    box.set_visible.assert_called_once_with(True)
    read.assert_called_once_with(device.settings[0], False, control, online, device.persister.get_sensitivity.return_value)


def test_refresh_after_unpair_during_battery_read(monkeypatch, device):
    device.online = True
    device.battery_info = SimpleNamespace(level=None, voltage=None, light_level=None)
    device.link_encrypted = None

    def unpair():
        assert device
        device.receiver.slots.remove(device.number)
        device.wpid = None
        device.online = False

    device.read_battery = unpair
    box = Mock(_last_device=(device.receiver.path, device.number))
    monkeypatch.setattr(config_panel, "_box", box)
    read = Mock()
    monkeypatch.setattr(config_panel, "_read_async", read)

    window._update_device_panel(device, Mock(), Mock(), full=True)

    assert not device
    box.set_visible.assert_called_once_with(False)
    read.assert_not_called()
