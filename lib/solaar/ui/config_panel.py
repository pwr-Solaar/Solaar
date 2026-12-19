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
from threading import Timer

import gi

from logitech_receiver import hidpp20
from logitech_receiver import settings
from logitech_receiver import settings_templates

from solaar.i18n import _
from solaar.i18n import ngettext

from .common import ui_async

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk  # NOQA: E402
from gi.repository import GLib  # NOQA: E402
from gi.repository import Gtk  # NOQA: E402

logger = logging.getLogger(__name__)


class GtkSignal(Enum):
    ACTIVATE = "activate"
    CHANGED = "changed"
    CLICKED = "clicked"
    MATCH_SELECTED = "match_selected"
    NOTIFY_ACTIVE = "notify::active"
    TOGGLED = "toggled"
    VALUE_CHANGED = "value-changed"
    COLOR_SET = "color-set"


def _read_async(setting, force_read, sbox, device_is_online, sensitive):
    def _do_read(s, force, sb, online, sensitive):
        try:
            v = s.read(not force)
        except Exception as e:
            v = None
            logger.warning("%s: error reading so use None (%s): %s", s.name, s._device, repr(e))
        null_okay = not getattr(getattr(s, "_validator", None), "readable", True)
        GLib.idle_add(_update_setting_item, sb, v, online, sensitive, null_okay, priority=99)

    ui_async(_do_read, setting, force_read, sbox, device_is_online, sensitive)


def _write_async(setting, value, sbox, sensitive=True, key=None):
    def _do_write(_s, v, sb, key):
        try:
            if key is None:
                v = setting.write(v)
            else:
                v = setting.write_key_value(key, v)
                v = {key: v}
        except Exception:
            v = None
        if sb:
            GLib.idle_add(_update_setting_item, sb, v, True, sensitive, priority=99)

    if sbox:
        sbox._control.set_sensitive(False)
        sbox._failed.set_visible(False)
        sbox._spinner.set_visible(True)
        sbox._spinner.start()
    ui_async(_do_write, setting, value, sbox, key)


class ComboBoxText(Gtk.ComboBoxText):
    def get_value(self):
        return int(self.get_active_id())

    def set_value(self, value):
        return self.set_active_id(str(int(value)))


class Scale(Gtk.Scale):
    def get_value(self):
        return int(super().get_value())


class Control:
    def __init__(self, **kwargs):
        self.sbox = None
        self.delegate = None

    def init(self, sbox, delegate):
        self.sbox = sbox
        self.delegate = delegate if delegate else self

    def changed(self, *args):
        if self.get_sensitive():
            self.delegate.update()

    def update(self):
        _write_async(self.sbox.setting, self.get_value(), self.sbox)

    def layout(self, sbox, label, change, spinner, failed):
        sbox.pack_start(label, False, False, 0)
        sbox.pack_end(change, False, False, 0)
        fill = sbox.setting.kind == settings.Kind.RANGE or sbox.setting.kind == settings.Kind.HETERO
        sbox.pack_end(self, fill, fill, 0)
        sbox.pack_end(spinner, False, False, 0)
        sbox.pack_end(failed, False, False, 0)
        return self


class ToggleControl(Gtk.Switch, Control):
    def __init__(self, sbox, delegate=None):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.init(sbox, delegate)
        self.connect(GtkSignal.NOTIFY_ACTIVE.value, self.changed)

    def set_value(self, value):
        if value is not None:
            self.set_state(value)

    def get_value(self):
        return self.get_state()


class SliderControl(Gtk.Scale, Control):
    def __init__(self, sbox, delegate=None):
        super().__init__(halign=Gtk.Align.FILL)
        self.init(sbox, delegate)
        self.timer = None
        self.set_range(*self.sbox.setting.range)
        self.set_size_request(120, -1)
        self.set_round_digits(0)
        self.set_digits(0)
        self.set_increments(1, 5)
        # Halving tick marks are an intensity-slider feature only.
        if self.sbox.setting.name == "brightness_control":
            validator = getattr(self.sbox.setting, "_validator", None)
            steps = getattr(validator, "steps", 0) if validator is not None else 0
            if steps:
                for mark in settings_templates.halving_marks(validator.max_value, steps):
                    self.add_mark(mark, Gtk.PositionType.BOTTOM, None)
        self.connect(GtkSignal.VALUE_CHANGED.value, self.changed)

    def set_value(self, value):
        if isinstance(value, dict):
            value = next(iter(value.values()))
        return super().set_value(value)

    def get_value(self):
        return int(super().get_value())

    def changed(self, *args):
        if self.get_sensitive():
            if self.timer:
                self.timer.cancel()
            self.timer = Timer(0.5, lambda: GLib.idle_add(self.do_change))
            self.timer.start()

    def do_change(self):
        self.timer.cancel()
        self.update()


def _create_choice_control(sbox, delegate=None, choices=None):
    if 50 > len(choices if choices else sbox.setting.choices):
        return ChoiceControlLittle(sbox, choices=choices, delegate=delegate)
    else:
        return ChoiceControlBig(sbox, choices=choices, delegate=delegate)


# GTK boxes have property lists, but the keys must be strings
class ChoiceControlLittle(Gtk.ComboBoxText, Control):
    def __init__(self, sbox, delegate=None, choices=None):
        super().__init__(halign=Gtk.Align.FILL)
        self.init(sbox, delegate)
        self.choices = choices if choices is not None else sbox.setting.choices
        for entry in self.choices:
            self.append(str(int(entry)), str(entry))
        self.connect(GtkSignal.CHANGED.value, self.changed)

    def get_value(self):
        return int(self.get_active_id()) if self.get_active_id() is not None else None

    def set_value(self, value):
        if value is not None:
            self.set_active_id(str(int(value)))

    def get_choice(self):
        id = self.get_value()
        return next((x for x in self.choices if x == id), None)

    def set_choices(self, choices):
        self.remove_all()
        for choice in choices:
            self.append(str(int(choice)), _(str(choice)))


