import threading

import pytest

from logitech_receiver import base
from logitech_receiver import exceptions
from logitech_receiver import listener


class HidapiMock:
    def __init__(self):
        self.closed_handles = []
        self.written_handles = []
        self.is_write_failing = False

    def close(self, handle):
        assert handle not in self.closed_handles
        self.closed_handles.append(handle)

    def read(self, handle, _bytes_count, _timeout_milliseconds):
        assert handle not in self.closed_handles
        return b""

    def write(self, handle, _data):
        assert handle not in self.closed_handles
        if self.is_write_failing:
            raise OSError("IOHIDDeviceSetReport failed")
        self.written_handles.append(handle)


def test_threaded_handle_usable_after_failed_write(monkeypatch):
    native_handle = 1000
    hidapi_mock = HidapiMock()
    monkeypatch.setattr(base, "hidapi", hidapi_mock)
    threaded_handle = listener._ThreadedHandle(threading.Thread(), "path", native_handle)

    hidapi_mock.is_write_failing = True
    with pytest.raises(exceptions.NoReceiver):
        base.request(threaded_handle, 1, 0x0100, no_reply=True)

    hidapi_mock.is_write_failing = False
    base.request(threaded_handle, 1, 0x0100, no_reply=True)
    threaded_handle.close()

    assert hidapi_mock.written_handles == [native_handle]
    assert hidapi_mock.closed_handles == [native_handle]


def test_closed_threaded_handle_raises_no_receiver(monkeypatch):
    monkeypatch.setattr(base, "hidapi", HidapiMock())
    threaded_handle = listener._ThreadedHandle(threading.Thread(), "path", 1000)
    threaded_handle.close()

    with pytest.raises(exceptions.NoReceiver):
        int(threaded_handle)
    assert base.request(threaded_handle, 1, 0x0100) is None
    assert base.ping(threaded_handle, 1) is None


def test_threaded_handle_raises_no_receiver_when_open_returns_none(monkeypatch):
    threaded_handle = listener._ThreadedHandle(threading.Thread(), "path", 1000)
    monkeypatch.setattr(base, "hidapi", HidapiMock())
    monkeypatch.setattr(base, "open_path", lambda _path: None)
    raised_exceptions = []

    def convert_handle():
        try:
            int(threaded_handle)
        except Exception as e:
            raised_exceptions.append(e)

    other_thread = threading.Thread(target=convert_handle)
    other_thread.start()
    other_thread.join()
    threaded_handle.close()

    assert [type(e) for e in raised_exceptions] == [exceptions.NoReceiver]
