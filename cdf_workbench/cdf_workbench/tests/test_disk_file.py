"""Pipelines regenerate files while they are open in the workbench."""
import os

import numpy as np
import pycdfpp
import pytest

from cdf_workbench import disk_file, loader
from cdf_workbench.disk_file import FileChanged
from cdf_workbench.document import DocumentSession, to_cdf
from cdf_workbench.loader import open_document


def write(path, value: float, records: int = 5000):
    """As cp or a pipeline does: same file, emptied then written again."""
    cdf = pycdfpp.CDF()
    for name in ("B", "V"):
        cdf.add_variable(name, values=np.full((records, 3), value))
    with open(path, "wb") as f:
        f.write(bytes(pycdfpp.save(cdf)))


@pytest.fixture
def path(tmp_path):
    path = str(tmp_path / "f.cdf")
    write(path, 1.0)
    return path


def session_of(path):
    document, signature = open_document(path)
    return DocumentSession(document, source=path, signature=signature)


def test_a_file_rewritten_shorter_still_shows_what_was_opened(path):
    """Reading the missing end of a mapped file killed SciQLop (SIGBUS)."""
    document, _ = open_document(path)
    write(path, 2.0, records=10)
    assert document["V"].values.shape == (5000, 3) and document["V"].values[0, 0] == 1.0


def test_a_big_file_that_changed_is_not_read(path, monkeypatch):
    monkeypatch.setattr(loader, "READ_AT_ONCE_BYTES", 0)
    document, _ = open_document(path)
    assert document["B"].values[0, 0] == 1.0
    write(path, 2.0, records=10)
    with pytest.raises(FileChanged, match="changed on disk"):
        document["V"].values
    assert document["B"].values[0, 0] == 1.0  # already read


def test_the_session_knows_when_its_file_changed(path):
    session = session_of(path)
    assert session.disk_state == "same"
    write(path, 2.0, records=10)
    assert session.disk_state == "changed"
    os.remove(path)
    assert session.disk_state == "deleted"


def test_saving_is_not_a_change_made_by_someone_else(path):
    session = session_of(path)
    session.apply(lambda d: type(d)(d.attributes, {"B": d["B"]}, d.properties))
    session.save()
    assert session.disk_state == "same"


def test_url_and_unsaved_documents_have_no_file_to_watch():
    from cdf_workbench.document import from_cdf
    assert DocumentSession(from_cdf(pycdfpp.CDF()), source="https://example.org/f.cdf").disk_state == "same"
    assert DocumentSession(from_cdf(pycdfpp.CDF())).disk_state == "same"


def test_reloading_forgets_edits(path):
    session = session_of(path)
    session.apply(lambda d: type(d)(d.attributes, {"B": d["B"]}, d.properties))
    write(path, 2.0, records=10)
    session.reload(*open_document(path))
    assert session.document["V"].values[0, 0] == 2.0
    assert not session.is_modified and not session.can_undo and session.disk_state == "same"


def test_a_failed_save_leaves_the_file_as_it_was(path, monkeypatch):
    before = open(path, "rb").read()

    def full_disk(cdf, target):
        open(target, "wb").write(b"half")
        raise OSError("No space left on device")
    monkeypatch.setattr(disk_file.pycdfpp, "save", full_disk)
    with pytest.raises(OSError):
        disk_file.save_cdf(pycdfpp.CDF(), path)
    assert open(path, "rb").read() == before
    assert os.listdir(os.path.dirname(path)) == ["f.cdf"]


def test_saving_keeps_permissions_and_symbolic_links(path, tmp_path):
    os.chmod(path, 0o640)
    link = tmp_path / "latest.cdf"
    link.symlink_to(path)
    document, _ = open_document(str(link))
    disk_file.save_cdf(to_cdf(document), str(link))
    assert link.is_symlink() and os.stat(path).st_mode & 0o777 == 0o640
    assert pycdfpp.load(path)["B"].values[0, 0] == 1.0


def test_a_new_file_gets_the_usual_permissions(tmp_path):
    usual = tmp_path / "usual"
    usual.touch()
    disk_file.save_cdf(pycdfpp.CDF(), str(tmp_path / "new.cdf"))
    assert (tmp_path / "new.cdf").stat().st_mode == usual.stat().st_mode


def test_a_file_being_saved_is_private_until_it_is_complete(path, tmp_path, monkeypatch):
    """On a shared folder, others must neither read it early nor prepare a link at its name."""
    seen, save = [], pycdfpp.save

    def spy(cdf, target):
        seen.append((target, os.stat(target).st_mode & 0o777))
        return save(cdf, target)
    monkeypatch.setattr(disk_file.pycdfpp, "save", spy)
    os.chmod(path, 0o664)
    disk_file.save_cdf(pycdfpp.CDF(), path)
    disk_file.save_cdf(pycdfpp.CDF(), path)
    assert [mode for _, mode in seen] == [0o600, 0o600] and seen[0][0] != seen[1][0]
    assert os.stat(path).st_mode & 0o777 == 0o664


def test_the_group_loses_access_when_the_group_can_not_be_kept(path, monkeypatch):
    def refused(*_):
        raise PermissionError
    monkeypatch.setattr(disk_file.os, "chown", refused)
    os.chmod(path, 0o664)
    disk_file.save_cdf(pycdfpp.CDF(), path)
    assert os.stat(path).st_mode & 0o777 == 0o604