class ChoiceControlBig(Gtk.Entry, Control):
    def __init__(self, sbox, delegate=None, choices=None):
        super().__init__(halign=Gtk.Align.FILL)
        self.init(sbox, delegate)
        self.choices = choices if choices is not None else sbox.setting.choices
        self.value = None
        self.set_width_chars(max([len(str(x)) for x in self.choices]) + 5)
        liststore = Gtk.ListStore(int, str)
        for v in self.choices:
            liststore.append((int(v), str(v)))
        completion = Gtk.EntryCompletion()
        completion.set_model(liststore)

        def norm(s):
            return s.replace("_", "").replace(" ", "").lower()

        completion.set_match_func(lambda completion, key, it: norm(key) in norm(completion.get_model()[it][1]))
        completion.set_text_column(1)
        self.set_completion(completion)
        self.connect(GtkSignal.CHANGED.value, self.changed)
        self.connect(GtkSignal.ACTIVATE.value, self.activate)
        completion.connect(GtkSignal.MATCH_SELECTED.value, self.select)

    def get_value(self):
        choice = self.get_choice()
        return int(choice) if choice is not None else None

    def set_value(self, value):
        if value is not None:
            self.set_text(str(next((x for x in self.choices if x == value), None)))

    def get_choice(self):
        key = self.get_text()
        return next((x for x in self.choices if x == key), None)

    def set_choices(self, choices):
        self.choices = choices

    def changed(self, *args):
        self.value = self.get_choice()
        icon = "dialog-warning" if self.value is None else "dialog-question" if self.get_sensitive() else ""
        self.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, icon)
        tooltip = _("Incomplete") if self.value is None else _("Complete - ENTER to change")
        self.set_icon_tooltip_text(Gtk.EntryIconPosition.SECONDARY, tooltip)

    def activate(self, *_args):
        if self.value is not None and self.get_sensitive():
            self.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "")
            self.delegate.update()

    def select(self, _completion, model, iter):
        self.set_value(model.get(iter, 0)[0])
        if self.value and self.get_sensitive():
            self.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "")
            self.delegate.update()


class MapChoiceControl(Gtk.HBox, Control):
    def __init__(self, sbox, delegate=None):
        super().__init__(homogeneous=False, spacing=6)
        self.init(sbox, delegate)
        self.keyBox = Gtk.ComboBoxText()
        for entry in sbox.setting.choices:
            self.keyBox.append(str(int(entry)), _(str(entry)))
        self.keyBox.set_active(0)
        key_choice = int(self.keyBox.get_active_id())
        self.value_choices = self.sbox.setting.choices[key_choice]
        self.valueBox = _create_choice_control(sbox.setting, choices=self.value_choices, delegate=self)
        self.pack_start(self.keyBox, False, False, 0)
        self.pack_end(self.valueBox, False, False, 0)
        self.keyBox.connect(GtkSignal.CHANGED.value, self.map_value_notify_key)

    def get_value(self):
        key_choice = int(self.keyBox.get_active_id())
        if key_choice is not None and self.valueBox.get_value() is not None:
            return self.valueBox.get_value()

    def set_value(self, value):
        if value is None:
            return
        self.valueBox.set_sensitive(self.get_sensitive())
        key = int(self.keyBox.get_active_id())
        if value.get(key) is not None:
            self.valueBox.set_value(value.get(key))
        self.valueBox.set_sensitive(True)

    def map_populate_value_box(self, key_choice):
        choices = self.sbox.setting.choices[key_choice]
        if choices != self.value_choices:
            self.value_choices = choices
            self.valueBox.set_choices(choices)
        current = self.sbox.setting._value.get(key_choice) if self.sbox.setting._value else None
        if current is not None:
            self.valueBox.set_value(current)

    def map_value_notify_key(self, *_args):
        key_choice = int(self.keyBox.get_active_id())
        if self.keyBox.get_sensitive():
            self.map_populate_value_box(key_choice)

    def update(self):
        key_choice = int(self.keyBox.get_active_id())
        value = self.get_value()
        if value is not None and self.valueBox.get_sensitive() and self.sbox.setting._value.get(key_choice) != value:
            self.sbox.setting._value[int(key_choice)] = value
            _write_async(self.sbox.setting, value, self.sbox, key=int(key_choice))


class MultipleControl(Gtk.ListBox, Control):
    def __init__(self, sbox, change, button_label="...", delegate=None):
        super().__init__()
        self.init(sbox, delegate)
        self.set_selection_mode(Gtk.SelectionMode.NONE)
        self.set_no_show_all(True)
        self._showing = True
        self.setup(sbox.setting)  # set up the data and boxes for the sub-controls
        btn = Gtk.Button(label=button_label)
        btn.connect(GtkSignal.CLICKED.value, self.toggle_display)
        self._button = btn
        hbox = Gtk.HBox(homogeneous=False, spacing=6)
        hbox.pack_end(change, False, False, 0)
        hbox.pack_end(btn, False, False, 0)
        self._header = hbox
        vbox = Gtk.VBox(homogeneous=False, spacing=6)
        vbox.pack_start(hbox, True, True, 0)
        vbox.pack_end(self, True, True, 0)
        self.vbox = vbox
        self.toggle_display()
        _disable_listbox_highlight_bg(self)

    def layout(self, sbox, label, change, spinner, failed):
        self._header.pack_start(label, False, False, 0)
        self._header.pack_end(spinner, False, False, 0)
        self._header.pack_end(failed, False, False, 0)
        sbox.pack_start(self.vbox, True, True, 0)
        sbox._button = self._button
        return True

    def toggle_display(self, *_args):
        self._showing = not self._showing
        if not self._showing:
            for c in self.get_children():
                c.hide()
            self.hide()
        else:
            self.show()
            for c in self.get_children():
                c.show_all()


class MultipleToggleControl(MultipleControl):
    def setup(self, setting):
        self._label_control_pairs = []
        for k in setting._validator.get_options():
            h = Gtk.HBox(homogeneous=False, spacing=0)
            lbl_text = str(k)
            lbl_tooltip = None
            if hasattr(setting, "_labels"):
                l1, l2 = setting._labels.get(k, (None, None))
                lbl_text = l1 if l1 else lbl_text
                lbl_tooltip = l2 if l2 else lbl_tooltip
            lbl = Gtk.Label(label=lbl_text)
            h.set_tooltip_text(lbl_tooltip or " ")
            control = Gtk.Switch()
            control._setting_key = int(k)
            control.connect(GtkSignal.NOTIFY_ACTIVE.value, self.toggle_notify)
            h.pack_start(lbl, False, False, 0)
            h.pack_end(control, False, False, 0)
            lbl.set_margin_start(30)
            self.add(h)
            self._label_control_pairs.append((lbl, control))

    def toggle_notify(self, switch, _active):
        if switch.get_sensitive():
            key = switch._setting_key
            new_state = switch.get_state()
            if self.sbox.setting._value[key] != new_state:
                self.sbox.setting._value[key] = new_state
                _write_async(self.sbox.setting, new_state, self.sbox, key=int(key))

    def set_value(self, value):
        if value is None:
            return
        active = 0
        total = len(self._label_control_pairs)
        to_join = []
        for lbl, elem in self._label_control_pairs:
            v = value.get(elem._setting_key, None)
            if v is not None:
                elem.set_state(v)
            if elem.get_state():
                active += 1
            to_join.append(f"{lbl.get_text()}: {str(elem.get_state())}")
        b = ", ".join(to_join)
        self._button.set_label(f"{active} / {total}")
        self._button.set_tooltip_text(b)


