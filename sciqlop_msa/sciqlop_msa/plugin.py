from pathlib import Path
import logging
import shutil

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QToolButton

from .menu import MsaMenu
from .moments_vp import register_moments_vps

log = logging.getLogger(__name__)


def speasy_archive_dir() -> Path:
    from speasy.data_providers.generic_archive import user_inventory_dir
    return Path(user_inventory_dir())


def install_inventory():
    source = Path(__file__).parent / "inventory.yaml"
    dest = speasy_archive_dir() / "msa_bepi.yaml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)


def rebuild_speasy_inventory():
    from speasy.core.dataprovider import PROVIDERS
    if "archive" not in PROVIDERS:
        log.warning("Speasy's archive provider is disabled, MSA products will not be listed")
        return
    try:
        PROVIDERS["archive"].update_inventory()
        republish_archive_tree()
    except Exception:
        log.exception("Failed to publish the MSA products")


def republish_archive_tree():
    # simplify: SciQLop <=0.13 copies Speasy's inventory into its product tree once, when
    # speasy_provider loads, which is before this plugin adds its inventory. Rebuild the
    # whole `archive` node by hand; drop this once SciQLop refreshes the tree itself.
    import speasy as spz
    from SciQLopPlots import ProductsModel, ProductsModelNode
    from SciQLop.plugins.speasy_provider.speasy_provider import explore_nodes, DATA_ARCHIVE_DESCRIPTIONS

    if ProductsModel.node(["speasy"]) is None:
        return
    node = ProductsModelNode("archive", metadata={"description": DATA_ARCHIVE_DESCRIPTIONS["archive"]},
                             icon="archive")
    explore_nodes(spz.inventories.tree.archive, node, provider="Speasy")
    ProductsModel.instance().add_node(["speasy"], node)


def _find_central_area(main_window):
    """At load time welcome's area is not laid out yet, so addWidgetIntoDock(area=None)
    would open the dock in a new area above it; resolve the target ourselves."""
    biggest = getattr(main_window, "_find_biggest_area", lambda: None)()
    if biggest is not None:
        return biggest
    welcome = main_window.dock_manager.findDockWidget("Welcome")
    return welcome.dockAreaWidget() if welcome is not None else None


def register_panel_menu(inspect_time):
    """The panel context-menu hook only exists in SciQLop versions newer than 0.13."""
    from SciQLop.user_api import plot
    from .flyby_commands import panel_menu_entries

    def entries(panel):
        return [("Inspect the fit at the middle of the panel", lambda: inspect_time(panel.time_range.center())),
                *panel_menu_entries(panel)]

    if hasattr(plot, "register_panel_menu"):
        plot.register_panel_menu("MSA", entries)


class MSAPlugin(QObject):
    def __init__(self, main_window):
        super().__init__(main_window)
        self._main_window = main_window
        self._menu = MsaMenu(main_window)
        self._setup_fit_inspector()
        self._setup_login()
        self._setup_flyby_navigation()
        self._show_menu()

    def _show_menu(self):
        self._menu_button = QToolButton(self._main_window)
        self._menu_button.setText("MSA")
        self._menu_button.setMenu(self._menu)
        self._menu_button.setPopupMode(QToolButton.InstantPopup)
        self._main_window.toolBar.addWidget(self._menu_button)
        # The toolbar can be hidden; the tools menu is always reachable.
        self._main_window.toolsMenu.addMenu(self._menu)

    def _setup_fit_inspector(self):
        import PySide6QtAds as QtAds
        from .fit_inspector import FitInspector

        self._fit_inspector = FitInspector()
        self._main_window.addWidgetIntoDock(QtAds.DockWidgetArea.TopDockWidgetArea, self._fit_inspector,
                                            area=_find_central_area(self._main_window))
        self._dock = self._main_window.dock_manager.findDockWidget(self._fit_inspector.windowTitle())
        if self._dock is not None:
            self._dock.toggleView(False)
        self._menu.addSeparator()
        self._menu.addAction("Fit inspector", self._open_inspector)
        self._menu.addAction("How the moments are computed", self._open_method)

    def _raise_inspector(self):
        # The dock keeps the inspector tabbed with welcome; show() on the widget would not.
        if self._dock is None:
            self._fit_inspector.show()
            return
        self._dock.toggleView(True)
        self._dock.setAsCurrentTab()

    def _open_inspector(self):
        self._fit_inspector.show_inspector_tab()
        self._raise_inspector()

    def _open_method(self):
        self._fit_inspector.show_method_tab()
        self._raise_inspector()

    def _inspect_time(self, time: float):
        self._fit_inspector.show_time(time)
        self._raise_inspector()

    def _setup_flyby_navigation(self):
        from SciQLop.core.sciqlop_application import sciqlop_app
        from .flyby_catalog import make_flyby_catalog_provider
        from .flyby_commands import register_flyby_commands

        try:
            self._flyby_catalog = make_flyby_catalog_provider()
        except Exception:
            log.exception("Failed to register the MSA flyby catalog")
        try:
            register_flyby_commands(sciqlop_app().command_registry)
        except Exception:
            log.exception("Failed to register the MSA flyby commands")
        register_panel_menu(self._inspect_time)

    def _setup_login(self):
        try:
            from .credentials_ui import CredentialsDialog
        except ImportError:
            log.exception("This SciQLop cannot show the MSA login form; write ~/.netrc by hand")
            return
        self._menu.addSeparator()
        self._menu.ask_login = lambda: CredentialsDialog(self._main_window).exec()
        self._menu.addAction("Data server login…", self._menu.ask_login)

    async def close(self):
        pass


def load(main_window):
    install_inventory()
    rebuild_speasy_inventory()
    register_moments_vps()
    return MSAPlugin(main_window)
