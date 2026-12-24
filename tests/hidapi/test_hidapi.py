import platform

from unittest import mock

import pytest

if platform.system() == "Linux":
    import hidapi.udev_impl as hidapi
else:
    import hidapi.hidapi_impl as hidapi


def test_find_paired_node():
    hidapi.enumerate(mock.Mock())


if platform.system() == "Linux":

    class UdevDevice:
        """A hidraw node. Its HID parent is None once the device is unplugged."""

        def __init__(self, node, hid_parent):
            self.device_node = node
            self.hid_parent = hid_parent

        def find_parent(self, subsystem):
            assert subsystem == "hid"
            return self.hid_parent

    RECEIVER = UdevDevice("/dev/hidraw0", {"HID_PHYS": "usb-1/input2", "HID_ID": "0003:0000046D:0000C52B"})
    UNPLUGGED = UdevDevice("/dev/hidraw1", None)
    PAIRED = UdevDevice("/dev/hidraw2", {"HID_PHYS": "usb-1/input2:1", "HID_ID": "0003:0000046D:00004082"})

    @pytest.fixture
    def udev(monkeypatch):
        """Replace udev with a list of hidraw nodes, one of them being unplugged during the scan."""
        pyudev = mock.Mock()
        pyudev.Devices.from_device_file.return_value = RECEIVER
        pyudev.Context.return_value.list_devices.return_value = [RECEIVER, UNPLUGGED, PAIRED]
        monkeypatch.setattr(hidapi, "pyudev", pyudev)
        return pyudev

    def test_find_paired_node_while_another_device_is_unplugged(udev):
        assert hidapi.find_paired_node("/dev/hidraw0", 1, 1) == "/dev/hidraw2"

    def test_find_paired_node_wpid_while_another_device_is_unplugged(udev):
        assert hidapi.find_paired_node_wpid("/dev/hidraw0", 1) == "4082"

    def test_find_paired_node_receiver_unplugged(udev):
        udev.Devices.from_device_file.return_value = UNPLUGGED
        assert hidapi.find_paired_node("/dev/hidraw0", 1, 1) is None
        assert hidapi.find_paired_node_wpid("/dev/hidraw0", 1) is None
