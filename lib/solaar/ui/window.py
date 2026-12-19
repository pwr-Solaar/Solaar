## Copyright (C) 2012-2013  Daniel Pavel
## Copyright (C) 2014-2024  Solaar Contributors https://pwr-solaar.github.io/Solaar/
##
## This program is free software; you can redistribute it and/or modify
## it under the terms of the GNU General Public License as published by
## the Free Software Foundation; either version 2 of the License, or
## (at your option) any later version.
##
## This program is distributed in the hope that it will be useful,
## but WITHOUT ANY WARRANTY; without even the implied warranty of
## MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
## GNU General Public License for more details.
##
## You should have received a copy of the GNU General Public License along
## with this program; if not, write to the Free Software Foundation, Inc.,
## 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

import logging

from enum import Enum
from enum import IntEnum

import gi

from gi.repository.GObject import TYPE_PYOBJECT
from logitech_receiver import hidpp10_constants
from logitech_receiver.common import LOGITECH_VENDOR_ID
from logitech_receiver.common import BatteryLevelApproximation
from logitech_receiver.common import NamedInt

from solaar import NAME
from solaar.i18n import _
from solaar.i18n import ngettext

from . import action
from . import config_panel
from . import diversion_rules
from . import icons
from .about import about
from .common import ui_async

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk  # NOQA: E402
from gi.repository import GLib  # NOQA: E402
from gi.repository import Gtk  # NOQA: E402

logger = logging.getLogger(__name__)

_SMALL_BUTTON_ICON_SIZE = Gtk.IconSize.MENU
_NORMAL_BUTTON_ICON_SIZE = Gtk.IconSize.BUTTON
_TREE_ICON_SIZE = Gtk.IconSize.BUTTON
_INFO_ICON_SIZE = Gtk.IconSize.BUTTON
_DEVICE_ICON_SIZE = Gtk.IconSize.DIALOG
try:
    gi.check_version("3.7.4")
    _CAN_SET_ROW_NONE = None
except (ValueError, AttributeError):
    _CAN_SET_ROW_NONE = ""


class Column(IntEnum):
    """Columns of tree model."""

    PATH = 0
    NUMBER = 1
    ACTIVE = 2
    NAME = 3
    ICON = 4
    STATUS_TEXT = 5
    STATUS_ICON = 6
    DEVICE = 7


_COLUMN_TYPES = (str, int, bool, str, str, str, str, TYPE_PYOBJECT)
_TREE_SEPATATOR = (None, 0, False, None, None, None, None, None)
assert len(_TREE_SEPATATOR) == len(_COLUMN_TYPES)
assert len(_COLUMN_TYPES) == len(Column)


class GtkSignal(Enum):
    CHANGED = "changed"
    CLICKED = "clicked"
    DELETE_EVENT = "delete-event"


def _new_button(label, icon_name=None, icon_size=_NORMAL_BUTTON_ICON_SIZE, tooltip=None, toggle=False, clicked=None):
    b = Gtk.ToggleButton() if toggle else Gtk.Button()
    c = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 5)
    if icon_name:
        c.pack_start(Gtk.Image.new_from_icon_name(icon_name, icon_size), True, True, 0)
    if label:
        b.get_accessible().set_name(label)
        c.pack_start(Gtk.Label(label=label), True, True, 0)
    b.add(c)
    if clicked is not None:
        b.connect(GtkSignal.CLICKED.value, clicked)
    if tooltip:
        b.set_tooltip_text(tooltip)
    return b


def _create_receiver_panel():
    p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
    p._count = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
    p._slots = Gtk.LevelBar(mode=Gtk.LevelBarMode.DISCRETE)
    p._slots.get_accessible().set_name(_("Paired devices"))
    p._limit = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
    p._limit.get_style_context().add_class("status-caption")
    p.add(p._count)
    p.add(p._slots)
    p.add(p._limit)

    def _pair_new_device(trigger):
        receiver = _find_selected_device()
        assert receiver and receiver.kind is None
        action.pair(_window, receiver)

    p._pair = _new_button(_("Pair new device"), "list-add-symbolic", clicked=_pair_new_device)
    p._pair.set_halign(Gtk.Align.CENTER)
    p._pair.get_style_context().add_class(Gtk.STYLE_CLASS_SUGGESTED_ACTION)
    p.add(p._pair)

    p._scanning = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
    p._spinner = Gtk.Spinner()
    p._scanning.add(p._spinner)
    p._scanning.add(Gtk.Label(label=_("Scanning") + "..."))
    p.add(p._scanning)

    return p


