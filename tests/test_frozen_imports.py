import pytest

from tools.check_frozen import check_runtime, stdlib_imports


def test_unused_locale_and_external_dependencies_are_not_imported(tmp_path):
    module = tmp_path / "speech.py"
    module.write_text(
        "import colorsys as colors, numpy\n"
        "from .zoneinfo import runtime\n"
        "if False:\n    from zoneinfo import ZoneInfo\n"
        "raise AssertionError('the scan must never import me')\n",
        encoding="utf8",
    )
    assert stdlib_imports(module) == {"colorsys", "zoneinfo"}
    with pytest.raises(ValueError, match=r"zoneinfo .*speech.py"):
        check_runtime(tmp_path, {"colorsys"})
    assert check_runtime(tmp_path, {"zoneinfo", "colorsys"}) == 1


def test_relative_import_is_not_the_standard_library(tmp_path):
    mod = tmp_path / "frontend.py"
    mod.write_text("from .colorsys import convert\nfrom .. import time\n", encoding="utf8")
    assert not stdlib_imports(mod)
    assert check_runtime(tmp_path, set()) == 1


def test_frozen_scan_does_not_succeed_with_wrong_folder(tmp_path):
    with pytest.raises(ValueError, match="No external modules"):
        check_runtime(tmp_path, set())
