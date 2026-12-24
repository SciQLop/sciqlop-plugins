"""What the page of a file says before its global attributes."""
import numpy as np
import pycdfpp

from cdf_workbench.document import from_cdf
from cdf_workbench.file_facts import file_facts


def _cdf(times):
    cdf = pycdfpp.CDF()
    cdf.add_variable("Epoch", values=np.array(times, dtype="datetime64[ns]"),
                     data_type=pycdfpp.DataType.CDF_TIME_TT2000)
    cdf.add_variable("B", values=np.arange(float(len(times))))
    cdf["B"].add_attribute("VAR_TYPE", "data")
    cdf["B"].add_attribute("DEPEND_0", "Epoch")
    cdf["Epoch"].add_attribute("VAR_TYPE", "support_data")
    return cdf


def test_facts_of_a_saved_file(tmp_path):
    path = tmp_path / "b.cdf"
    pycdfpp.save(_cdf(["2020-01-01T00:00:00", "2020-01-01T12:00:00.250"]), str(path))

    facts = file_facts(from_cdf(pycdfpp.load(str(path))), str(path))

    assert facts["File"] == str(path)
    assert facts["Size"].endswith("kB")
    assert facts["Variables"] == "2 (1 data, 1 support_data)"
    assert facts["Time covered"] == "2020-01-01T00:00:00.000 to 2020-01-01T12:00:00.250"
    assert "row major" in facts["Storage"] and "no compression" in facts["Storage"]


def test_a_checksum_is_named_once():
    cdf = _cdf(["2020-01-01", "2020-01-02"])
    cdf.checksum = pycdfpp.Checksum.md5_checksum

    assert file_facts(from_cdf(cdf), "")["Storage"].endswith("md5 checksum")


def test_a_document_that_was_never_saved_has_no_size():
    facts = file_facts(from_cdf(_cdf(["2020-01-01", "2020-01-02"])), "")

    assert facts["File"] == "Not saved yet" and "Size" not in facts


def test_missing_times_do_not_stretch_the_time_covered():
    facts = file_facts(from_cdf(_cdf(["2020-01-01", "9999-12-31", "2020-01-02"])), "")

    assert facts.get("Time covered") == "2020-01-01T00:00:00.000 to 2020-01-02T00:00:00.000"


def test_a_file_without_times_says_nothing_about_them():
    cdf = pycdfpp.CDF()
    cdf.add_variable("B", values=np.arange(3.0))

    assert "Time covered" not in file_facts(from_cdf(cdf), "")


def test_too_many_times_are_not_read_when_the_file_opens(monkeypatch):
    from dataclasses import replace
    from cdf_workbench import file_facts as module
    monkeypatch.setattr(module, "READ_AT_ONCE_BYTES", 8)
    doc = from_cdf(_cdf(["2020-01-01", "2020-01-02"]))
    def refuse():
        raise AssertionError("read")
    doc = replace(doc, variables={**doc.variables, "Epoch": replace(doc["Epoch"], load_values=refuse)})

    assert file_facts(doc, "")["Time covered"] == "Select Epoch to read it (16 B)"