class MultipleRangeControl(MultipleControl):
    def setup(self, setting):
        self._items = []
        for item in setting._validator.items:
            lbl_text = str(item)
            lbl_tooltip = None
            if hasattr(setting, "_labels"):
                l1, l2 = setting._labels.get(int(item), (None, None))
                lbl_text = l1 if l1 else lbl_text
                lbl_tooltip = l2 if l2 else lbl_tooltip
            item_lbl = Gtk.Label(label=lbl_text)
            self.add(item_lbl)
            self.set_tooltip_text(lbl_tooltip or " ")
            item_lb = Gtk.ListBox()
            item_lb.set_selection_mode(Gtk.SelectionMode.NONE)
            item_lb._sub_items = []
            for sub_item in setting._validator.sub_items[item]:
                h = Gtk.HBox(homogeneous=False, spacing=20)
                lbl_text = str(sub_item)
                lbl_tooltip = None
                if hasattr(setting, "_labels_sub"):
                    l1, l2 = setting._labels_sub.get(str(sub_item), (None, None))
                    lbl_text = l1 if l1 else lbl_text
                    lbl_tooltip = l2 if l2 else lbl_tooltip
                sub_item_lbl = Gtk.Label(label=lbl_text)
                h.set_tooltip_text(lbl_tooltip or " ")
                h.pack_start(sub_item_lbl, False, False, 0)
                sub_item_lbl.set_margin_start(30)
                if sub_item.widget == "Scale":
                    control = Gtk.Scale.new_with_range(
                        Gtk.Orientation.HORIZONTAL,
                        sub_item.minimum,
                        sub_item.maximum,
                        1,
                    )
                    control.set_round_digits(0)
                    control.set_digits(0)
                    h.pack_end(control, True, True, 0)
                elif sub_item.widget == "SpinButton":
                    control = Gtk.SpinButton.new_with_range(sub_item.minimum, sub_item.maximum, 1)
                    control.set_digits(0)
                    h.pack_end(control, False, False, 0)
                else:
                    raise NotImplementedError
                control.connect(GtkSignal.VALUE_CHANGED.value, self.changed, item, sub_item)
                item_lb.add(h)
                h._setting_sub_item = sub_item
                h._label, h._control = sub_item_lbl, control
                item_lb._sub_items.append(h)
            item_lb._setting_item = item
            _disable_listbox_highlight_bg(item_lb)
            self.add(item_lb)
            self._items.append(item_lb)

    def changed(self, control, item, sub_item):
        if control.get_sensitive():
            if hasattr(control, "_timer"):
                control._timer.cancel()
            control._timer = Timer(0.5, lambda: GLib.idle_add(self._write, control, item, sub_item))
            control._timer.start()

    def _write(self, control, item, sub_item):
        control._timer.cancel()
        delattr(control, "_timer")
        new_state = int(control.get_value())
        if self.sbox.setting._value[int(item)][str(sub_item)] != new_state:
            self.sbox.setting._value[int(item)][str(sub_item)] = new_state
            _write_async(self.sbox.setting, self.sbox.setting._value[int(item)], self.sbox, key=int(item))

    def set_value(self, value):
        if value is None:
            return
        b = ""
        n = 0
        for ch in self._items:
            item = ch._setting_item
            v = value.get(int(item), None)
            if v is not None:
                b += f"{str(item)}: ("
                to_join = []
                for c in ch._sub_items:
                    sub_item = c._setting_sub_item
                    try:
                        sub_item_value = v[str(sub_item)]
                    except KeyError:
                        sub_item_value = c._control.get_value()
                    c._control.set_value(sub_item_value)
                    n += 1
                    to_join.append(f"{str(sub_item)}={sub_item_value}")
                b += ", ".join(to_join) + ") "
        lbl_text = ngettext("%d value", "%d values", n) % n
        self._button.set_label(lbl_text)
        self._button.set_tooltip_text(b)


class PackedRangeControl(MultipleRangeControl):
    def setup(self, setting):
        self._items = []
        validator = setting._validator
        for item in range(validator.count):
            h = Gtk.HBox(homogeneous=False, spacing=0)
            lbl = Gtk.Label(label=str(validator.keys[item]))
            control = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, validator.min_value, validator.max_value, 1)
            control.set_round_digits(0)
            control.set_digits(0)
            control.connect(GtkSignal.VALUE_CHANGED.value, self.changed, validator.keys[item])
            h.pack_start(lbl, False, False, 0)
            h.pack_end(control, True, True, 0)
            h._setting_item = validator.keys[item]
            h.control = control
            lbl.set_margin_start(30)
            self.add(h)
            self._items.append(h)

    def changed(self, control, item):
        if control.get_sensitive():
            if hasattr(control, "_timer"):
                control._timer.cancel()
            control._timer = Timer(0.5, lambda: GLib.idle_add(self._write, control, item))
            control._timer.start()

    def _write(self, control, item):
        control._timer.cancel()
        delattr(control, "_timer")
        new_state = int(control.get_value())
        if self.sbox.setting._value[int(item)] != new_state:
            self.sbox.setting._value[int(item)] = new_state
            _write_async(self.sbox.setting, self.sbox.setting._value[int(item)], self.sbox, key=int(item))

    def set_value(self, value):
        if value is None:
            return
        b = ""
        n = len(self._items)
        for h in self._items:
            item = h._setting_item
            v = value.get(int(item), None)
            if v is not None:
                h.control.set_value(v)
            else:
                v = self.sbox.setting._value[int(item)]
            b += f"{str(item)}: ({str(v)}) "
        lbl_text = ngettext("%d value", "%d values", n) % n
        self._button.set_label(lbl_text)
        self._button.set_tooltip_text(b)


