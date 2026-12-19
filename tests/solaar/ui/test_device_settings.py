from types import SimpleNamespace

import pytest

from logitech_receiver import settings
from logitech_receiver.common import Battery
from logitech_receiver.common import BatteryLevelApproximation
from logitech_receiver.common import NamedInt
from solaar.i18n import _
from solaar.ui import config_panel
from solaar.ui import icons
from solaar.ui import window


def test_matches_translated_setting_and_config_name():
    option = SimpleNamespace(label="Défilement", name="hires-scroll-mode", description="Molette de la souris")
    assert config_panel._matches(option, ["souris", "défile"])
    assert config_panel._matches(option, ["hires-scroll-mode"])
    assert not config_panel._matches(option, ["molette", "dpi"])
    option.description = None
    assert config_panel._matches(option, [])
    assert not config_panel._matches(option, ["none"])


def test_battery_text_distinguishes_estimates_from_percentages():
    assert window._battery_text(BatteryLevelApproximation.GOOD) == _("good")
    assert window._battery_text(NamedInt(20, "low")) == _("low")
    assert window._battery_text(50) == "50%"
    assert window._battery_text(0) == "0%"


def test_receiver_icon_falls_back_to_peripherals(mocker):
    theme = mocker.patch.object(icons, "_default_theme")
    assert icons.device_icon_name("Bolt Receiver") == "solaar_receiver-symbolic"
    theme.lookup_icon.side_effect = lambda name, size, flags: name == "preferences-desktop-peripherals"
    assert icons.device_icon_name("Bolt Receiver") == "preferences-desktop-peripherals"


def _device(path):
    device = SimpleNamespace(
        path=path,
        number=0xFF,
        name="Mouse <A> & B",
        codename="Mouse",
        kind="mouse",
        receiver=None,
        isDevice=True,
        bluetooth=True,
        online=True,
        link_encrypted=None,
        battery_info=Battery(65, None, None, None),
        persister=None,
        settings=[],
    )
    for name, label in (("hires-scroll-mode", "Scroll Wheel Diversion"), ("thumb-scroll-invert", "Thumb Wheel Direction")):
        setting = settings.Setting(device, None, SimpleNamespace(kind=settings.Kind.TOGGLE))
        setting.name, setting.label = name, label
        device.settings.append(setting)
    return device


@pytest.fixture
def panel(mocker):
    if not window.Gtk.init_check()[0]:
        pytest.skip("requires Gtk")
    mocker.patch.object(config_panel, "_read_async")
    mocker.patch.object(config_panel, "_write_async")
    window.init(show_window=False, hide_on_close=False)
    yield window._info._device._config
    window.destroy()


def _visible(panel):
    return [row.sbox for row in panel.rows.get_children() if row.get_visible()]


def test_filter_only_changes_visibility(panel):
    device = _device("mouse")
    window.update(device)
    scroll, thumb = _visible(panel)
    assert window._info._title.get_text() == device.name
    panel.search.set_text(" WHEEL   THUMB ")
    assert _visible(panel) == [thumb]
    config_panel._update_setting_item(scroll, True, sensitive=False)
    assert _visible(panel) == [thumb]
    panel.search.set_text("nothing matches")
    assert not _visible(panel)
    assert panel._toolbar.get_visible()
    panel.search.emit("stop-search")
    assert _visible(panel) == [scroll, thumb]
    assert scroll._control.get_value()
    assert not scroll._control.get_sensitive()
    assert config_panel._read_async.call_count == 2
    config_panel._write_async.assert_not_called()


def test_refresh_switch_and_unpair(panel):
    first, second = _device("first"), _device("second")
    second.settings[1].display = False
    window.update(first)
    panel.search.set_text("thumb")
    panel._locks.set_active(1)
    first.online = False
    window.update(first)
    assert panel.search.get_text() == "thumb"
    assert panel._locks.get_active() == 1
    assert panel.search.is_sensitive()
    assert len(_visible(panel)) == 1
    assert not _visible(panel)[0].is_sensitive()

    window.update(second)
    window.select(second.path, second.number)
    assert panel.search.get_text() == ""
    assert panel._locks.get_active() == 0
    assert [box.setting for box in _visible(panel)] == second.settings[:1]
    config_panel.clean(first)
    assert len(panel.rows.get_children()) == 1
    config_panel.clean(second)
    assert not panel.rows.get_children()
    assert not panel._toolbar.get_visible()


def test_lock_button_tracks_the_setting_while_filtered(panel):
    device = _device("mouse")
    window.update(device)
    panel.search.set_text("thumb")
    (thumb,) = _visible(panel)
    config_panel._update_setting_item(thumb, False, sensitive=True)
    for state in (False, settings.SENSITIVITY_IGNORE, True):
        thumb._change.clicked()
        assert thumb._control.is_sensitive() == (state is True)
        assert thumb.setting.label in thumb._change.get_accessible().get_name()
        assert thumb._change.get_tooltip_text() == config_panel._allowables_tooltips[state]
    config_panel._write_async.assert_not_called()


