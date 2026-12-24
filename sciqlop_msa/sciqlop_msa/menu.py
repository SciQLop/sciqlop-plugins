"""The MSA menu, shown both in the toolbar and in Tools."""
import logging
from functools import partial

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QMessageBox

from .credentials import login_problem
from .flybys import flybys
from .quicklooks import MENU, create_quicklook

log = logging.getLogger(__name__)


def show_problem(parent, text: str) -> None:
    QMessageBox.warning(parent, "MSA", text)


class MsaMenu(QMenu):
    def __init__(self, parent):
        super().__init__("MSA BepiColombo", parent)
        self.ask_login = lambda: None  # set by the plugin when this SciQLop can show the form
        self._flyby = flybys()[-1]
        self.flyby_menu = QMenu(self)
        self._add_flybys()
        self.addSeparator()
        for group, names in MENU.items():
            self._add_quicklooks(group, names)

    def _add_flybys(self) -> None:
        choices = QActionGroup(self.flyby_menu)
        for flyby in reversed(flybys()):
            action = self.flyby_menu.addAction(flyby.label, partial(self._choose_flyby, flyby))
            action.setCheckable(True)
            action.setChecked(flyby is self._flyby)
            choices.addAction(action)
        self._choose_flyby(self._flyby)
        self.addMenu(self.flyby_menu)

    def _choose_flyby(self, flyby) -> None:
        self._flyby = flyby
        self.flyby_menu.setTitle(f"Flyby: {flyby.label}")

    def _add_quicklooks(self, group: str, names: tuple) -> None:
        submenu = QMenu(group, self)
        for name in names:
            short = name.removeprefix(f"{group}: ")
            submenu.addAction(short[0].upper() + short[1:], partial(self._open, name))
        self.addMenu(submenu)

    def _open(self, name: str) -> None:
        if login_problem():
            self.ask_login()  # then open anyway: Speasy may have the data in its cache
        try:
            create_quicklook(name, self._flyby)
        except Exception as e:
            log.exception("Failed to open the MSA quick-look '%s'", name)
            show_problem(self.parentWidget(), f"“{name}” could not be opened.\n\n{e}")
