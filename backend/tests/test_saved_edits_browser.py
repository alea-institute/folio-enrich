"""Edits to an ordinary job stay on screen, survive a reload, and say so when they fail."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "removedTagSurvivesReload", "swapSurvivesNextEditAndReload", "ratingAndNoteSurviveReload",
    "failedEditsSaySo", "failedNoteIsRetried", "unratedNoteAsksForRating", "lateFailureLeavesNewJobAlone",
    "undoKeepsRatingAndNote", "removedTagKeepsItsNoteAfterReload", "insightsTellsNoteFromReason", "removalSurvivesRefetch",
])
def test_saved_edits_browser(scenario):
    run_browser_scenario("saved_edits.cjs", scenario)
