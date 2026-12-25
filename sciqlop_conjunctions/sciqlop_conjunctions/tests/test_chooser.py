"""Choosing one of SciQLop's catalogs, with the mouse or the keyboard."""
import pytest

pytest.importorskip("SciQLop")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from sciqlop_conjunctions.chooser import CatalogChooser, CatalogField

MINE = "Catalogs (cocat-rs)//My catalogues//CMEs"
EARTH = "Remote//amda//TimeTables//EARTH//"
PATHS = [f"{EARTH}FTE_c1", MINE, f"{EARTH}Cluster1_BS_crossings", f"{EARTH}Cluster1_magnetopause", "Remote//amda//MARS//BS_crossings"]


@pytest.fixture(scope="session")
def qapp_cls():
    from SciQLop.core.sciqlop_application import SciQLopApp
    return SciQLopApp


@pytest.fixture
def opened(qtbot):
    def _open(paths=PATHS, current=None):
        dialog = CatalogChooser(paths, title="Only during", verb="Choose", current=current)
        dialog.setAttribute(Qt.WA_DeleteOnClose, False)
        qtbot.addWidget(dialog)
        dialog.chosen_paths = []
        dialog.chosen.connect(dialog.chosen_paths.append)
        dialog.open()
        return dialog
    return _open


def shown(dialog):
    """{folder: names} of what the tree shows, folders open or not."""
    model = dialog.tree.model()
    folders = [model.index(i, 0) for i in range(model.rowCount())]
    return {f.data().rsplit("  ", 1)[0]: [model.index(i, 0, f).data() for i in range(model.rowCount(f))] for f in folders}


def accept_button(dialog):
    return next(b for b in dialog.findChildren(QDialogButtonBox)[0].buttons() if b.text() == "Choose")


def test_catalogs_are_grouped_by_folder_with_short_names(opened):
    assert shown(opened()) == {"My catalogues": ["CMEs"], "amda / MARS": ["BS_crossings"],
                               "amda / TimeTables / EARTH": ["Cluster1_BS_crossings", "Cluster1_magnetopause", "FTE_c1"]}


def test_a_whole_archive_has_room(opened):
    dialog = opened([f"Remote//amda//{i}//x" for i in range(40)])
    assert dialog.width() >= 600 and dialog.tree.height() > 15 * dialog.tree.sizeHintForRow(0)


def test_words_are_found_in_any_order_in_names_and_folders(qtbot, opened):
    dialog = opened()
    qtbot.keyClicks(dialog.search, "bs clus")
    assert shown(dialog) == {"amda / TimeTables / EARTH": ["Cluster1_BS_crossings"]}
    dialog.search.clear()
    qtbot.keyClicks(dialog.search, "MARS cross")
    assert shown(dialog) == {"amda / MARS": ["BS_crossings"]}
    assert dialog.count.text() == "1 of 5 catalogs"


def test_what_is_typed_is_not_a_pattern(qtbot, opened):
    dialog = opened([*PATHS, "Remote//amda//a (b"])
    qtbot.keyClicks(dialog.search, "(b")
    assert shown(dialog) == {"amda": ["a (b"]}


def test_the_keyboard_is_enough(qtbot, opened):
    dialog = opened()
    qtbot.keyClicks(dialog.search, "cluster1")
    qtbot.keyClick(dialog.search, Qt.Key_Down)
    qtbot.keyClick(dialog.search, Qt.Key_Return)
    assert dialog.chosen_paths == [f"{EARTH}Cluster1_magnetopause"] and not dialog.isVisible()


def test_a_double_click_chooses(qtbot, opened):
    dialog = opened()
    index = dialog.tree.model().index(0, 0, dialog.tree.model().index(0, 0))
    where = dialog.tree.visualRect(index).center()
    qtbot.mouseClick(dialog.tree.viewport(), Qt.LeftButton, pos=where)
    qtbot.mouseDClick(dialog.tree.viewport(), Qt.LeftButton, pos=where)
    assert dialog.chosen_paths == [MINE] and not dialog.isVisible()


def test_a_folder_is_not_a_choice(qtbot, opened):
    dialog = opened()
    assert not accept_button(dialog).isEnabled()
    folder = dialog.tree.model().index(1, 0)
    qtbot.mouseClick(dialog.tree.viewport(), Qt.LeftButton, pos=dialog.tree.visualRect(folder).center())
    assert not accept_button(dialog).isEnabled()
    qtbot.keyClick(dialog.search, Qt.Key_Return)
    assert dialog.chosen_paths == [] and dialog.isVisible()


def test_finding_nothing_is_said(qtbot, opened):
    dialog = opened()
    qtbot.keyClicks(dialog.search, "jupiter")
    assert shown(dialog) == {} and "No catalog" in dialog.count.text() and not accept_button(dialog).isEnabled()
    assert "no catalog" in opened([]).count.text().lower()


def test_the_current_catalog_is_selected_and_in_view(opened):
    dialog = opened(current=f"{EARTH}FTE_c1")
    assert dialog.path() == f"{EARTH}FTE_c1" and accept_button(dialog).isEnabled()
    assert not dialog.tree.visualRect(dialog.tree.currentIndex()).isEmpty()


def test_thousands_of_catalogs_open_and_filter_at_once(qtbot, opened):
    from time import thread_time
    before = thread_time()
    dialog = opened([f"Remote//amda//{i % 50}//{'long name ' * 12}{i}" for i in range(5000)])
    dialog.search.setText("long 4999")
    QApplication.processEvents()
    assert thread_time() - before < 2
    assert dialog.count.text() == "1 of 5000 catalogs" and dialog.width() < 1000


@pytest.fixture
def field(qtbot):
    f = CatalogField(lambda: PATHS, title="Only during", nothing="Any time")
    qtbot.addWidget(f)
    f.resize(260, f.sizeHint().height())
    f.show()
    return f


def test_the_field_shows_the_choice_and_forgets_it(qtbot, field):
    assert (field.path(), field.button.text(), field.clear.isVisible()) == (None, "Any time", False)
    qtbot.mouseClick(field.button, Qt.LeftButton)
    qtbot.keyClicks(field.chooser.search, "cmes")
    qtbot.keyClick(field.chooser.search, Qt.Key_Return)
    assert (field.path(), field.button.text(), field.clear.isVisible()) == (MINE, "CMEs", True)
    assert "My catalogues / CMEs" in field.button.toolTip()
    qtbot.mouseClick(field.clear, Qt.LeftButton)
    assert (field.path(), field.button.text(), field.clear.isVisible()) == (None, "Any time", False)


def test_cancelling_keeps_the_choice(qtbot, field):
    field.choose(MINE)
    qtbot.mouseClick(field.button, Qt.LeftButton)
    qtbot.keyClicks(field.chooser.search, "fte")
    qtbot.keyClick(field.chooser.search, Qt.Key_Escape)
    assert field.path() == MINE


def test_a_long_name_does_not_widen_the_field(field):
    before = field.minimumSizeHint().width(), field.width()
    field.choose("Remote//amda//" + "a & very long name " * 10)
    QApplication.processEvents()
    assert field.width() == before[1] and field.minimumSizeHint().width() < 260
    assert "…" in field.button.text() and "&&" in field.button.text()
