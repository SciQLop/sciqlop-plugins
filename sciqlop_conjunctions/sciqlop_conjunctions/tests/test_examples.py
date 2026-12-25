from datetime import datetime, timezone

import pytest

from sciqlop_conjunctions.builtin import BUILTIN
from sciqlop_conjunctions.cme import SAME_CME
from sciqlop_conjunctions.examples import examples

NOW = datetime(2026, 12, 24, tzinfo=timezone.utc)


def test_examples_only_ask_for_what_exists():
    known = {c.id for c in BUILTIN}
    assert len(examples(NOW)) >= 3
    for example in examples(NOW):
        assert {use.id for use in example.search.conditions} <= known and example.search.start < example.search.stop


def test_an_example_about_the_future_starts_today():
    assert any(e.search.start == NOW and e.search.stop > NOW for e in examples(NOW))
    late = datetime(2026, 12, 24, 17, 31, tzinfo=timezone.utc)
    assert [e.search for e in examples(late)] == [e.search for e in examples(NOW)]


@pytest.mark.live
@pytest.mark.parametrize("which", [i for i, e in enumerate(examples(NOW)) if e.search.conditions[0].id != SAME_CME.id])  # needs CoCat
def test_every_example_finds_something(which):
    from sciqlop_conjunctions.api import ConjunctionsApi
    from .test_api import Conditions
    c = ConjunctionsApi(Conditions(*BUILTIN))
    result = c.find(examples(datetime.now(timezone.utc))[which].search)
    assert result.events and result.warnings == ()