def _create_device_panel():
    p = Gtk.Box.new(Gtk.Orientation.VERTICAL, 14)
    p._status = Gtk.Box(spacing=10)
    p.pack_start(p._status, False, False, 0)

    def _status_line(label_text):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
        b.get_style_context().add_class("device-status")
        heading = Gtk.Box(spacing=6)
        b._icon = Gtk.Image()
        b._label = Gtk.Label(label=label_text, xalign=0, wrap=True)
        heading.add(b._icon)
        heading.add(b._label)
        heading.get_style_context().add_class("status-caption")
        b.add(heading)
        b._value = Gtk.Box(spacing=10)
        b._text = Gtk.Label(xalign=0, wrap=True)
        b._text.get_style_context().add_class("status-value")
        b._value.add(b._text)
        b.add(b._value)
        p._status.add(b)
        return b

    p._battery = _status_line(_("Battery"))
    p._level = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
    p._level.get_accessible().set_name(_("Battery Level"))
    p._battery._value.pack_end(p._level, True, True, 0)
    p._secure = _status_line(_("Wireless Link"))
    p._lux = _status_line(_("Lighting"))

    p._config = config_panel.create()
    p.pack_end(p._config, True, True, 0)

    return p


def _create_details_panel():
    p = Gtk.Frame()
    p.set_shadow_type(Gtk.ShadowType.NONE)
    p.set_size_request(240, 0)
    p.set_state_flags(Gtk.StateFlags.ACTIVE, True)

    p._text = Gtk.Label()
    p._text.set_margin_start(12)
    p._text.set_margin_end(12)
    p._text.set_margin_top(8)
    p._text.set_margin_bottom(8)
    p._text.set_selectable(True)
    p.add(p._text)

    return p


def _create_unpair_button():
    def _unpair_current_device(trigger):
        assert _find_selected_device_id() is not None
        device = _find_selected_device()
        assert device is not None
        assert device.kind is not None
        action.unpair(_window, device)

    return _new_button(_("Unpair"), "edit-delete-symbolic", clicked=_unpair_current_device)


def _create_empty_panel():
    p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
    p.get_style_context().add_class(Gtk.STYLE_CLASS_DIM_LABEL)
    p.add(Gtk.Image.new_from_icon_name("preferences-system-devices-symbolic", Gtk.IconSize.DIALOG))
    p._label = Gtk.Label(label=_("No devices detected"))
    p.add(p._label)
    return p


def _create_info_panel():
    p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    p.set_border_width(20)
    p._title = Gtk.Label(xalign=0, wrap=True)
    p._subtitle = Gtk.Label(xalign=0, wrap=True)
    p._subtitle.get_style_context().add_class("status-caption")
    p._icon = Gtk.Image()
    p._icon.set_valign(Gtk.Align.CENTER)
    p._icon.get_style_context().add_class("device-icon")
    p._details = _new_button(
        _("Details"),
        "dialog-information-symbolic",
        _SMALL_BUTTON_ICON_SIZE,
        tooltip=_("Show Technical Details"),
        toggle=True,
        clicked=_update_details,
    )
    p._details.set_valign(Gtk.Align.CENTER)
    heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
    heading.add(p._title)
    heading.add(p._subtitle)
    header = Gtk.Box(spacing=12)
    header.pack_start(p._icon, False, False, 0)
    header.pack_start(heading, True, True, 0)
    header.pack_end(p._details, False, False, 0)
    p.pack_start(header, False, False, 0)

    p._receiver = _create_receiver_panel()
    p.pack_start(p._receiver, True, True, 0)

    p._device = _create_device_panel()
    p.pack_start(p._device, True, True, 0)

    p._unpair = _create_unpair_button()

    return p


