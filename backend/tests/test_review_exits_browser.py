"""A review tab always has a way out: from an unsettled save and from a running export."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "lapsedAccessOpensTheJob", "missingJobOpensTheWorkspace", "reviewSetsOffOpensTheJob",
    "serverErrorKeepsTheChange", "keyboardCancelsExport",
])
def test_review_exits_browser(scenario):
    run_browser_scenario("review_exits.cjs", scenario)
