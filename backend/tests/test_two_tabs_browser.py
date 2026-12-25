"""Two tabs open on one job keep each other's work."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "ratingKeepsANoteThisTabNeverSaw", "otherTabShowsTheEdit", "openNoteOutlastsTheOtherTab",
    "openPopoverOutlastsTheOtherTab", "clearedNoteIsStillDeleted",
    "waitingTabDoesNotKeepAsking", "silentServerIsAskedLessOften",
])
def test_two_tabs_browser(scenario):
    run_browser_scenario("two_tabs.cjs", scenario)
