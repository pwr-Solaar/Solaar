import errno

from unittest import mock

import pytest

from solaar import cli


@pytest.mark.parametrize("name", ["receivers", "receivers_and_devices"])
def test_inaccessible_device_does_not_hide_the_others(name, capsys):
    denied = mock.Mock(path="/dev/hidraw0", isDevice=False)
    fine = mock.Mock(path="/dev/hidraw1", isDevice=False)

    def create_receiver(_low_level, device_info):
        if device_info is denied:
            raise PermissionError(errno.EACCES, "Permission denied", device_info.path)
        return "receiver"

    with mock.patch.object(cli.base, name, return_value=[denied, fine]):
        with mock.patch.object(cli.receiver, "create_receiver", create_receiver):
            assert list(getattr(cli, "_" + name)()) == ["receiver"]
    assert "/dev/hidraw0" in capsys.readouterr().err
