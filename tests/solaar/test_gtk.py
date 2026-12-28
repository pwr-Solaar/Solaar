import os
import subprocess
import sys

from solaar.gtk import create_parser


def test_arg_parse():
    parser = create_parser()
    res = parser.parse_args([])

    assert res.debug == 0
    assert res.hidraw_path is None
    assert res.restart_on_wake_up is False
    assert res.window is None
    assert res.battery_icons is None
    assert res.tray_icon_size is None


def test_arg_parse_debug():
    parser = create_parser()
    res = parser.parse_args(["--debug"])

    assert res.debug == 1


def test_arg_parse_version():
    parser = create_parser()
    res = parser.parse_args(["version"])

    assert res


def test_import_does_not_open_log(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path), PYTHONPATH=os.pathsep.join(sys.path))
    code = """
from pathlib import Path
from tempfile import gettempdir

import solaar.gtk

print(list(Path(gettempdir()).glob("Solaar_*")))
"""
    result = subprocess.run([sys.executable, "-c", code], env=env, check=True, capture_output=True, text=True)
    assert result.stdout.strip() == "[]"
