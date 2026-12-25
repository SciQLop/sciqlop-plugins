import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("SciQLop")

import sciqlop_conjunctions
from sciqlop_conjunctions.conditions import BUILTIN, RADIAL_ALIGNMENT
from sciqlop_conjunctions.model import Condition, Limit

PLUGIN, POINT = "sciqlop_conjunctions", "sciqlop_conjunctions.conditions"


@pytest.fixture(scope="session")
def qapp_cls():
    from SciQLop.core.sciqlop_application import SciQLopApp
    return SciQLopApp


@pytest.fixture
def api(qapp):
    from SciQLop.components.plugins.backend.loader.context import PluginContext
    from SciQLop.core import extensions
    yield sciqlop_conjunctions.activate(PluginContext(PLUGIN, "0.1.0", None, frozenset()))
    extensions._EXTENSION_POINTS.pop(POINT, None)
    extensions.get("sciqlop.docks").remove_owner(PLUGIN)


def in_a_thread(qtbot, function):
    """Runs it as a notebook cell would: off the GUI thread, while the GUI thread runs its event loop."""
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(function()), daemon=True)
    thread.start()
    qtbot.waitUntil(lambda: bool(outcome) or not thread.is_alive(), timeout=5000)
    return outcome[0]


def test_activate_contributes_the_four_conditions(api):
    from SciQLop.core import extensions
    assert extensions.get(POINT).contributed_by(PLUGIN) == sorted(c.id for c in BUILTIN)
    assert api.conditions() == list(BUILTIN)


def test_plugin_json_matches_the_code(api):
    from SciQLop.components.plugins.testing import assert_provides_matches
    assert_provides_matches(PLUGIN, str(Path(sciqlop_conjunctions.__file__).parent / "plugin.json"))


def test_the_api_is_handed_to_notebooks_unproxied(api, qtbot):
    from SciQLop.user_api.threading import main_thread_safe
    assert in_a_thread(qtbot, lambda: main_thread_safe(api)) is api


def test_the_panel_is_a_dock_built_anew_each_time(api, qtbot):
    from SciQLop.core import extensions
    dock = extensions.get("sciqlop.docks").get("sciqlop_conjunctions.panel")
    first, second = dock.build(), dock.build()
    for panel in (first, second):
        qtbot.addWidget(panel)
    assert first is not second and dock.placement == "center" and not dock.visible


def mine(label):
    return Condition(id="notebook.mine", label=label, description="", quantity="Angle", unit="deg",
                     default_limit=Limit(max=1), evaluate=RADIAL_ALIGNMENT.evaluate)


def test_register_condition_from_another_thread_and_twice(api, qtbot):
    in_a_thread(qtbot, lambda: api.register_condition(mine("first")))
    in_a_thread(qtbot, lambda: api.register_condition(mine("second")))
    assert [c.label for c in api.conditions() if c.id == "notebook.mine"] == ["second"]
    assert api.mine().id == "notebook.mine"


def test_core_modules_import_without_sciqlop_or_qt():
    code = ("import sys, sciqlop_conjunctions.engine, sciqlop_conjunctions.conditions\n"
            "print([m for m in sys.modules if m.split('.')[0] in ('SciQLop', 'PySide6', 'speasy')])")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                          cwd=Path(sciqlop_conjunctions.__file__).parents[1])
    assert done.stdout.strip() == "[]"