def _device_name(_column, cell, model, item, _data=None):
    # Use the cached tree state. Rendering a row must never query the device.
    device = model.get_value(item, Column.DEVICE)
    if device is None:
        return
    name = GLib.markup_escape_text(model.get_value(item, Column.NAME))
    if not device.isDevice:
        count = model.iter_n_children(item)
        subtitle = ngettext("%d paired device", "%d paired devices", count) % count
    elif not model.get_value(item, Column.ACTIVE):
        subtitle = _("Offline")
    elif model.iter_parent(item):
        subtitle = _("Connected")
    else:
        subtitle = "Bluetooth" if device.bluetooth else "USB"
    subtitle = GLib.markup_escape_text(subtitle)
    cell.set_property("markup", f'<b>{name}</b>\n<span size="small" alpha="75%">{subtitle}</span>')


def _create_tree(model):
    tree = Gtk.TreeView()
    tree.set_size_request(264, 0)
    tree.set_headers_visible(False)
    tree.set_show_expanders(False)
    tree.set_level_indentation(20)
    tree.set_reorderable(False)
    tree.set_enable_search(False)
    tree.set_model(model)

    def _is_separator(model, item, _ignore=None):
        return model.get_value(item, Column.PATH) is None

    tree.set_row_separator_func(_is_separator, None)

    # Indent the icon and name together and keep battery levels aligned.
    column = Gtk.TreeViewColumn()
    column.set_expand(True)
    icon = Gtk.CellRendererPixbuf(stock_size=_TREE_ICON_SIZE, xpad=10)
    column.pack_start(icon, False)
    column.set_attributes(icon, sensitive=Column.ACTIVE, icon_name=Column.ICON)
    name = Gtk.CellRendererText(ypad=11, wrap_width=160)
    column.pack_start(name, True)
    column.set_cell_data_func(name, _device_name)
    tree.append_column(column)

    column = Gtk.TreeViewColumn()
    status = Gtk.CellRendererText(scale=0.9, xalign=1)
    column.pack_start(status, True)
    column.set_attributes(status, sensitive=Column.ACTIVE, text=Column.STATUS_TEXT)
    battery = Gtk.CellRendererPixbuf(stock_size=_TREE_ICON_SIZE, xpad=8)
    column.pack_start(battery, False)
    column.set_attributes(battery, sensitive=Column.ACTIVE, icon_name=Column.STATUS_ICON)
    tree.append_column(column)

    return tree


def _create_window_layout():
    assert _tree is not None
    assert _details is not None
    assert _info is not None
    assert _empty is not None

    assert _tree.get_selection().get_mode() == Gtk.SelectionMode.SINGLE
    _tree.get_selection().connect(GtkSignal.CHANGED.value, _device_selected)

    tree_scroll = Gtk.ScrolledWindow()
    tree_scroll.add(_tree)
    tree_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

    tree_panel = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
    heading = Gtk.Box(spacing=10, margin=16)
    if Gtk.IconTheme.get_default().lookup_icon(NAME.lower(), 32, 0):
        heading.add(Gtk.Image.new_from_icon_name(NAME.lower(), Gtk.IconSize.DND))
    devices = Gtk.Label(xalign=0)
    devices.set_markup("<big><b>" + GLib.markup_escape_text(_("Devices")) + "</b></big>")
    heading.add(devices)
    tree_panel.pack_start(heading, False, False, 0)
    tree_panel.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)
    tree_panel.pack_start(tree_scroll, True, True, 0)
    tree_panel.pack_start(_details, False, False, 0)

    panel = Gtk.Box()
    panel.pack_start(tree_panel, False, False, 0)
    panel.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
    panel.pack_start(_info, True, True, 0)
    panel.pack_start(_empty, True, True, 0)

    bottom_buttons_box = Gtk.ActionBar()
    quit_button = _new_button(_("Quit %s") % NAME, "application-exit-symbolic", _SMALL_BUTTON_ICON_SIZE, clicked=destroy)
    quit_button.set_relief(Gtk.ReliefStyle.NONE)
    bottom_buttons_box.pack_start(quit_button)
    about_button = _new_button(_("About %s") % NAME, "help-about-symbolic", _SMALL_BUTTON_ICON_SIZE, clicked=about.show)
    about_button.set_relief(Gtk.ReliefStyle.NONE)
    bottom_buttons_box.pack_start(about_button)
    diversion_button = _new_button(
        _("Rule Editor"),
        "preferences-system-symbolic",
        _SMALL_BUTTON_ICON_SIZE,
        clicked=lambda *_trigger: diversion_rules.show_window(_model),
    )
    bottom_buttons_box.set_center_widget(diversion_button)
    bottom_buttons_box.pack_end(_info._unpair)

    vbox = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
    vbox.pack_start(panel, True, True, 0)
    vbox.pack_end(bottom_buttons_box, False, False, 0)
    vbox.show_all()

    _details.set_visible(False)
    _info.set_visible(False)
    _info._unpair.set_visible(False)
    return vbox


