"""AstraLint ISTP conformance checking — pure module, no Qt dependency.

Also run as a script by the workbench: `python -I lint.py <path | ->` lints a file, or CDF bytes
from stdin, and prints the report as JSON. It imports nothing from the plugin, so it works even
though SciQLop loads plugins by file path. Keep it that way.
"""
from __future__ import annotations
import json
import sys
from dataclasses import asdict, dataclass, field, replace
from typing import Iterator, Optional


@dataclass(frozen=True)
class LintIssue:
    severity: str  # ERROR, WARNING, INFO
    message: str
    rule: str
    target: str  # variable name or "" for file-level
    description: str = ""  # what the rule asks for
    url: str = ""  # the page about it


@dataclass
class LintReport:
    issues: list[LintIssue] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "WARNING")

    def issues_for_variable(self, var_name: str) -> list[LintIssue]:
        return [i for i in self.issues if i.target == var_name]

    def file_level_issues(self) -> list[LintIssue]:
        return [i for i in self.issues if not i.target]


def run_lint(source: str | bytes) -> LintReport | None:
    """Run AstraLint ISTP suite on a CDF file. Returns None if astralint is unavailable."""
    try:
        from astralint.codecs import CdfCodec
        from astralint.astralint import get_suite
    except ImportError:
        return None

    file_model = CdfCodec.load(source)
    if file_model is None:
        return None

    suite = get_suite("ISTP")
    if suite is None:
        return None

    var_names = set(file_model.variables.keys())
    try:
        issues = list(_issues(suite.run(file_model), "", var_names))
    except Exception:
        issues = [issue for rule in suite.rules for issue in _issues_of_rule(suite, rule, file_model, var_names)]
    rules = {rule.reference: rule for rule in suite.rules}
    return LintReport([_explained(issue, rules.get(issue.rule)) for issue in issues])


def _explained(issue: LintIssue, rule) -> LintIssue:
    return issue if rule is None else replace(issue, description=rule.description or "", url=str(rule.url or ""))


def _issues_of_rule(suite, rule, file_model, var_names: set[str]) -> list[LintIssue]:
    """A rule that crashes on an unusual file must not hide what the others found."""
    try:
        return list(_issues(suite.run(file_model, select=[rule.reference]), "", var_names))
    except Exception as e:
        return [LintIssue("INFO", f"This rule could not be checked: {e}"[:300], rule.reference, "")]


def _issues(result, rule: str, var_names: set[str]) -> Iterator[LintIssue]:
    if hasattr(result, "results"):
        for child in result.results:
            yield from _issues(child, result.rule_reference or rule, var_names)
    elif not result.valid:
        yield LintIssue(result.severity.value, result.message, result.reference or rule, _variable_of(result.target, var_names))


def _variable_of(target: str, var_names: set[str]) -> str:
    """AstraLint names a variable, or one of its attributes as "variable/attribute"."""
    return next((name for name in (target, target.rpartition("/")[0]) if name in var_names), "")


def report_to_json(report: Optional[LintReport]) -> str:
    return json.dumps(None if report is None else [asdict(i) for i in report.issues])


def report_from_json(text: str) -> Optional[LintReport]:
    issues = json.loads(text)
    return None if issues is None else LintReport([LintIssue(**i) for i in issues])


def _main(argv: list[str]) -> None:
    source = sys.stdin.buffer.read() if argv[1] == "-" else argv[1]
    print(report_to_json(run_lint(source)))


if __name__ == "__main__":
    _main(sys.argv)
