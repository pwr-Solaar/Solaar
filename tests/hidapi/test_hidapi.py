import platform

from unittest import mock

import pytest

if platform.system() == "Linux":
    import hidapi.udev_impl as hidapi
else:
    import hidapi.hidapi_impl as hidapi


def test_find_paired_node():
    hidapi.enumerate(mock.Mock())


@pytest.mark.skipif(platform.system() != "Linux", reason="udev is only used on Linux")
def test_monitor_glib_keeps_watching_when_there_is_no_device():
    glib = mock.Mock()
    device = mock.Mock(action="add")
    monitor = mock.Mock()
    monitor.poll.side_effect = [None, device]
    # what pyudev does in Monitor.receive_device
    monitor.receive_device.side_effect = lambda: (lambda d: (d.action, d))(monitor.poll())
    callback = mock.Mock()

    with (
        mock.patch.object(hidapi.pyudev, "Context"),
        mock.patch.object(hidapi.pyudev.Monitor, "from_netlink", return_value=monitor),
        mock.patch.object(hidapi, "_match", return_value="device info"),
    ):
        hidapi.monitor_glib(glib, callback, mock.Mock())
        process_event, *args = glib.io_add_watch_full.call_args.args[3:]

        # GLib removes the watch unless the function returns True
        assert process_event(monitor, glib.IO_IN, *args) is True
        glib.idle_add.assert_not_called()

        assert process_event(monitor, glib.IO_IN, *args) is True
        glib.idle_add.assert_called_once_with(callback, "add", "device info")