def _create(delete_action):
    window = Gtk.Window()
    window.set_title(NAME)
    window.set_role("status-window")
    window.set_default_size(920, 680)
    window.connect(GtkSignal.DELETE_EVENT.value, delete_action)

    vbox = _create_window_layout()
    window.add(vbox)
    shortcuts = Gtk.AccelGroup()
    window.add_accel_group(shortcuts)
    _info._device._config.search.add_accelerator(
        "grab-focus", shortcuts, Gdk.KEY_f, Gdk.ModifierType.CONTROL_MASK, Gtk.AccelFlags.VISIBLE
    )

    geometry = Gdk.Geometry()
    geometry.min_width = 600
    geometry.min_height = 320
    window.set_geometry_hints(vbox, geometry, Gdk.WindowHints.MIN_SIZE)
    window.set_position(Gtk.WindowPosition.CENTER)

    style = window.get_style_context()
    style.add_class("solaar")
    css = Gtk.CssProvider()
    css.load_from_data(
        b"""
        .solaar .device-icon {
            background-color: alpha(@theme_selected_bg_color, 0.12);
            border-radius: 14px;
            padding: 7px;
        }
        .solaar .device-status {
            background-color: alpha(currentColor, 0.045);
            border: 1px solid alpha(currentColor, 0.12);
            border-radius: 9px;
            padding: 10px 14px;
        }
        .solaar .status-caption { opacity: 0.8; }
        .solaar .device-status .status-value { font-weight: bold; }
        .solaar .device-status progressbar trough { min-width: 64px; }
        .solaar levelbar block { min-height: 8px; border-radius: 4px; }
        .solaar .settings-scroll {
            background-color: @theme_base_color;
            border: 1px solid alpha(currentColor, 0.16);
            border-radius: 9px;
        }
        .solaar .settings-scroll > viewport,
        .solaar .settings-scroll > viewport > list { background-color: transparent; }
        .solaar .setting-description { opacity: 0.8; font-size: 0.9em; }
    """
    )
    screen = window.get_screen()
    Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window.connect("destroy", lambda *_: Gtk.StyleContext.remove_provider_for_screen(screen, css))

    return window


def _find_selected_device():
    selection = _tree.get_selection()
    model, item = selection.get_selected()
    return model.get_value(item, Column.DEVICE) if item else None


def _find_selected_device_id():
    selection = _tree.get_selection()
    model, item = selection.get_selected()
    if item:
        return _model.get_value(item, Column.PATH), _model.get_value(item, Column.NUMBER)


# triggered by changing selection in the tree
def _device_selected(selection):
    model, item = selection.get_selected()
    device = model.get_value(item, Column.DEVICE) if item else None
    if device:
        _update_info_panel(device, full=True)
    else:
        # When removing a receiver, one of its children may get automatically selected
        # before the tree had time to remove them as well.
        # Rather than chase around for another device to select, just clear the selection.
        _tree.get_selection().unselect_all()
        _update_info_panel(None, full=True)


