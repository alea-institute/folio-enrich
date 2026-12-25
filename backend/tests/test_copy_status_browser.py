"""Copy buttons say whether the copy worked."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "copyingWorks", "refusedCopySaysSo", "missingClipboardSaysSo",
])
def test_copy_status_browser(scenario):
    run_browser_scenario("copy_status.cjs", scenario)
