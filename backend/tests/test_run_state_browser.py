"""A run shows only its own document, survives a reload, and never ends in silence."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "secondRunStartsClean", "reloadDuringRunResumes", "reloadResumesWithoutStoredText", "clearDuringRun",
    "demoDuringRun", "clearEmptiesEveryTab", "resultsLoadAfterServerError", "lateResultsLeaveNewWorkAlone",
    "logIsWholeAfterADrop", "failedRunShowsItsWholeLog",
    "slowAnswersStayInOrder", "missingJobEndsRun", "lostConnectionSaysSo", "longResultsSurviveReload",
    "backReturnsToTheLastDocument", "backUndoesClear", "backReturnsFromADemo", "forwardFollowsTheRunAgain",
    "forwardKeepsTheUnreadNotice", "forwardReachesAFailedRun",
])
def test_run_state_browser(scenario):
    run_browser_scenario("run_state.cjs", scenario)