def _receiver_row(receiver_path, receiver=None):
    assert receiver_path
    r = _model.get_iter_first()
    while r:
        r = _model.iter_next(r)

    item = _model.get_iter_first()
    while item:
        # first row matching the path must be the receiver one
        if _model.get_value(item, Column.PATH) == receiver_path:
            return item
        item = _model.iter_next(item)

    if not item and receiver:
        icon_name = icons.device_icon_name(receiver.name)
        status_text = None
        status_icon = None
        row_data = (receiver_path, 0, True, receiver.name, icon_name, status_text, status_icon, receiver)
        assert len(row_data) == len(_TREE_SEPATATOR)
        logger.debug("new receiver row %s", row_data)
        item = _model.append(None, row_data)
        if _TREE_SEPATATOR:
            _model.append(None, _TREE_SEPATATOR)

    return item or None


def _device_row(receiver_path, device_number, device=None):
    assert device_number is not None
    if receiver_path is None:
        return None

    receiver_row = _receiver_row(receiver_path, None if device is None else device.receiver)
    if device_number == 0xFF or device_number == 0x0:  # direct-connected device, receiver row is device row
        if receiver_row:
            return receiver_row
        item = None
        new_child_index = 0
    else:
        item = _model.iter_children(receiver_row)
        new_child_index = 0
        while item:
            if _model.get_value(item, Column.PATH) != receiver_path:
                logger.warning(
                    "path for device row %s different from path for receiver %s",
                    _model.get_value(item, Column.PATH),
                    receiver_path,
                )
            item_number = _model.get_value(item, Column.NUMBER)
            if item_number == device_number:
                return item
            if item_number > device_number:
                item = None
                break
            new_child_index += 1
            item = _model.iter_next(item)

    if not item and device:
        icon_name = icons.device_icon_name(device.name, device.kind)
        status_text = None
        status_icon = None
        row_data = (
            receiver_path,
            device_number,
            bool(device.online),
            device.codename,
            icon_name,
            status_text,
            status_icon,
            device,
        )
        assert len(row_data) == len(_TREE_SEPATATOR)
        logger.debug("new device row %s at index %d", row_data, new_child_index)
        item = _model.insert(receiver_row, new_child_index, row_data)

    return item or None


def select(receiver_path, device_number=None):
    assert _window
    assert receiver_path is not None
    if device_number is None:
        item = _receiver_row(receiver_path)
    else:
        item = _device_row(receiver_path, device_number)
    if item:
        selection = _tree.get_selection()
        selection.select_iter(item)
    else:
        logger.warning("select(%s, %s) failed to find an item", receiver_path, device_number)


def _hide(w, _ignore=None):
    assert w == _window
    # some window managers move the window to 0,0 after hide()
    # so try to remember the last position
    position = _window.get_position()
    _window.hide()
    _window.move(*position)
    return True


def popup(trigger=None, receiver_path=None, device_id=None):
    if receiver_path:
        select(receiver_path, device_id)
    _window.present()
    return True


def toggle(trigger=None):
    if _window.get_visible():
        _hide(_window)
    else:
        _window.present()


