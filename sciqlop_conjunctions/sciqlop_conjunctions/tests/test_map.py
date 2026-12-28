from itertools import combinations

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor

from sciqlop_conjunctions.map import MapView
from sciqlop_conjunctions.places import Place, Wind, earth

WHEN = 1.7e9


@pytest.fixture
def view(qtbot):
    v = MapView()
    qtbot.addWidget(v)
    v.resize(300, 300)
    return v


def near_earth(body, distance, away=0.0, when=WHEN):
    return Place(body, when, earth(WHEN).longitude + away, 0.0, distance)


def show(view, *places, wind=None):
    view.show_places(list(places), wind or Wind({p.body: 400.0 for p in places}, "searched"), {p.body: QColor("red") for p in places})


def test_the_earth_is_at_the_bottom_and_longitudes_turn_counterclockwise(view):
    show(view, near_earth("JUICE", 1.0), near_earth("Solar Orbiter", 0.5, away=90))
    sun, here, there = view.point(0, 0), view.position("JUICE"), view.position("Solar Orbiter")
    assert here.y() > sun.y() and here.x() == pytest.approx(sun.x(), abs=0.5)
    assert there.x() > sun.x() and there.y() == pytest.approx(sun.y(), abs=0.5)
    assert (here.y() - sun.y()) == pytest.approx(2 * (there.x() - sun.x()), rel=0.01)


@pytest.mark.parametrize("distance", [0.05, 0.3, 1.0, 5.4, 120.0])
def test_everything_fits_at_any_distance(view, distance):
    show(view, near_earth("A", distance, 45), near_earth("B", distance / 2, 200))
    for body in "AB":
        assert view.rect().contains(view.position(body).toPoint())


def test_labels_of_neighbours_do_not_overlap(view):
    show(view, near_earth("Parker Solar Probe", 0.98, 1), near_earth("Solar Orbiter", 1.0, 0.5), near_earth("Stereo-A", 0.97, 2))
    view.grab()
    labels = view.labels()
    assert len(labels) == 4
    assert not any(a.intersects(b) for a, b in combinations(labels.values(), 2))


def test_a_partner_seen_later_says_so(view):
    show(view, near_earth("R", 0.1), near_earth("A", 1.0, when=WHEN + 4.5 * 86400))
    assert "4.5 d later" in view.text_of("A") and "later" not in view.text_of("R")
    show(view, near_earth("R", 1.0), near_earth("A", 0.5, when=WHEN - 7200 * 2))
    assert "4.0 h earlier" in view.text_of("A")


def test_the_map_can_be_read_without_seeing_it(view):
    show(view, near_earth("R", 0.1), near_earth("A", 0.98, 10))
    text = view.accessibleDescription()
    assert "R: 0.1 AU" in text and "A: 0.98 AU" in text


def test_without_places_it_says_so(view):
    show(view)
    view.grab()
    assert "not known" in view.accessibleDescription()


def test_names_do_not_cover_the_distances_of_the_rings(view):
    top = near_earth("Solar Orbiter", 0.55, 180)
    show(view, top, near_earth("Parker Solar Probe", 0.1, 150))
    rings = view.ring_labels()
    assert set(rings) == {"0.5 AU", "1 AU"}
    assert not any(name.intersects(ring) for name in view.labels().values() for ring in rings.values())


@pytest.mark.parametrize("away", range(0, 360, 30))
def test_names_do_not_cover_the_dots(view, away):
    show(view, near_earth("JUICE", 1.0, away), near_earth("Parker Solar Probe", 0.7, away, when=WHEN - 29 * 3600))
    for name in view.labels().values():
        assert not any(name.contains(view.position(body)) for body in ("JUICE", "Parker Solar Probe", "Earth"))
        assert view.rect().contains(name.toRect())


def test_the_caption_says_which_speeds_and_where_they_come_from(view):
    a, b, c = near_earth("A", 1.0), near_earth("B", 0.5), near_earth("C", 0.7)
    show(view, a, b)
    assert view.caption() == "Field lines at 400 km/s (searched)"
    show(view, a, b, wind=Wind({"A": 600.0, "B": 300.0}, "measured"))
    assert view.caption() == "Field lines at 300 and 600 km/s (measured)"
    show(view, a, b, c, wind=Wind({"A": 600.0, "B": 300.0, "C": 450.0}, "measured"))
    assert view.caption() == "Field lines at 300 to 600 km/s (measured)"