class GraphicEQControl(MultipleControl):
    def setup(self, setting):
        self._items = []
        validator = setting._validator
        row = Gtk.ListBoxRow()
        hbox = Gtk.HBox(homogeneous=True, spacing=8)
        for item in range(validator.count):
            vbox = Gtk.VBox(homogeneous=False, spacing=2)
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, validator.min_value, validator.max_value, 1)
            scale.set_inverted(True)
            scale.set_round_digits(0)
            scale.set_digits(0)
            scale.set_draw_value(True)
            scale.connect("format-value", lambda s, v: f"{int(v)} dB")
            scale.set_has_origin(True)
            scale.set_size_request(-1, 150)
            scale.add_mark(0, Gtk.PositionType.LEFT, "0")
            scale.connect(GtkSignal.VALUE_CHANGED.value, self._changed, validator.keys[item])
            lbl = Gtk.Label(label=str(validator.keys[item]))
            lbl.set_line_wrap(True)
            lbl.set_justify(Gtk.Justification.CENTER)
            vbox.pack_start(scale, True, True, 0)
            vbox.pack_end(lbl, False, False, 0)
            vbox._setting_item = validator.keys[item]
            vbox.control = scale
            hbox.pack_start(vbox, True, True, 0)
            self._items.append(vbox)
        row.add(hbox)
        self.add(row)

    def _changed(self, control, item):
        if control.get_sensitive():
            if hasattr(control, "_timer"):
                control._timer.cancel()
            control._timer = Timer(0.5, lambda: GLib.idle_add(self._write, control, item))
            control._timer.start()

    def _write(self, control, item):
        control._timer.cancel()
        delattr(control, "_timer")
        new_state = int(control.get_value())
        value = self.sbox.setting._value
        if not isinstance(value, dict):
            return
        if value.get(int(item)) != new_state:
            value[int(item)] = new_state
            _write_async(self.sbox.setting, value[int(item)], self.sbox, key=int(item))

    def set_value(self, value):
        if value is None:
            return
        b = ""
        n = len(self._items)
        stored = self.sbox.setting._value if isinstance(self.sbox.setting._value, dict) else {}
        for vbox in self._items:
            item = vbox._setting_item
            v = value.get(int(item))
            if v is not None:
                vbox.control.set_value(v)
            else:
                v = stored.get(int(item), 0)
            b += f"{str(item)}: ({str(v)}) "
        lbl_text = ngettext("%d value", "%d values", n) % n
        self._button.set_label(lbl_text)
        self._button.set_tooltip_text(b)


# control with an ID key that determines what else to show
class _HeteroToggleSwitch(Gtk.Switch):
    """Gtk.Switch with int-valued get/set_value for HeteroKeyControl.

    Maps switch True/False to the field's wire on/off integer values so the
    surrounding control machinery (changed handler, get_value, set_value) can
    stay int-based like every other field kind.
    """

    def __init__(self, on_value: int = 1, off_value: int = 2, **kwargs):
        super().__init__(**kwargs)
        self._on = int(on_value)
        self._off = int(off_value)

    def get_value(self) -> int:
        return self._on if self.get_state() else self._off

    def set_value(self, value) -> None:
        self.set_state(int(value) == self._on)


class HeteroKeyControl(Gtk.HBox, Control):
    def __init__(self, sbox, delegate=None):
        super().__init__(homogeneous=False, spacing=6)
        self.init(sbox, delegate)
        self._items = {}
        for item in sbox.setting.possible_fields:
            if item["label"]:
                item_lblbox = Gtk.Label(label=item["label"])
                self.pack_start(item_lblbox, False, False, 0)
                item_lblbox.set_visible(False)
            else:
                item_lblbox = None

            item_box = ComboBoxText()
            if item["kind"] == settings.Kind.CHOICE:
                for entry in item["choices"]:
                    item_box.append(str(int(entry)), str(entry))
                item_box.set_active(0)
                item_box.connect(GtkSignal.CHANGED.value, self.changed)
                self.pack_start(item_box, False, False, 0)
            elif item["kind"] == settings.Kind.TOGGLE:
                # Right-align like standard TOGGLE settings — pack_end so the
                # switch hugs the right edge while other fields stay left.
                item_box = _HeteroToggleSwitch(
                    on_value=item.get("on_value", 1),
                    off_value=item.get("off_value", 2),
                    halign=Gtk.Align.CENTER,
                    valign=Gtk.Align.CENTER,
                )
                item_box.connect(GtkSignal.NOTIFY_ACTIVE.value, self.changed)
                self.pack_end(item_box, False, False, 0)
            elif item["kind"] == settings.Kind.COLOR:
                item_box = Gtk.ColorButton()
                item_box.connect(GtkSignal.COLOR_SET.value, self.changed)
                self.pack_start(item_box, False, False, 0)
            elif item["kind"] == settings.Kind.RANGE:
                item_box = Scale()
                item_box.set_range(item["min"], item["max"])
                item_box.set_round_digits(0)
                item_box.set_digits(0)
                item_box.set_increments(1, 5)
                # Halving tick marks are an intensity-slider feature only.
                if item.get("halving") and str(item.get("name")) == str(hidpp20.LEDParam.intensity):
                    steps = getattr(sbox.setting._device, "_brightness_steps", 0) or settings_templates.auto_step_count(
                        item["max"]
                    )
                    for mark in settings_templates.halving_marks(item["max"], steps):
                        item_box.add_mark(mark, Gtk.PositionType.BOTTOM, None)
                if item.get("display_seconds", False):
                    item_box.connect("format-value", lambda _s, v: f"{int(v) / 1000:.2f}s")
                item_box.connect(GtkSignal.VALUE_CHANGED.value, self.changed)
                self.pack_start(item_box, True, True, 0)
            item_box.set_visible(False)
            self._items[str(item["name"])] = (item_lblbox, item_box)

    def get_value(self):
        result = {}
        for k, (_lblbox, box) in self._items.items():
            if isinstance(box, Gtk.ColorButton):
                rgba = box.get_rgba()
                r = int(rgba.red * 255)
                g = int(rgba.green * 255)
                b = int(rgba.blue * 255)
                result[str(k)] = (r << 16) | (g << 8) | b
            else:
                result[str(k)] = box.get_value()
        data_class = getattr(self.sbox.setting._validator, "data_class", hidpp20.LEDEffectSetting)
        result = data_class(**result)
        return result

    def set_value(self, value):
        self.set_sensitive(False)
        id_ = value.ID if value is not None else 0
        self._apply_id_ranges(id_)
        if value is not None:
            for k, v in value.__dict__.items():
                if k in self._items:
                    (lblbox, box) = self._items[k]
                    if isinstance(box, Gtk.ColorButton):
                        rgba = Gdk.RGBA()
                        color_string = f"#{v:06X}"  # e.g. "#FF0000"
                        rgba.parse(color_string)
                        box.set_rgba(rgba)
                    else:
                        box.set_value(v)
        self.setup_visibles(id_)

    def setup_visibles(self, id_):
        fields = self.sbox.setting.fields_map[id_][1] if id_ in self.sbox.setting.fields_map else {}
        for name, (lblbox, box) in self._items.items():
            visible = name in fields or name == "ID"
            if lblbox:
                lblbox.set_visible(visible)
            box.set_visible(visible)

    def changed(self, control, *_args):
        # *_args swallows the extra GParamSpec passed by Gtk.Switch's
        # "notify::active" signal — other field signals pass just (widget,).
        if self.get_sensitive() and control.get_sensitive():
            if "ID" in self._items and control == self._items["ID"][1]:
                new_id = int(self._items["ID"][1].get_value())
                self.setup_visibles(new_id)
                self._apply_id_ranges(new_id)
                self._apply_id_defaults(new_id)
            if hasattr(control, "_timer"):
                control._timer.cancel()
            control._timer = Timer(0.3, lambda: GLib.idle_add(self._write, control))
            control._timer.start()

    def _apply_id_ranges(self, id_):
        """Reset every RANGE widget to its field's global min/max, then apply
        per-effect overrides from fields_map[id_][3]. Reset-first ensures
        switching from an override (e.g. Ripple 2-200) to an effect without
        one restores the global range instead of inheriting the narrow one."""
        fields_map = getattr(self.sbox.setting, "fields_map", None)
        entry = fields_map.get(id_) if fields_map else None
        ranges = entry[3] if entry and len(entry) > 3 else {}
        for field in self.sbox.setting.possible_fields:
            if field.get("kind") != settings.Kind.RANGE:
                continue
            name = str(field["name"])
            if name not in self._items:
                continue
            _, box = self._items[name]
            lo, hi = ranges.get(field["name"], (field.get("min", 0), field.get("max", 0)))
            box.set_range(lo, hi)

    def _apply_id_defaults(self, id_):
        """Apply fields_map[id_][2] defaults to RANGE widgets sitting at min."""
        fields_map = getattr(self.sbox.setting, "fields_map", None)
        if not fields_map or id_ not in fields_map:
            return
        entry = fields_map[id_]
        if len(entry) < 3:
            return
        defaults = entry[2]
        ranges = entry[3] if len(entry) > 3 else {}
        field_by_name = {str(f["name"]): f for f in self.sbox.setting.possible_fields}
        for param_name, default_value in defaults.items():
            name = str(param_name)
            if name not in self._items:
                continue
            field = field_by_name.get(name)
            if field is None or field.get("kind") != settings.Kind.RANGE:
                continue
            _, box = self._items[name]
            effective_min = ranges[param_name][0] if param_name in ranges else field.get("min", 0)
            if box.get_value() == effective_min:
                box.set_value(default_value)

    def _write(self, control):
        control._timer.cancel()
        delattr(control, "_timer")
        new_state = self.get_value()
        if self.sbox.setting._value != new_state:
            _write_async(self.sbox.setting, new_state, self.sbox)


