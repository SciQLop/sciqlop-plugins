"""Finds when spacecraft are in a chosen configuration, and saves the intervals as a catalog."""


def activate(ctx):
    from SciQLop.core.docks import Dock
    from .api import ConjunctionsApi
    from .conditions import BUILTIN
    from .model import Condition
    point = ctx.extension_point("sciqlop_conjunctions.conditions", Condition,
                                doc="Conditions a conjunction search can use: a number against time, and a limit.")
    for condition in BUILTIN:
        ctx.contribute(point.id, condition)
    api = ConjunctionsApi(point)
    ctx.contribute("sciqlop.docks", Dock(id="sciqlop_conjunctions.panel", title="Conjunctions",
                                         build=lambda: _panel(api), visible=False, toolbar=True))
    return api


def _panel(api):
    from SciQLop.components.storage import user_data_dir
    from .history import History, SavedCatalogs
    from .panel import ConjunctionsPanel
    folder = user_data_dir("sciqlop_conjunctions")
    return ConjunctionsPanel(api, History(folder / "searches.json"), SavedCatalogs(folder / "catalogs.json"))
