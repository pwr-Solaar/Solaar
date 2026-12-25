import ast
import locale
import os
import platform

from pathlib import Path
from types import SimpleNamespace

import gi
import pytest

from logitech_receiver import common
from solaar import i18n

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # NOQA: E402

gtk_init = Gtk.init_check()[0]


@pytest.fixture
def set_locale_de():
    backup_lang = os.environ.get("LC_ALL", "")
    try:
        yield
    finally:
        os.environ["LC_ALL"] = backup_lang
        i18n.set_locale_to_system_default()


@pytest.mark.skipif(platform.system() == "Linux", reason="Adapt test for Linux")
def test_set_locale_to_system_default(set_locale_de):
    os.environ["LC_ALL"] = "de_DE.UTF-8"
    i18n.set_locale_to_system_default()

    language, encoding = locale.getlocale()

    assert language == "de_DE"
    assert encoding == "UTF-8"


def test_dynamic_messages_extractable():
    i18n_path = Path(__file__).resolve().parents[3] / "lib" / "logitech_receiver" / "i18n.py"
    tree = ast.parse(i18n_path.read_text(encoding="utf-8"))
    extracted = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    expected = {
        "failed",
        "discovery did not start",
        "the pairing lock did not open",
        "failed to open pairing lock",
        "LOW",
        "MEDIUM",
        "HIGH",
    }
    assert expected.issubset(extracted)


def test_test_bytes_ui_translates_before_formatting(monkeypatch):
    from solaar.ui import rule_conditions

    translations = {
        "bytes %(0)d to %(1)d, ranging from %(2)d to %(3)d": "range:%(0)d-%(1)d:%(2)d-%(3)d",
        "bytes %(0)d to %(1)d, mask %(2)d": "mask:%(0)d-%(1)d:%(2)d",
    }
    monkeypatch.setattr(rule_conditions, "_", lambda s: translations.get(s, s))

    assert rule_conditions.TestBytesUI._modes["range"].label_fn([0, 2, 10, 20]) == "range:0-2:10-20"
    assert rule_conditions.TestBytesUI._modes["mask"].label_fn([0, 2, 15]) == "mask:0-2:15"


@pytest.mark.skipif(not gtk_init, reason="requires Gtk")
def test_choice_control_little_translates_initial_and_refreshed_choices(monkeypatch):
    from solaar.ui import config_panel

    translations = {
        "LOW": "low-tr",
        "MEDIUM": "medium-tr",
        "HIGH": "high-tr",
        "Disabled": "disabled-tr",
        "Test": "測試",
        "Insert": "Vložit",
        "Paste": "Vložit",
        "Copy": "Kopírovat",
    }
    monkeypatch.setattr(config_panel, "_", lambda s: translations.get(s, s))

    initial_choices = common.NamedInts(LOW=0, MEDIUM=1, HIGH=2)
    sbox = SimpleNamespace(setting=SimpleNamespace(choices=initial_choices))
    updates = []
    delegate = SimpleNamespace(update=lambda: updates.append(True))

    def _items(combo):
        id_col = combo.get_id_column()
        text_col = combo.get_entry_text_column()
        return [(row[id_col], row[text_col]) for row in combo.get_model()]

    control = config_panel.ChoiceControlLittle(sbox, delegate=delegate)
    assert updates == []
    assert _items(control) == [
        ("0", "low-tr"),
        ("1", "medium-tr"),
        ("2", "high-tr"),
    ]
    control.set_sensitive(False)
    control.set_value(1)
    assert control.get_choice() == initial_choices["MEDIUM"]

    refreshed_choices = common.NamedInts(Disabled=0, HIGH=2)
    control.set_choices(refreshed_choices)
    assert _items(control) == [
        ("0", "disabled-tr"),
        ("2", "high-tr"),
    ]
    control.set_value(0)
    assert control.get_choice() == refreshed_choices["Disabled"]
    assert updates == []

    # MapChoiceControl passes the setting object directly (without an enclosing sbox).
    setting_direct = SimpleNamespace(choices=refreshed_choices, translate_choices=True)
    explicit_control = config_panel.ChoiceControlLittle(setting_direct, delegate=delegate, choices=refreshed_choices)
    assert _items(explicit_control) == [
        ("0", "disabled-tr"),
        ("2", "high-tr"),
    ]
    assert updates == []

    # Device/user-supplied choice names must not be passed through gettext.
    custom_choices = common.NamedInts()
    custom_choices[0] = "Test"
    custom_choices[1] = "測試"
    custom_sbox = SimpleNamespace(setting=SimpleNamespace(choices=custom_choices, translate_choices=False))
    custom_control = config_panel.ChoiceControlLittle(custom_sbox, delegate=delegate)
    assert _items(custom_control) == [
        ("0", "Test"),
        ("1", "測試"),
    ]
    direct_custom = SimpleNamespace(choices=custom_choices, translate_choices=False)
    direct_control = config_panel.ChoiceControlLittle(direct_custom, delegate=delegate, choices=custom_choices)
    assert _items(direct_control) == [
        ("0", "Test"),
        ("1", "測試"),
    ]
    assert updates == []

    # Distinct choices whose translations collide fall back to raw labels.
    colliding_choices = common.NamedInts(Insert=1, Paste=2, Copy=3)
    colliding_sbox = SimpleNamespace(setting=SimpleNamespace(choices=colliding_choices))
    colliding_control = config_panel.ChoiceControlLittle(colliding_sbox, delegate=delegate)
    assert _items(colliding_control) == [
        ("1", "Insert"),
        ("2", "Paste"),
        ("3", "Kopírovat"),
    ]
    assert updates == []


def test_choice_labels_disambiguates_colliding_translations(monkeypatch):
    from solaar.ui import config_panel

    translations = {
        "Insert": "Vložit",
        "Paste": "Vložit",
        "Copy": "Kopírovat",
        "A": "X",
        "B": "X",
        "C": "A",
    }
    monkeypatch.setattr(config_panel, "_", lambda s: translations.get(s, s))

    assert config_panel._choice_labels(["Insert", "Paste", "Copy"]) == ["Insert", "Paste", "Kopírovat"]
    assert config_panel._choice_labels(iter(["Insert", "Paste", "Copy"])) == ["Insert", "Paste", "Kopírovat"]
    assert config_panel._choice_labels(["A", "B", "C"]) == ["A", "B", "C"]
    assert config_panel._choice_labels(["Copy", "Copy"]) == ["Kopírovat", "Kopírovat"]
    assert config_panel._choice_labels(["Insert", "Paste"], translate=False) == ["Insert", "Paste"]
    assert config_panel._choice_labels([]) == []


def test_device_supplied_choice_settings_opt_out_of_choice_translation():
    from logitech_receiver import settings_templates

    assert settings_templates.HeadsetActiveEQPreset.translate_choices is False
    assert settings_templates.ChangeHost.translate_choices is False
