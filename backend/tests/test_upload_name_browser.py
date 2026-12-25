"""A replaced document stops carrying the uploaded file's name."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "replacedTextDropsTheName", "clearedTextDropsTheName", "editedTextKeepsTheName",
])
def test_upload_name_browser(scenario):
    run_browser_scenario("upload_name.cjs", scenario)