def _update_details(button):
    assert button
    visible = button.get_active()

    if visible:
        # _details._text.set_markup('<small>reading...</small>')

        def _details_items(device, read_all=False):
            # If read_all is False, only return stuff that is ~100% already
            # cached, and involves no HID++ calls.

            yield _("Path"), device.path
            if device.kind is None:
                yield _("USB ID"), f"{LOGITECH_VENDOR_ID:04x}:" + device.product_id

                if read_all:
                    yield _("Serial"), device.serial
                else:
                    yield _("Serial"), "..."

            else:
                # yield ('Codename', device.codename)
                yield _("Index"), device.number
                if device.wpid:
                    yield _("Wireless PID"), device.wpid
                if device.product_id:
                    yield _("Product ID"), f"{LOGITECH_VENDOR_ID:04x}:" + device.product_id
                hid_version = device.protocol
                cent_proto = getattr(device, "_centurion_protocol", None)
                if cent_proto:
                    yield _("Protocol"), f"Centurion {cent_proto[0]}.{cent_proto[1]}"
                elif hid_version:
                    yield _("Protocol"), f"HID++ {hid_version:1.1f}"
                else:
                    yield _("Protocol"), _("Unknown")
                if read_all and device.polling_rate:
                    yield _("Polling rate"), device.polling_rate

                if read_all or not device.online:
                    yield _("Serial"), device.serial
                else:
                    yield _("Serial"), "..."
                if read_all and device.unitId and device.unitId != device.serial:
                    yield _("Unit ID"), device.unitId

            if read_all:
                if device.firmware:
                    for fw in list(device.firmware):
                        yield "  " + _(str(fw.kind)), (fw.name + " " + fw.version).strip()
            elif device.kind is None or device.online:
                yield f"  {_('Firmware')}", "..."

            flag_bits = device.notification_flags
            if flag_bits is not None:
                flag_names = hidpp10_constants.flags_to_str(flag_bits, fallback=f"({_('none')})")
                yield _("Notifications"), flag_names

        def _set_details(text):
            _details._text.set_markup(text)

        def _make_text(items):
            text = "\n".join("%-13s: %s" % (name, value) for name, value in items)
            return f"<small><tt>{text}</tt></small>"

        def _displayable_items(items):
            for name, value in items:
                value = GLib.markup_escape_text(str(value).replace("\x00", "")).strip()
                if value:
                    yield name, value

        def _read_slow(device):
            items = _details_items(selected_device, True)
            items = _displayable_items(items)
            text = _make_text(items)
            if device == _details._current_device:
                GLib.idle_add(_set_details, text)

        selected_device = _find_selected_device()
        assert selected_device
        _details._current_device = selected_device

        read_all = not (selected_device.kind is None or selected_device.online)
        items = _details_items(selected_device, read_all)
        _set_details(_make_text(items))

        if read_all:
            _details._current_device = None
        else:
            ui_async(_read_slow, selected_device)

    _details.set_visible(visible)


def _update_receiver_panel(receiver, panel):
    assert receiver

    devices_count = len(receiver)

    paired_text = (
        _("No device paired.")
        if devices_count == 0
        else ngettext("%(count)s paired device.", "%(count)s paired devices.", devices_count) % {"count": devices_count}
    )

    panel._count.set_markup(f"<big><b>{GLib.markup_escape_text(paired_text)}</b></big>")
    limit = ""
    panel._slots.set_visible(receiver.max_devices > 0)
    if receiver.max_devices > 0:
        panel._slots.set_max_value(receiver.max_devices)
        panel._slots.set_value(devices_count)
        limit = ngettext(
            "Up to %(max_count)s device can be paired to this receiver.",
            "Up to %(max_count)s devices can be paired to this receiver.",
            receiver.max_devices,
        ) % {"max_count": receiver.max_devices}
    elif devices_count > 0:
        limit = _("Only one device can be paired to this receiver.")
    pairings = receiver.remaining_pairings()
    if pairings is not None and pairings >= 0:
        limit += (
            "\n"
            + ngettext("This receiver has %d pairing remaining.", "This receiver has %d pairings remaining.", pairings)
            % pairings
        )
    panel._limit.set_text(limit.strip())
    panel._limit.set_visible(bool(limit))

    is_pairing = receiver.pairing.lock_open
    panel._scanning.set_visible(is_pairing)
    panel._spinner.set_property("active", is_pairing)
    panel.set_visible(True)

    can_pair = not is_pairing and pairings != 0 and (receiver.re_pairs or devices_count < receiver.max_devices)
    panel._pair.set_sensitive(can_pair)


def _battery_text(level):
    if isinstance(level, BatteryLevelApproximation):
        return _(level.name.lower())
    if isinstance(level, NamedInt):
        return _(str(level))
    return f"{int(level)}%"