def test_field_lines_wound_too_many_times_are_not_drawn(view):
    show(view, near_earth("Voyager_1", 165.0), near_earth("A", 1.0))
    view.grab()
    assert not view.shows_field_lines() and "not drawn" in view.caption()
    show(view, near_earth("A", 5.4))
    assert view.shows_field_lines()


@pytest.mark.parametrize("count", [3, 5, 8])
def test_names_of_a_crowd_stay_above_the_caption(view, count):
    show(view, *(near_earth(f"Spacecraft {i}", 1.0 - i / 200, i / 4) for i in range(count)))
    labels = view.labels().values()
    assert not any(a.intersects(b) for a, b in combinations(labels, 2))
    assert all(0 <= r.top() and r.bottom() <= view.caption_rect().top() for r in labels)


def test_a_spacecraft_far_from_the_equator_says_its_latitude(view):
    high, low = Place("ULYSSES", WHEN, 0.0, 79.6, 2.0), Place("A", WHEN, 90.0, -12.2, 0.5)
    show(view, high, low, near_earth("R", 1.0))
    assert view.text_of("ULYSSES") == "ULYSSES, 80° north" and view.text_of("A") == "A, 12° south" and view.text_of("R") == "R"
    assert "80° north" in view.accessibleDescription()


@pytest.mark.parametrize("away", range(0, 360, 15))
@pytest.mark.parametrize("distance", [0.05, 0.08, 0.2])
def test_names_do_not_cover_the_sun(view, away, distance):
    show(view, near_earth("Parker Solar Probe", distance, away), near_earth("Solar Orbiter", 0.9, away))
    sun = view.point(0, 0)
    assert not any(name.contains(sun) for name in view.labels().values())


def at_l1(body, away=0.0):
    return near_earth(body, earth(WHEN).distance - 0.01, away)


def is_beside(view, body):
    name, dot = view.labels()[body], view.position(body)
    return abs(name.center().y() - dot.y()) < 1 and min(abs(name.left() - dot.x()), abs(name.right() - dot.x())) < 20


def test_the_earth_and_a_spacecraft_at_l1_are_named_on_each_side(view):
    show(view, at_l1("Aditya-L1"), near_earth("Solar Orbiter", 0.75, 8))
    assert all(is_beside(view, body) for body in ("Aditya-L1", "Solar Orbiter", "Earth"))
    assert view.links() == {}


@pytest.mark.parametrize("bodies", [("Aditya-L1",), ("Aditya-L1", "Earth"), ("Earth", "Aditya-L1")])
def test_the_earth_is_seen_around_a_spacecraft_at_l1_and_does_not_hide_it(view, bodies):
    earth_there = earth(WHEN)
    shown = [earth_there if body == "Earth" else at_l1(body) for body in bodies]
    colors = {"Earth": QColor("blue"), "Aditya-L1": QColor("red")}
    view.show_places(shown, Wind(dict.fromkeys(bodies, 400.0), "searched"), colors)
    image, at = view.grab().toImage(), view.position("Aditya-L1").toPoint()
    ratio = image.devicePixelRatio()
    assert image.pixelColor(at * ratio) == QColor("red")
    assert image.pixelColor((at + QPoint(0, 7)) * ratio).blue() > 200 > image.pixelColor((at + QPoint(0, 7)) * ratio).red()


def test_names_away_from_their_dot_are_linked_to_it(view):
    crowd = [f"Spacecraft {i}" for i in range(6)]
    show(view, *(at_l1(body) for body in crowd))
    links = view.links()
    assert links and set(links) == {body for body in (*crowd, "Earth") if not is_beside(view, body)}
    for body, link in links.items():
        assert link.p1() == view.position(body)
        assert view.labels()[body].adjusted(-1, -1, 1, 1).contains(link.p2())