_allowables_icons = {True: "changes-allow", False: "changes-prevent", settings.SENSITIVITY_IGNORE: "dialog-error"}
_allowables_tooltips = {
    True: _("Changes allowed"),
    False: _("No changes allowed"),
    settings.SENSITIVITY_IGNORE: _("Ignore this setting"),
}
_next_allowable = {True: False, False: settings.SENSITIVITY_IGNORE, settings.SENSITIVITY_IGNORE: True}


# clicking on the lock icon changes from changeable to unchangeable to ignore
# Settings whose operation depends on LED Control being set to Solaar.
# Zone settings (rgb_zone_*) are matched by prefix because their name carries
# the zone index (rgb_zone_1, rgb_zone_2, ...).
_SW_CONTROL_DEPENDENT_NAMES = ("rgb_idle_timeout", "rgb_idle_effect", "rgb_sleep_timeout")
_SW_CONTROL_DEPENDENT_PREFIXES = ("rgb_zone_",)
# headset_led_control = whether Solaar holds the live-coloring claim (off lets
# another app drive the LEDs). The 0x0620 per-zone painting and the 0x0621
# onboard effect are both live LED control, so both need the claim; per-zone
# additionally needs the onboard effect on Static (the per-key analog of
# needs-rgb_control + zone-Static). The 0x0622 signature effects are stored
# settings (startup/shutdown colors) and stay ungated.
_HEADSET_LED_DEPENDENT_NAMES = ("headset_per_zone_lighting", "headset-onboard-effect")


def _sw_control_blocked(device):
    """True when LED Control is not Solaar. Reads from setting._value first,
    then the persister, so the gate is right at panel load before live reads
    have populated. Accepts either the current bool (BooleanValidator) or the
    legacy int 3/0 (older ChoicesValidator persister entries)."""
    persister = getattr(device, "persister", None)
    if persister is None:
        return False
    value = None
    for s in getattr(device, "settings", []) or []:
        if s.name == "rgb_control":
            value = s._value
            break
    if value is None:
        value = persister.get("rgb_control")
    if value is None:
        return False
    # Solaar = bool True or legacy int 3; everything else (False, 0, …) blocks.
    return value not in (True, 3)


def _headset_led_blocked(device):
    """True when the headset's LED Control is off (Device/firmware mode).
    Reads setting._value first, then the persister; accepts the current bool
    or a legacy int 0/1 from the old ChoicesValidator persister entries."""
    persister = getattr(device, "persister", None)
    if persister is None:
        return False
    value = None
    for s in getattr(device, "settings", []) or []:
        if s.name == "headset_led_control":
            value = s._value
            break
    if value is None:
        value = persister.get("headset_led_control")
    if value is None:
        return False
    return value not in (True, 1)


def _cluster_effect_blocks_perzone(device):
    """True when the headset's 0x0621 onboard effect is not Fixed — a
    non-Fixed cluster animation masks the per-zone buffer. Mirrors
    `_zone_effect_blocks_perkey`. False when the device has no
    onboard-effect setting (nothing to mask against)."""
    persister = getattr(device, "persister", None)
    value = None
    for s in getattr(device, "settings", []) or []:
        if s.name == "headset-onboard-effect":
            value = s._value if s._value is not None else (persister.get(s.name) if persister else None)
            break
    else:
        return False
    if value is None:
        return False
    return int(getattr(value, "ID", 0)) != 0


