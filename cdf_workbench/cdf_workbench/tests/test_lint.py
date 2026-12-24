"""Lint runs lint.py as its own process: it must not need the plugin to be importable
(SciQLop loads plugins by file path, and Python 3.14's forkserver child couldn't import it)."""
import subprocess
import sys

import numpy as np
import pycdfpp
import pytest

from cdf_workbench import lint
from cdf_workbench.lint import LintIssue, LintReport, report_from_json, report_to_json


def test_report_json_round_trip():
    report = LintReport([LintIssue("ERROR", "missing FILLVAL", "ISTP-1", "B"), LintIssue("INFO", "x", "r", "")])
    assert report_from_json(report_to_json(report)) == report
    assert report_from_json(report_to_json(None)) is None


@pytest.fixture
def cdf_path(tmp_path):
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))
    path = tmp_path / "f.cdf"
    pycdfpp.save(cdf, str(path))
    return path


@pytest.mark.parametrize("from_stdin", [False, True])
def test_lint_child_runs_without_the_plugin_on_sys_path(cdf_path, tmp_path, from_stdin):
    args = [sys.executable, "-I", lint.__file__, "-" if from_stdin else str(cdf_path)]
    result = subprocess.run(args, input=cdf_path.read_bytes() if from_stdin else None,
                            capture_output=True, cwd=tmp_path, timeout=60)
    assert result.returncode == 0, result.stderr.decode()[-1000:]
    report_from_json(result.stdout.decode())


@pytest.fixture
def istp_report(tmp_path):
    pytest.importorskip("astralint")
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3), attributes={"DISPLAY_TYPE": "nonsense", "VAR_TYPE": "data"})
    path = tmp_path / "f.cdf"
    pycdfpp.save(cdf, str(path))
    return lint.run_lint(str(path))


def test_a_problem_of_an_attribute_belongs_to_its_variable(istp_report):
    messages = [issue.message for issue in istp_report.issues_for_variable("B")]
    assert any("nonsense" in message for message in messages)


def test_every_problem_names_its_rule(istp_report):
    assert istp_report.issues and all(issue.rule.startswith("ISTP-") for issue in istp_report.issues)


def test_a_rule_that_crashes_does_not_hide_the_others(tmp_path, monkeypatch):
    """AstraLint 0.10 on a Van Allen Probes file whose Source_name has no value."""
    pytest.importorskip("astralint")
    from astralint.astralint import get_suite
    path = tmp_path / "f.cdf"
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.ones(3))
    pycdfpp.save(cdf, str(path))
    rule = next(r for r in get_suite("ISTP").rules if r.reference == "ISTP-GA-021")
    original = type(rule).check

    def check(self, file):
        if self.reference == rule.reference:
            raise ValueError("bad pattern")
        return original(self, file)
    monkeypatch.setattr(type(rule), "check", check)

    report = lint.run_lint(str(path))

    unchecked = [i for i in report.issues if i.rule == "ISTP-GA-021"]
    assert [(i.severity, i.target) for i in unchecked] == [("INFO", "")] and "bad pattern" in unchecked[0].message
    assert report.error_count > 0


def test_a_problem_explains_its_rule(istp_report):
    assert all(issue.description and issue.url.startswith("https://") for issue in istp_report.issues)
