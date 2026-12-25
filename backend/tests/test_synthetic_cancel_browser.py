"""A cancelled generated document never replaces the reader's text."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "cancelStopsTheDocument", "clickOutsideStopsTheDocument", "onlyTheChosenTypeCounts",
    "generatedDocumentStillRuns",
])
def test_synthetic_cancel_browser(scenario):
    run_browser_scenario("synthetic_cancel.cjs", scenario)