def _zone_effect_blocks_perkey(device):
    """True when any zone effect's saved ID is not Static (0x01) — zone
    animations mask the per-key buffer regardless of SW control state."""
    persister = getattr(device, "persister", None)
    if persister is None:
        return False
    for s in getattr(device, "settings", []) or []:
        if not s.name.startswith("rgb_zone_"):
            continue
        v = s._value if s._value is not None else persister.get(s.name)
        if v is None:
            continue
        if int(getattr(v, "ID", 0) or 0) != 0x01:
            return True
    return False


def _set_row_sensitive(device, name, can_function):
    """Apply sensitivity to a single setting's control row. Combines the
    user's lock-icon opt-in (persister sensitivity) with the can-function
    gate so neither alone can override the other."""
    device_id = (device.receiver.path if device.receiver else device.path, device.number)
    sbox = _items.get((device_id[0], device_id[1], name))
    if sbox is None or not hasattr(sbox, "_control"):
        return
    persister = getattr(device, "persister", None)
    user_allowed = persister.get_sensitivity(name) if persister else True
    sbox._control.set_sensitive(user_allowed is True and can_function)


def _gate_blocks(device, name):
    """Single source of truth for "is this setting's row gated off?". Used by
    `_apply_rgb_gates` to grey rows and by `_update_setting_item` so async-read
    completions can't undo the grey-out when their callbacks land later."""
    if name in _SW_CONTROL_DEPENDENT_NAMES or any(name.startswith(p) for p in _SW_CONTROL_DEPENDENT_PREFIXES):
        return _sw_control_blocked(device)
    if name == "per-key-lighting":
        return _sw_control_blocked(device) or _zone_effect_blocks_perkey(device)
    if name in _HEADSET_LED_DEPENDENT_NAMES:
        if _headset_led_blocked(device):
            return True
        # Per-zone painting additionally needs the onboard effect on Static.
        return name == "headset_per_zone_lighting" and _cluster_effect_blocks_perzone(device)
    return False


def _apply_rgb_gates(device):
    """Grey out RGB settings whose prerequisites aren't met. Visual-only:
    leaves persister _sensitive flags (user lock-icon opt-ins) intact.

    - rgb_zone_* and rgb_idle_*/rgb_sleep_timeout need LED Control = Solaar
      (rgb_control == 3).
    - per-key-lighting needs LED Control = Solaar AND every zone effect on
      Static (0x01), because non-Static zone animations mask per-key writes.
    """
    for s in getattr(device, "settings", []) or []:
        name = s.name
        if (
            name in _SW_CONTROL_DEPENDENT_NAMES
            or any(name.startswith(p) for p in _SW_CONTROL_DEPENDENT_PREFIXES)
            or name == "per-key-lighting"
            or name in _HEADSET_LED_DEPENDENT_NAMES
        ):
            _set_row_sensitive(device, name, not _gate_blocks(device, name))


def _change_click(_button, sbox):
    allowed = sbox._change_icon._allowed
    new_allowed = _next_allowable[allowed]
    sbox._control.set_sensitive(new_allowed is True)
    _change_icon(new_allowed, sbox)
    if sbox.setting._device.persister:  # remember the new setting sensitivity
        sbox.setting._device.persister.set_sensitivity(sbox.setting.name, new_allowed)
    if allowed == settings.SENSITIVITY_IGNORE:  # update setting if it was being ignored
        setting = next((s for s in sbox.setting._device.settings if s.name == sbox.setting.name), None)
        if setting:
            persisted = sbox.setting._device.persister.get(setting.name) if sbox.setting._device.persister else None
            if setting.persist and persisted is not None:
                _write_async(setting, persisted, sbox)
            else:
                _read_async(setting, True, sbox, bool(sbox.setting._device.online), sbox._control.get_sensitive())
    elif new_allowed == settings.SENSITIVITY_IGNORE and sbox.setting.name == "per-key-lighting":
        # User just opted out of per-key lighting. The firmware effect engine
        # is currently in its OOR "direct mode" slot showing the per-key buffer
        # (entered when the prep sequence wrote effectIdx=numEffects via
        # SetEffectByIndex on 0x8071). Writing a regular in-range effectIdx
        # with persist=1 displaces that slot and the saved zone effect becomes
        # the visible layer again. See LOGITECH_HIDPP2_PROTOCOL.md
        # "Per-key prep sequence" and 0x8071 SetEffectByIndex persist=1
        # requirement.
        device = sbox.setting._device
        for s in device.settings:
            if s.name.startswith("rgb_zone_") and s._value is not None:
                _write_async(s, s._value, None)
                break  # one zone-effect write is enough to flip the engine
    if sbox.setting.name.startswith("rgb_zone_"):
        # Toggling zone-effect sensitivity changes the effective base color
        # for per-key unset cells (zone color ↔ black). When per-key is
        # opted-in, repaint it so the unset cells pick up the new base.
        from logitech_receiver import rgb_power

        device = sbox.setting._device
        perkey, has_paint = rgb_power.perkey_has_paint(device)
        if has_paint:
            _write_async(perkey, perkey._value, None)
    # The lock icon on rgb_control, any zone, per-key, or headset_led_control
    # can change whether a dependent row is functional — re-evaluate the gate.
    name = sbox.setting.name
    if name in ("rgb_control", "per-key-lighting", "headset_led_control", "headset-onboard-effect") or name.startswith(
        "rgb_zone_"
    ):
        _apply_rgb_gates(sbox.setting._device)
    return True


def _change_icon(allowed, sbox):
    if allowed in _allowables_icons:
        previous = getattr(sbox._change_icon, "_allowed", None)
        sbox._change_icon._allowed = allowed
        sbox._change_icon.set_from_icon_name(_allowables_icons[allowed], Gtk.IconSize.BUTTON)
        sbox._change.set_tooltip_text(_allowables_tooltips[allowed])
        sbox._change.get_accessible().set_name(f"{sbox.setting.label} — {_allowables_tooltips[allowed]}")
        if previous is not None and previous != allowed and _panel is not None:
            _panel.lock_changed(sbox)