def test_lock_filter_follows_user_changes_and_delayed_reads(panel, mocker):
    device = _device("mouse")
    device.persister = mocker.Mock()
    device.persister.get_sensitivity.side_effect = [True, settings.SENSITIVITY_IGNORE]
    window.update(device)
    scroll, thumb = _visible(panel)
    panel._locks.set_active(3)
    assert _visible(panel) == [thumb]
    panel._locks.set_active(1)
    assert _visible(panel) == [scroll]
    scroll._change.clicked()
    assert not _visible(panel)
    panel._locks.set_active(2)
    assert _visible(panel) == [scroll]
    config_panel._update_setting_item(thumb, True, sensitive=False)
    assert _visible(panel) == [scroll, thumb]
    panel.search.set_text("thumb")
    assert _visible(panel) == [thumb]
    device.persister.set_sensitivity.assert_called_once_with(scroll.setting.name, False)
    assert config_panel._read_async.call_count == 2
    config_panel._write_async.assert_not_called()


def test_inline_descriptions_explain_search_matches(panel):
    device = _device("mouse")
    device.settings[0].description = "Use <smooth> scrolling & gestures"
    window.update(device)
    scroll, thumb = panel.rows.get_children()
    panel.search.set_text("wheel")
    assert not scroll.description.get_visible()
    panel.search.set_text("wheel GESTURES")
    assert _visible(panel) == [scroll.sbox]
    assert scroll.description.get_visible()
    assert scroll.description.get_text() == device.settings[0].description
    panel.search.emit("stop-search")
    assert not scroll.description.get_visible()
    panel._descriptions.set_active(True)
    assert scroll.description.get_visible()
    assert not thumb.description.get_visible()
    config_panel._write_async.assert_not_called()


def test_clear_filters_works_offline_without_enabling_controls(panel):
    device = _device("mouse")
    device.online = False
    window.update(device)
    panel._locks.set_active(3)
    panel.search.set_text("thumb")
    assert not _visible(panel)
    assert panel._clear.is_sensitive()
    panel._clear.clicked()
    assert panel.search.get_text() == ""
    assert panel._locks.get_active() == 0
    assert len(_visible(panel)) == 2
    assert all(not box.is_sensitive() for box in _visible(panel))
    assert not window._info._unpair.get_visible()
    assert config_panel._read_async.call_count == 2
    config_panel._write_async.assert_not_called()


def test_receiver_slots_and_pairing_limits(panel, mocker):
    receiver = mocker.MagicMock(kind=None, path="receiver", isDevice=False, max_devices=6, re_pairs=False)
    receiver.name = "Bolt Receiver"
    receiver.__len__.return_value = 2
    receiver.pairing.lock_open = False
    receiver.remaining_pairings.return_value = 0
    window.update(receiver)
    window.select(receiver.path)
    view = window._info._receiver
    assert view._slots.get_value() == 2
    assert view._slots.get_max_value() == 6
    assert not view._pair.get_sensitive()
    receiver.remaining_pairings.assert_called_once_with()
    receiver.remaining_pairings.return_value = None
    window.update(receiver)
    assert view._pair.get_sensitive()
    pair = mocker.patch.object(window.action, "pair")
    view._pair.clicked()
    pair.assert_called_once_with(window._window, receiver)
    receiver.pairing.lock_open = True
    window.update(receiver)
    assert not view._pair.get_sensitive()
    assert view._scanning.get_visible()
    assert view._spinner.get_property("active")
    receiver.pairing.lock_open = False
    receiver.max_devices = 2
    window.update(receiver)
    assert not view._pair.get_sensitive()
    receiver.re_pairs = True
    receiver.max_devices = 0
    window.update(receiver)
    assert not view._slots.get_visible()
    assert view._pair.get_sensitive()


def test_sidebar_escapes_device_names_and_tracks_connection(panel):
    device = _device("mouse")
    device.codename = device.name
    window.update(device)
    model, item = window._tree.get_selection().get_selected()
    cell = window.Gtk.CellRendererText()
    window._device_name(None, cell, model, item)
    assert cell.get_property("text") == f"{device.name}\nBluetooth"
    device.online = False
    window.update(device)
    window._device_name(None, cell, model, item)
    assert cell.get_property("text") == f"{device.name}\n{_('Offline')}"


def test_battery_meter_tracks_available_data(panel):
    device = _device("mouse")
    window.update(device)
    meter = window._info._device._level
    assert meter.get_visible()
    assert meter.get_fraction() == pytest.approx(0.65)
    device.battery_info.level = BatteryLevelApproximation.GOOD
    window.update(device)
    assert not meter.get_visible()
    assert window._info._device._battery._text.get_text() == _("good")
    device.battery_info.level = 0
    window.update(device)
    assert meter.get_visible()
    assert meter.get_fraction() == 0
