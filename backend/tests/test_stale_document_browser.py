"""Tags, notes, counts, and panels from one document never act on the next one."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "conceptPanelLeavesWithItsDocument", "countsCoverOneDocument", "backClosesThePopoverAndKeepsItsNote",
    "insightsFollowTheDocument", "loadFailureDoesNotOutliveItsConcept",
])
def test_stale_document_browser(scenario):
    run_browser_scenario("stale_document.cjs", scenario)
