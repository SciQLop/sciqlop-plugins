from datetime import datetime

from sciqlop_conjunctions.history import KEPT, History, Remembered
from sciqlop_conjunctions.model import Search


def remembered(partner="A", **kwargs):
    search = Search(name="search", reference="R", partners=(partner,), start="2024-01-01", stop="2024-02-01",
                    conditions=[{"id": "x.y", "limit": {"max": 3}, "params": {"wind_speed": 350.5}}])
    return Remembered(search=search, **kwargs)


def test_searches_come_back_after_a_restart_the_last_first(tmp_path):
    path = tmp_path / "new" / "searches.json"
    History(path).remember(remembered("A"))
    History(path).remember(remembered("B", measured_wind=True))
    assert History(path).all() == [remembered("B", measured_wind=True), remembered("A")]


def test_a_repeated_search_moves_up_and_old_ones_are_forgotten(tmp_path):
    history = History(tmp_path / "s.json")
    for i in range(KEPT + 5):
        history.remember(remembered(f"P{i}"))
    history.remember(remembered(f"P{KEPT}"))
    kept = [r.search.partners[0] for r in history.all()]
    assert len(kept) == len(set(kept)) == KEPT and kept[0] == f"P{KEPT}"


def test_a_damaged_file_loses_only_what_is_damaged(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("not json")
    assert History(path).all() == []
    History(path).remember(remembered())
    path.write_text(path.read_text().replace("[", '[{"search": 3}, ', 1))
    assert History(path).all() == [remembered()]


def test_a_place_that_cannot_be_written_does_not_stop_a_search(tmp_path):
    (tmp_path / "file").write_text("")
    history = History(tmp_path / "file" / "s.json")
    history.remember(remembered())
    assert history.all() == [remembered()]


def test_without_a_path_nothing_is_written():
    history = History()
    history.remember(remembered())
    assert history.all() == [remembered()]


def test_saved_catalogs_are_remembered_too(tmp_path):
    from sciqlop_conjunctions.history import SavedCatalogs
    path = tmp_path / "c.json"
    for name in ("P//a", "P//b", "P//a"):
        SavedCatalogs(path).remember(name)
    assert SavedCatalogs(path).all() == ["P//a", "P//b"]
