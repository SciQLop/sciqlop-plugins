from datetime import datetime, timezone
from importlib import import_module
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
    # simplify: SciQLop <=0.14 copies Speasy's inventory into its product tree once, when
    # speasy_provider loads, which is before this plugin adds its inventory. Rebuild the
    # whole `archive` node by hand. SciQLop 0.15 follows Speasy's inventory by itself and has no
    # `explore_nodes`: drop this once the plugin needs 0.15.
    import speasy as spz
    from SciQLopPlots import ProductsModel, ProductsModelNode
    speasy_provider = import_module("SciQLop.plugins.speasy_provider.speasy_provider")
    if not hasattr(speasy_provider, "explore_nodes") or ProductsModel.node(["speasy"]) is None:
        return
    node = ProductsModelNode("archive",
                             metadata={"description": speasy_provider.DATA_ARCHIVE_DESCRIPTIONS["archive"]},
                             icon="archive")
    speasy_provider.explore_nodes(spz.inventories.tree.archive, node, provider="Speasy")
    ProductsModel.instance().add_node(["speasy"], node)


def _find_central_area(main_window):
    """At load time welcome's area is not laid out yet, so addWidgetIntoDock(area=None)
    would open the dock in a new area above it; resolve the target ourselves."""
    biggest = getattr(main_window, "_find_biggest_area", lambda: None)()
    if biggest is not None:
        return biggest
    welcome = main_window.dock_manager.findDockWidget("Welcome")
    return welcome.dockAreaWidget() if welcome is not None else None


def _dock_area_of(widget):
    import PySide6QtAds as QtAds

    while widget is not None and not isinstance(widget, QtAds.CDockAreaWidget):
        widget = widget.parentWidget()
    return widget


def register_panel_menu(inspect):
    """The panel context-menu hook only exists in SciQLop versions newer than 0.13."""
    from SciQLop.user_api import plot
    from .flyby_commands import panel_menu_entries
    from .panel_link import under_mouse

    def entries(panel):
        time, species = under_mouse(panel)  # the menu opens where the user clicked
        return [(f"Inspect the fit at {datetime.fromtimestamp(time, tz=timezone.utc):%H:%M:%S}",
                 lambda: inspect(panel, time, species)), *panel_menu_entries(panel)]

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
        from .panel_link import PanelLink

        self._fit_inspector = FitInspector()
        self._panel_link = PanelLink(self._fit_inspector)
        self._main_window.addWidgetIntoDock(QtAds.DockWidgetArea.TopDockWidgetArea, self._fit_inspector,
                                            area=_find_central_area(self._main_window))
        self._dock = self._main_window.dock_manager.findDockWidget(self._fit_inspector.windowTitle())
        if self._dock is not None:
            self._dock.toggleView(False)
            self._dock.closed.connect(self._panel_link.detach)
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

    def _inspect(self, panel, time: float, species: "str | None"):
        self._panel_link.attach(panel._impl, time)
        self._fit_inspector.show_time(time, species)
        self._open_beside(panel._impl)
        self._raise_inspector()

    def _open_beside(self, panel_impl):
        """Next to the panel, so that both are in view; where the user put it when it is already open."""
        import PySide6QtAds as QtAds

        area = _dock_area_of(panel_impl)
        if area is not None and self._dock is not None and self._dock.isClosed():
            self._main_window.dock_manager.addDockWidget(QtAds.RightDockWidgetArea, self._dock, area)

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
        register_panel_menu(self._inspect)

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