def _update_device_panel(device, panel, full=False):
    assert device
    is_online = bool(device.online)

    if device.battery_info is None or device.battery_info.level is None:
        device.read_battery()

    battery_level = device.battery_info.level if device.battery_info is not None else None
    battery_voltage = device.battery_info.voltage if device.battery_info is not None else None
    if battery_level is None and battery_voltage is None:
        panel._battery.set_visible(False)
    else:
        panel._battery.set_visible(True)
        battery_next_level = device.battery_info.next_level
        charging = device.battery_info.charging() if device.battery_info is not None else None
        icon_name = icons.battery(battery_level, charging)
        panel._battery._icon.set_from_icon_name(icon_name, _INFO_ICON_SIZE)
        show_level = (
            is_online and battery_level is not None and not isinstance(battery_level, (BatteryLevelApproximation, NamedInt))
        )
        panel._level.set_visible(show_level)
        if show_level:
            panel._level.set_fraction(battery_level / 100)

        if battery_voltage is not None:
            panel._battery._label.set_text(_("Battery Voltage"))
            text = f"{int(battery_voltage)}mV"
            tooltip_text = _("Voltage reported by battery")
        else:
            panel._battery._label.set_text(_("Battery Level"))
            text = ""
            tooltip_text = _("Approximate level reported by battery")
        if battery_voltage is not None and battery_level is not None:
            text += ", "
        if battery_level is not None:
            text += _battery_text(battery_level)
        if battery_next_level is not None and not charging:
            text += "<small> (" + _("next reported ") + _battery_text(battery_next_level) + ")</small>"
            tooltip_text = tooltip_text + _(" and next level to be reported.")
        if is_online:
            if charging:
                text += f" <small>({_('charging')})</small>"
        else:
            text += f" <small>({_('last known')})</small>"

        panel._battery._text.set_markup(text)
        panel._battery.set_tooltip_text(tooltip_text)

    if device.link_encrypted is None or not is_online:
        panel._secure.set_visible(False)
    else:
        panel._secure.set_visible(True)
        if device.link_encrypted is True:
            panel._secure._text.set_text(_("encrypted"))
            panel._secure._icon.set_from_icon_name("security-high-symbolic", _INFO_ICON_SIZE)
            panel._secure.set_tooltip_text(_("The wireless link between this device and its receiver is encrypted."))
        else:
            panel._secure._text.set_text(_("not encrypted"))
            panel._secure._icon.set_from_icon_name("security-low-symbolic", _INFO_ICON_SIZE)
            panel._secure.set_tooltip_text(
                _(
                    "The wireless link between this device and its receiver is not encrypted.\n"
                    "This is a security issue for pointing devices, and a major security issue for text-input devices."
                )
            )

    if is_online:
        light_level = device.battery_info.light_level if device.battery_info is not None else None
        if light_level is None:
            panel._lux.set_visible(False)
        else:
            panel._lux._icon.set_from_icon_name(icons.lux(light_level), _INFO_ICON_SIZE)
            panel._lux._text.set_text(_("%(light_level)d lux") % {"light_level": light_level})
            panel._lux.set_visible(True)
    else:
        panel._lux.set_visible(False)

    panel._status.set_visible(any(row.get_visible() for row in panel._status.get_children()))
    panel.set_visible(True)

    if full:
        config_panel.update(device, is_online)


def _update_info_panel(device, full=False):
    if device is None:
        # no selected device, show the 'empty' panel
        _details.set_visible(False)
        _info.set_visible(False)
        _info._unpair.set_visible(False)
        _empty.set_visible(True)
        return

    # a receiver must be valid
    # a device must be paired
    assert device

    _info._title.set_markup(f'<span size="x-large" weight="bold">{GLib.markup_escape_text(device.name)}</span>')
    icon_name = icons.device_icon_name(device.name, device.kind)
    _info._icon.set_from_icon_name(icon_name, _DEVICE_ICON_SIZE)
    _info._subtitle.set_visible(device.kind is not None)

    if device.kind is None:
        _info._device.set_visible(False)
        _info._icon.set_sensitive(True)
        _info._unpair.set_visible(False)
        _update_receiver_panel(device, _info._receiver)
    else:
        _info._receiver.set_visible(False)
        is_online = bool(device.online)
        _info._icon.set_sensitive(is_online)
        status = _("Connected") if is_online else _("Offline")
        if device.receiver:
            connection = device.receiver.name
        else:
            connection = "Bluetooth" if device.bluetooth else "USB"
        _info._subtitle.set_text(f"{status} · {connection}")
        _info._unpair.set_visible(device.receiver is not None and device.receiver.may_unpair)
        _update_device_panel(device, _info._device, full)

    _empty.set_visible(False)
    _info.set_visible(True)

    if full:
        _update_details(_info._details)


