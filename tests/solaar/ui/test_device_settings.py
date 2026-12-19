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
    return [row.get_child() for row in panel.rows.get_children() if row.get_visible()]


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
    first.online = False
    window.update(first)
    assert panel.search.get_text() == "thumb"
    assert panel.search.is_sensitive()
    assert len(_visible(panel)) == 1
    assert not _visible(panel)[0].is_sensitive()

    window.update(second)
    window.select(second.path, second.number)
    assert panel.search.get_text() == ""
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
