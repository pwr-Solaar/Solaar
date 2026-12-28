from unittest.mock import Mock

from solaar.ui import window


def test_receiver_overview(monkeypatch):
    model = window.Gtk.TreeStore(*window._COLUMN_TYPES)
    monkeypatch.setattr(window, "_model", model)
    monkeypatch.setattr(window, "_", lambda text: text)
    panel = Mock()
    label = panel._overview
    parent = model.append(None, ("r", 0, True, "Receiver", "", "", "", None))
    other = model.append(None, ("other", 0, True, "Other", "", "", "", None))
    model.append(other, ("other", 1, True, "Unrelated", "", "99%", "", None))

    window._update_receiver_overview("r", panel)
    label.set_visible.assert_called_with(False)

    mouse = model.append(parent, ("r", 1, True, "M & M", "", "0%", "", None))
    model.append(parent, ("r", 2, False, "Keyboard", "", "80%", "", None))
    window._update_receiver_overview("r", panel)
    label.set_visible.assert_called_with(True)
    label.set_text.assert_called_with("M & M — online · 0%\nKeyboard — offline")

    model.set_value(mouse, window.Column.STATUS_TEXT, "")
    window._update_receiver_overview("r", panel)
    label.set_text.assert_called_with("M & M — online\nKeyboard — offline")

    model.remove(mouse)
    window._update_receiver_overview("r", panel)
    label.set_text.assert_called_with("Keyboard — offline")