# window layout:
#  +--------------------------------+
#  |  tree      | receiver  | empty |
#  |            | or device |       |
#  |------------| status    |       |
#  | details    |           |       |
#  |--------------------------------|
#  | quit  about  rules    unpair   |
#  +--------------------------------|
# either the status or empty panel is visible at any point
# the details panel can be toggle on/off

_model = None
_tree = None
_details = None
_info = None
_empty = None
_window = None


def init(show_window, hide_on_close):
    icons._init_icon_paths()
    Gtk.Window.set_default_icon_name(NAME.lower())

    global _model, _tree, _details, _info, _empty, _window
    _model = Gtk.TreeStore(*_COLUMN_TYPES)
    _tree = _create_tree(_model)
    _details = _create_details_panel()
    _info = _create_info_panel()
    _empty = _create_empty_panel()
    _window = _create(_hide if hide_on_close else destroy)
    if show_window:
        _window.present()


def destroy(_ignore1=None, _ignore2=None):
    global _model, _tree, _details, _info, _empty, _window
    w, _window = _window, None
    w.destroy()
    w = None
    config_panel.destroy()

    _empty = None
    _info = None
    _details = None
    _tree = None
    _model = None


def update(device, need_popup=False, refresh=False):
    if _window is None:
        return

    assert device is not None

    if need_popup:
        popup()

    selected_device_id = _find_selected_device_id()

    if device.kind is None:  # receiver
        # receiver
        is_alive = bool(device)
        item = _receiver_row(device.path, device if is_alive else None)

        if is_alive and item:
            was_pairing = bool(_model.get_value(item, Column.STATUS_ICON))
            is_pairing = (not device.isDevice) and bool(device.pairing.lock_open)
            _model.set_value(item, Column.STATUS_ICON, "network-wireless" if is_pairing else _CAN_SET_ROW_NONE)

            if selected_device_id == (device.path, 0):
                full_update = need_popup or was_pairing != is_pairing
                _update_info_panel(device, full=full_update)

        elif item:
            if _TREE_SEPATATOR:
                separator = _model.iter_next(item)
                if separator:
                    _model.remove(separator)
            _model.remove(item)

    else:
        path = device.receiver.path if device.receiver is not None else device.path
        assert device.number is not None and device.number >= 0, f"invalid device number{str(device.number)}"
        item = _device_row(path, device.number, device if bool(device) else None)

        if bool(device) and item:
            update_device(device, item, selected_device_id, need_popup, full=refresh)
        elif item:
            _model.remove(item)
            config_panel.clean(device)

    # make sure all rows are visible
    _tree.expand_all()
    _empty._label.set_text(_("Select a device") if len(_model) else _("No devices detected"))


def update_device(device, item, selected_device_id, need_popup, full=False):
    was_online = _model.get_value(item, Column.ACTIVE)
    is_online = bool(device.online)
    _model.set_value(item, Column.ACTIVE, is_online)

    battery_level = device.battery_info.level if device.battery_info is not None else None
    if battery_level is None:
        _model.set_value(item, Column.STATUS_TEXT, _CAN_SET_ROW_NONE)
        _model.set_value(item, Column.STATUS_ICON, _CAN_SET_ROW_NONE)
    else:
        _model.set_value(item, Column.STATUS_TEXT, _battery_text(battery_level))

        charging = device.battery_info.charging() if device.battery_info is not None else None
        icon_name = icons.battery(battery_level, charging)
        _model.set_value(item, Column.STATUS_ICON, icon_name)

    _model.set_value(item, Column.NAME, device.codename)

    if selected_device_id is None or need_popup:
        select(device.receiver.path if device.receiver else device.path, device.number)
    elif selected_device_id == (device.receiver.path if device.receiver else device.path, device.number):
        full_update = full or was_online != is_online
        _update_info_panel(device, full=full_update)


def find_device(serial):
    assert serial, "need serial number or unit ID to find a device"
    result = None

    def check(_store, _treepath, row):
        nonlocal result
        device = _model.get_value(row, Column.DEVICE)
        if device and device.kind and (device.unitId == serial or device.serial == serial):
            result = device
            return True

    _model.foreach(check)
    return result