def _create_sbox(s, sensitive):
    if not s.display:
        return
    sbox = Gtk.HBox(homogeneous=False, spacing=8)
    sbox.setting = s
    sbox.kind = s.kind
    if s.description:
        sbox.set_tooltip_text(s.description)
    lbl = Gtk.Label(label=s.label, xalign=0, wrap=True)
    label = Gtk.EventBox()
    label.add(lbl)
    sbox._label = label
    spinner = Gtk.Spinner()
    spinner.set_tooltip_text(_("Working") + "...")
    sbox._spinner = spinner
    failed = Gtk.Image.new_from_icon_name("dialog-warning", Gtk.IconSize.SMALL_TOOLBAR)
    failed.set_tooltip_text(_("Read/write operation failed."))
    sbox._failed = failed
    sbox._change_icon = Gtk.Image()
    change = Gtk.Button()
    sbox._change = change
    change.set_relief(Gtk.ReliefStyle.NONE)
    change.add(sbox._change_icon)
    _change_icon(sensitive if sensitive in _allowables_icons else False, sbox)
    change.connect(GtkSignal.CLICKED.value, _change_click, sbox)

    editor_path = getattr(s, "editor_class", None)
    if editor_path:
        try:
            mod_name, _sep, cls_name = editor_path.partition(":")
            import importlib

            mod = importlib.import_module(mod_name)
            cls = getattr(mod, cls_name)
            control = cls(sbox)
        except Exception as e:
            logger.warning("setting %s editor_class %r failed (%s); falling back to default", s.name, editor_path, repr(e))
            control = None
    else:
        control = None

    if control is not None:
        pass
    elif s.kind == settings.Kind.TOGGLE:
        control = ToggleControl(sbox)
    elif s.kind == settings.Kind.RANGE:
        control = SliderControl(sbox)
    elif s.kind == settings.Kind.CHOICE:
        control = _create_choice_control(sbox)
    elif s.kind == settings.Kind.MAP_CHOICE:
        control = MapChoiceControl(sbox)
    elif s.kind == settings.Kind.MULTIPLE_TOGGLE:
        control = MultipleToggleControl(sbox, change)
    elif s.kind == settings.Kind.MULTIPLE_RANGE:
        control = MultipleRangeControl(sbox, change)
    elif s.kind == settings.Kind.PACKED_RANGE:
        control = PackedRangeControl(sbox, change)
    elif s.kind == settings.Kind.GRAPHIC_EQ:
        control = GraphicEQControl(sbox, change)
    elif s.kind == settings.Kind.HETERO:
        control = HeteroKeyControl(sbox, change)
    else:
        logger.warning("setting %s display not implemented", s.label)
        return None

    control.set_sensitive(False)  # the first read will enable it
    lbl.set_mnemonic_widget(control)
    control.layout(sbox, label, change, spinner, failed)
    sbox._control = control
    sbox.show_all()
    spinner.start()  # the first read will stop it
    failed.set_visible(False)
    return sbox


def _update_setting_item(sbox, value, is_online=True, sensitive=True, null_okay=False):
    sbox._spinner.stop()
    sensitive = sbox._change_icon._allowed if sensitive is None else sensitive
    name = sbox.setting.name
    can_function = not _gate_blocks(sbox.setting._device, name)
    if value is None and not null_okay:
        sbox._control.set_sensitive(sensitive is True and can_function)
        _change_icon(sensitive, sbox)
        sbox._failed.set_visible(is_online)
        return
    sbox._failed.set_visible(False)
    sbox._control.set_sensitive(False)
    try:  # a call was producing a TypeError so guard against that
        sbox._control.set_value(value)
    except TypeError as e:
        logger.warning("%s: error setting control value (%s): %s", sbox.setting.name, sbox.setting._device, repr(e))
    sbox._control.set_sensitive(sensitive is True and can_function)
    _change_icon(sensitive, sbox)
    # rgb_control / rgb_zone_* gate per-key; headset_led_control and the
    # headset-onboard-effect gate the per-zone row — re-evaluate on a change.
    if name in ("rgb_control", "headset_led_control", "headset-onboard-effect") or name.startswith("rgb_zone_"):
        _apply_rgb_gates(sbox.setting._device)


def _disable_listbox_highlight_bg(lb):
    colour = Gdk.RGBA()
    colour.parse("rgba(0,0,0,0)")
    for child in lb.get_children():
        child.override_background_color(Gtk.StateFlags.PRELIGHT, colour)


def _matches(setting, terms, *, include_description=True):
    """Match translated text as well as the name used by solaar config."""
    if not terms:
        return True
    text = f"{setting.label} {setting.name}"
    if include_description and setting.description:
        text += f" {setting.description}"
    text = text.casefold()
    return all(term in text for term in terms)


