"""The MSA menu, with real Qt widgets."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from sciqlop_msa import menu
from sciqlop_msa.flybys import flybys


@pytest.fixture
def opened(monkeypatch):
    QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(menu, "create_quicklook", lambda name, flyby: calls.append((name, flyby)))
    monkeypatch.setattr(menu, "login_problem", lambda: None)
    return calls


@pytest.fixture
def problems(monkeypatch):
    shown = []
    monkeypatch.setattr(menu, "show_problem", lambda parent, text: shown.append(text))
    return shown


def _action(qmenu, text):
    for action in qmenu.actions():
        if action.text() == text:
            return action
        if action.menu() and (found := _action(action.menu(), text)):
            return found


def test_a_quicklook_opens_on_the_flyby_ticked_in_the_menu(opened):
    parent = QWidget()
    msa = menu.MsaMenu(parent)

    _action(msa, "Energy flux").trigger()
    _action(msa, "Mercury 3 (2023-06-19)").trigger()
    _action(msa, "Energy flux").trigger()

    assert [flyby.name for _, flyby in opened] == [flybys()[-1].name, "Mercury 3"]
    assert msa.flyby_menu.title() == "Flyby: Mercury 3 (2023-06-19)"


def test_a_quicklook_that_fails_says_why(monkeypatch, opened, problems):
    parent = QWidget()
    monkeypatch.setattr(menu, "create_quicklook",
                        lambda name, flyby: (_ for _ in ()).throw(ValueError("no such product")))

    _action(menu.MsaMenu(parent), "Energy flux").trigger()

    assert len(problems) == 1 and "no such product" in problems[0] and "Energy flux" in problems[0]


def test_the_login_is_asked_first_when_none_is_saved(opened, monkeypatch):
    parent, order = QWidget(), []
    monkeypatch.setattr(menu, "login_problem", lambda: "No login is saved")
    monkeypatch.setattr(menu, "create_quicklook", lambda *a: order.append("panel"))
    msa = menu.MsaMenu(parent)
    msa.ask_login = lambda: order.append("login")

    _action(msa, "Energy flux").trigger()

    assert order == ["login", "panel"]
