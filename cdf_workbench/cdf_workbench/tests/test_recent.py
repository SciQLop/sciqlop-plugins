import json
import stat

import pytest

from cdf_workbench import recent


def test_an_ordinary_url_is_remembered_and_shown_as_it_is():
    url = "https://lasp.colorado.edu/mms/sdc/public/files/api/v1/download/science?file=mms1_fgm.cdf"
    recent.remember(url)

    assert recent.recent_files() == [url] and recent.without_secrets(url) == url


@pytest.mark.parametrize("url", ["https://me:hunter2@example.org/a.cdf",
                                 "https://example.org/a.cdf?X-Amz-Signature=hunter2&file=a.cdf",
                                 "https://example.org/a.cdf?access_token=hunter2",
                                 "https://example.org/a.cdf?sid=hunter2", "https://example.org/a.cdf#hunter2"])
def test_a_url_with_a_secret_is_neither_kept_nor_shown(url):
    recent.remember(url)

    assert recent.recent_files() == []
    assert "hunter2" not in recent.without_secrets(url) and "example.org/a.cdf" in recent.without_secrets(url)


def test_only_the_user_can_read_the_list(tmp_path):
    file = tmp_path / "a.cdf"
    file.touch()
    recent.remember(str(file))

    assert stat.S_IMODE(recent.store().stat().st_mode) == 0o600
    assert json.loads(recent.store().read_text()) == [str(file)]
