"""Only run as a script, in its own process: `python -I check_files.py`.

Reads one JSON path per line from stdin, and prints the problems of each file as one JSON line.
A file that crashes a library then only ends this process. Like lint.py, it can't import the plugin.
"""
from __future__ import annotations
import json
import os
import sys
from dataclasses import asdict
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def _sibling(name: str):
    spec = spec_from_file_location(f"_cdf_workbench_{name}", Path(__file__).with_name(f"{name}.py"))
    module = sys.modules[spec.name] = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lint, quality = _sibling("lint"), _sibling("quality")

# Gaps are normal in many products, the others never are.
_TIME_PROBLEMS = {"backwards": ("ERROR", "Time goes backwards"), "repeated": ("ERROR", "Some times are repeated"),
                  "missing": ("ERROR", "Some times are missing"), "gap": ("INFO", "Gaps in time")}


def _time_issues(path: str) -> list:
    import pycdfpp
    types = {pycdfpp.DataType.CDF_EPOCH, pycdfpp.DataType.CDF_EPOCH16, pycdfpp.DataType.CDF_TIME_TT2000}
    cdf = pycdfpp.load(path)
    return [issue for name, var in cdf.items() if var.type in types and not var.is_nrv
            for issue in _issues_of_times(name, pycdfpp.to_datetime64(var))]


def _issues_of_times(name: str, times) -> list:
    if len(times) < 2 or times.size != len(times):
        return []
    found = quality.analyze_times(times.reshape(-1)).problems
    return [lint.LintIssue(severity, message, "times", name, f"{len(found[problem])} of {len(times)} records")
            for problem, (severity, message) in _TIME_PROBLEMS.items() if problem in found]


def check(path: str) -> dict:
    try:
        times = _time_issues(path)
        report = lint.run_lint(path)
    except Exception as e:
        return {"issues": [], "istp_checked": False, "error": str(e) or type(e).__name__}
    issues = [*(report.issues if report else []), *times]
    return {"issues": [asdict(i) for i in issues], "istp_checked": report is not None, "error": ""}


def _main() -> None:
    """Libraries may print: only the results go to the real stdout."""
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    if hasattr(os, "nice"):
        os.nice(10)
    for line in sys.stdin:
        print(json.dumps(check(json.loads(line))), file=results, flush=True)


if __name__ == "__main__":
    _main()
