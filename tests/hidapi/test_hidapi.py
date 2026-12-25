import errno
import platform

from unittest import mock

import pytest

if platform.system() == "Linux":
    import hidapi.udev_impl as hidapi
else:
    import hidapi.hidapi_impl as hidapi


def test_find_paired_node():
    hidapi.enumerate(mock.Mock())


@pytest.mark.skipif(platform.system() != "Linux", reason="udev implementation only")
def test_open_path_raises_when_access_stays_denied():
    denied = PermissionError(errno.EACCES, "Permission denied")
    with mock.patch.object(hidapi.os, "open", side_effect=denied) as os_open, mock.patch.object(hidapi, "sleep"):
        with pytest.raises(PermissionError):
            hidapi.open_path("/dev/hidraw0")
    assert os_open.call_count == 3


@pytest.mark.skipif(platform.system() != "Linux", reason="udev implementation only")
def test_open_path_retries_when_access_is_denied_at_first():
    denied = PermissionError(errno.EACCES, "Permission denied")
    with mock.patch.object(hidapi.os, "open", side_effect=[denied, 7]) as os_open, mock.patch.object(hidapi, "sleep"):
        assert hidapi.open_path("/dev/hidraw0") == 7
    assert os_open.call_count == 2
