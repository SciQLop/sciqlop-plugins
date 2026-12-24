"""Checking all the files of a folder: which files, in which processes, and what they have in common."""
import csv
import os
import sys

import numpy as np
import pycdfpp
import pytest

from cdf_workbench.export import write_folder_problems
from cdf_workbench.folder_check import FileResult, FolderChecker, cdf_files, group_problems
from cdf_workbench.lint import LintIssue

DAY = np.datetime64("2020-01-01T00:00:00", "ns")


def write_cdf(path, seconds=(0, 1, 2, 3)):
    cdf = pycdfpp.CDF()
    cdf.add_variable("Epoch", DAY + np.array(seconds) * np.timedelta64(10**9, "ns"),
                     attributes={"VAR_TYPE": "support_data"})
    cdf.add_variable("B", np.ones(len(seconds)), attributes={"VAR_TYPE": "data", "DISPLAY_TYPE": "nonsense"})
    pycdfpp.save(cdf, str(path))
    return str(path)


def test_only_cdf_files_are_listed(tmp_path):
    (tmp_path / "sub").mkdir()
    for name in ("b.cdf", "a.CDF", "notes.txt", ".half_written.cdf", "sub/c.cdf"):
        (tmp_path / name).write_bytes(b"1234")
    (tmp_path / "folder.cdf").mkdir()
    assert [f.name for f in cdf_files(str(tmp_path), subfolders=False)] == ["a.CDF", "b.cdf"]
    below = cdf_files(str(tmp_path), subfolders=True)
    assert [f.name for f in below] == ["a.CDF", "b.cdf", os.path.join("sub", "c.cdf")]
    assert below[0].size == 4 and below[2].path == str(tmp_path / "sub" / "c.cdf")


def test_listing_stops_when_nobody_waits_for_it(tmp_path):
    write_cdf(tmp_path / "a.cdf")
    assert cdf_files(str(tmp_path), subfolders=True, cancelled=lambda: True) == []


def run(qtbot, checker, paths):
    results = {}
    checker.checked.connect(lambda path, result: results.__setitem__(path, result))
    with qtbot.waitSignal(checker.finished, timeout=30000):
        checker.start(paths)
    return results


def test_files_are_checked_in_other_processes(qtbot, tmp_path):
    good, late = write_cdf(tmp_path / "good.cdf"), write_cdf(tmp_path / "à late\n.cdf", (0, 1, 2, 9, 8, 8))
    broken = tmp_path / "broken.cdf"
    broken.write_bytes(b"not a CDF")
    results = run(qtbot, FolderChecker(), [good, late, str(broken), str(tmp_path / "gone.cdf")])
    assert len(results) == 4
    assert not results[good].error and not [i for i in results[good].issues if i.rule == "times"]
    times = {i.message: (i.severity, i.target, i.description) for i in results[late].issues if i.rule == "times"}
    assert times["Time goes backwards"] == ("ERROR", "Epoch", "1 of 6 records")
    assert times["Some times are repeated"][0] == "ERROR" and times["Gaps in time"][0] == "INFO"
    assert results[str(broken)].error and results[str(tmp_path / "gone.cdf")].error


def test_istp_problems_are_found(qtbot, tmp_path):
    pytest.importorskip("astralint")
    path = write_cdf(tmp_path / "a.cdf")
    result = run(qtbot, FolderChecker(), [path])[path]
    assert result.istp_checked and any("nonsense" in i.message for i in result.issues)


FAKE = """
import json, os, sys, time
for line in sys.stdin:
    path = json.loads(line)
    if "crash" in path: os.abort()
    if "slow" in path: time.sleep(60)
    print("noise from a library"); print(3)
    print(json.dumps({"issues": [], "istp_checked": True, "error": ""}), flush=True)
"""


@pytest.fixture
def fake(tmp_path):
    script = tmp_path / "fake.py"
    script.write_text(FAKE)
    return str(script)


def test_a_file_that_crashes_its_reader_does_not_stop_the_others(qtbot, fake):
    paths = ["a", "crash1", "b", "crash2", "c", "d"]
    results = run(qtbot, FolderChecker(script=fake, workers=2), paths)
    assert {p for p, r in results.items() if r.error} == {"crash1", "crash2"} and len(results) == 6


def test_a_program_that_does_not_start_is_reported(qtbot, fake):
    results = run(qtbot, FolderChecker(script=fake, program="/no/such/python"), ["a", "b"])
    assert all(r.error for r in results.values()) and len(results) == 2


def test_stop_ends_the_processes_and_gives_no_more_results(qtbot, fake):
    checker = FolderChecker(script=fake, workers=2)
    seen = []
    checker.checked.connect(lambda path, _: seen.append(path))
    checker.start(["slow1", "slow2", "a", "b"])
    qtbot.wait(300)
    assert checker.is_running
    checker.stop()
    assert not checker.is_running and not checker.processes()
    qtbot.wait(200)
    assert seen == []


def issue(message="No UNITS", variable="B", severity="ERROR"):
    return LintIssue(severity, message, "ISTP-1", variable)


def test_the_same_problem_in_many_files_is_one_line():
    results = {"/a": FileResult((issue(), issue("rare", severity="INFO"))), "/b": FileResult((issue(), issue())),
               "/c": FileResult((issue("other", severity="WARNING"),))}
    groups = group_problems(results)
    assert [(g.issue.message, g.files) for g in groups] == [("No UNITS", ("/a", "/b")), ("other", ("/c",)), ("rare", ("/a",))]


def test_a_file_that_cannot_be_read_is_a_problem_too():
    groups = group_problems({"/a": FileResult(error="Failed to parse"), "/b": FileResult()})
    assert [(g.issue.severity, g.issue.message, g.files) for g in groups] == [("ERROR", "Failed to parse", ("/a",))]


def test_every_checked_file_is_in_the_csv(tmp_path):
    path = tmp_path / "out.csv"
    write_folder_problems(str(path), {"a.cdf": FileResult((issue("=1+1"),)), "b.cdf": FileResult(),
                                      "=c.cdf": FileResult(error="crashed")})
    rows = list(csv.reader(path.open(encoding="utf-8")))
    assert rows[0] == ["file", "severity", "variable", "problem", "rule", "about"]
    assert rows[1][:5] == ["a.cdf", "ERROR", "B", "'=1+1", "ISTP-1"]
    assert rows[2][:4] == ["b.cdf", "", "", "no problem found"]
    assert rows[3][:4] == ["'=c.cdf", "ERROR", "", "crashed"]