class _SettingsPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.device_id = None
        self._current = set()
        self._slider_labels = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text(_("Search settings"))
        self.search.get_accessible().set_name(_("Search settings"))
        self.search.set_tooltip_text(_("Search settings (Ctrl+F)"))
        self.search.connect("stop-search", lambda entry: entry.set_text(""))
        self._search_changed = self.search.connect("changed", self._filter)

        self._lock_filters = (
            (None, _("All settings")),
            (True, _("Unlocked")),
            (False, _("Locked")),
            (settings.SENSITIVITY_IGNORE, _("Ignored")),
        )
        self._locks = Gtk.ComboBoxText()
        for _state, title in self._lock_filters:
            self._locks.append_text(title)
        self._locks.set_active(0)
        self._locks.set_tooltip_text(_("Filter by lock state"))
        self._locks.get_accessible().set_name(_("Filter by lock state"))
        self._lock_changed = self._locks.connect("changed", self._filter)

        self._descriptions = Gtk.CheckButton(label=_("Show descriptions"))
        self._descriptions.connect("toggled", lambda _button: self._filter())
        self._count = Gtk.Label(xalign=0)
        heading = Gtk.Box(spacing=8)
        heading.pack_start(self._count, True, True, 0)
        heading.pack_end(self._descriptions, False, False, 0)
        filters = Gtk.Box(spacing=8)
        filters.pack_start(self.search, True, True, 0)
        filters.pack_end(self._locks, False, False, 0)
        self._toolbar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._toolbar.add(heading)
        self._toolbar.add(filters)
        self.pack_start(self._toolbar, False, False, 0)

        self.rows = Gtk.ListBox()
        self.rows.set_selection_mode(Gtk.SelectionMode.NONE)
        self.rows.set_header_func(self._separator)
        placeholder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER)
        self._empty = Gtk.Label(wrap=True)
        self._clear = Gtk.Button(label=_("Clear filters"), halign=Gtk.Align.CENTER)
        self._clear.connect("clicked", self._clear_filters)
        placeholder.add(self._empty)
        placeholder.add(self._clear)
        self.rows.set_placeholder(placeholder)
        placeholder.show_all()
        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.get_style_context().add_class("settings-scroll")
        self._scroll.set_min_content_height(120)
        self._scroll.add(self.rows)
        self.pack_start(self._scroll, True, True, 0)

    @staticmethod
    def _separator(row, before):
        if before is None:
            row.set_header(None)
        elif row.get_header() is None:
            row.set_header(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

    def add_setting(self, sbox):
        row = Gtk.ListBoxRow(activatable=False, selectable=False, can_focus=False)
        row.set_no_show_all(True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=8, margin_top=5, margin_bottom=5)
        content.add(sbox)
        description = Gtk.Label(xalign=0, wrap=True, margin_top=2, margin_bottom=4, margin_end=8)
        description.get_style_context().add_class("setting-description")
        content.add(description)
        content.show()
        row.add(content)
        row.sbox = sbox
        row.description = description
        self.rows.add(row)

    def show_device(self, device_id, is_online, rows):
        changed = self.device_id != device_id
        self.device_id = device_id
        for row in self._current - rows:
            row.hide()
            if row.sbox.kind == settings.Kind.RANGE:
                self._slider_labels.remove_widget(row.sbox._label)
        for row in rows - self._current:
            if row.sbox.kind == settings.Kind.RANGE:
                self._slider_labels.add_widget(row.sbox._label)
        self._current = rows
        for row in rows:
            row.sbox.set_sensitive(is_online)
            row.description.set_text(row.sbox.setting.description or "")
        self._toolbar.set_visible(bool(rows))
        self._clear.set_visible(bool(rows))
        self._empty.set_text(_("No matching settings") if rows else _("No settings available for this device"))
        if changed:
            self._clear_filters()
        else:
            self._filter()

    def _clear_filters(self, button=None):
        with self._locks.handler_block(self._lock_changed), self.search.handler_block(self._search_changed):
            self._locks.set_active(0)
            self.search.set_text("")
        self._scroll.get_vadjustment().set_value(0)
        self._filter()
        if button is not None:
            self.search.grab_focus()

    def lock_changed(self, sbox):
        if self._locks.get_active() and sbox.get_ancestor(Gtk.ListBoxRow) in self._current:
            self._filter()

    def _filter(self, entry=None):
        # Only change visibility. Settings reads and writes stay in their normal
        # update paths, including while a row is hidden by the search.
        terms = self.search.get_text().casefold().split()
        lock, _title = self._lock_filters[self._locks.get_active()]
        descriptions = self._descriptions.get_active()
        shown = 0
        for row in self._current:
            setting = row.sbox.setting
            matches_lock = lock is None or row.sbox._change_icon._allowed == lock
            visible = matches_lock and _matches(setting, terms)
            row.set_visible(visible)
            if visible:
                # Reveal the help text when it explains a search result.
                show_help = descriptions or not _matches(setting, terms, include_description=False)
                row.description.set_visible(bool(setting.description) and show_help)
                shown += 1
        total = len(self._current)
        if terms or lock is not None:
            count = ngettext("%(shown)d of %(total)d setting", "%(shown)d of %(total)d settings", total) % {
                "shown": shown,
                "total": total,
            }
        else:
            count = ngettext("%d setting", "%d settings", total) % total
        self._count.set_markup(f"<b>{GLib.markup_escape_text(count)}</b>")
        if entry is not None:
            self._scroll.get_vadjustment().set_value(0)


_panel = None
_items = {}


def create():
    global _panel
    assert _panel is None
    _panel = _SettingsPanel()
    return _panel


def update(device, is_online=None):
    assert _panel is not None
    assert device
    device_id = (device.receiver.path if device.receiver else device.path, device.number)
    if is_online is None:
        is_online = bool(device.online)

    rows = set()
    for s in device.settings:
        k = (device_id[0], device_id[1], s.name)
        sensitive = device.persister.get_sensitivity(s.name) if device.persister else True
        if k in _items:
            sbox = _items[k]
            sbox.setting = s  # use setting from current version of device
        else:
            sbox = _create_sbox(s, sensitive)
            if sbox is None:
                continue
            _items[k] = sbox
            _panel.add_setting(sbox)
        rows.add(sbox.get_ancestor(Gtk.ListBoxRow))
        _read_async(s, False, sbox, is_online, sensitive)

    _apply_rgb_gates(device)
    _panel.show_device(device_id, is_online, rows)


def clean(device):
    """Remove the controls for a given device serial.
    Needed after the device has been unpaired.
    """
    assert _panel is not None
    device_id = (device.receiver.path if device.receiver else device.path, device.number)
    if _panel.device_id == device_id:
        _panel.show_device(None, False, set())
    for k in list(_items.keys()):
        if k[0:2] == device_id:
            _panel.rows.remove(_items.pop(k).get_ancestor(Gtk.ListBoxRow))


def destroy():
    global _panel
    _panel = None
    _items.clear()


def change_setting(device, setting, values):
    """External interface to change a setting and have the GUI show the change"""
    assert device == setting._device
    GLib.idle_add(_change_setting, device, setting, values, priority=99)


def _change_setting(device, setting, values):
    device_path = device.receiver.path if device.receiver else device.path
    if (device_path, device.number, setting.name) in _items:
        sbox = _items[(device_path, device.number, setting.name)]
    else:
        sbox = None
    _write_async(setting, values[-1], sbox, None, key=values[0] if len(values) > 1 else None)


def record_setting(device, setting, values):
    """External interface to have the GUI show a change to a setting. Doesn't write to the device"""
    GLib.idle_add(_record_setting, device, setting, values, priority=99)


def _record_setting(device, setting_class, values):
    logger.debug("on %s changing setting %s to %s", device, setting_class.name, values)
    setting = next((s for s in device.settings if s.name == setting_class.name), None)
    if setting is None:
        logger.debug(
            "No setting for %s found on %s when trying to record a change made elsewhere",
            setting_class.name,
            device,
        )
    if setting:
        assert device == setting._device
        if len(values) > 1:
            setting.update_key_value(values[0], values[-1])
            value = {values[0]: values[-1]}
        else:
            setting.update(values[-1])
            value = values[-1]
        device_path = device.receiver.path if device.receiver else device.path
        if (device_path, device.number, setting.name) in _items:
            sbox = _items[(device_path, device.number, setting.name)]
            if sbox:
                _update_setting_item(sbox, value, sensitive=None)
