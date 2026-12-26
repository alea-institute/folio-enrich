"""Uploading and pasting: the page says what happened and never loses the user's text."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "failedUploadSaysWhy", "droppedConnectionSaysWhy", "emptyFileSaysSo", "emptyEnrichSaysSo", "lastUploadWins",
    "enrichWaitsForUpload", "typingDuringUploadIsKept", "clearCancelsUpload", "sameFileLoadsAgain",
    "keyboardOpensFilePicker", "rejectedRequestIsReadable", "strayDropsKeepThePage", "unreadableTypesAreRefused",
    "windowsTextKeepsItsQuotes", "uploadLeavesTheDemo", "unreadPagesAreNamed",
    "unreadNoticeLeavesWithItsText", "failedUploadKeepsTheUnreadNotice",
    "unreadNoticeStaysWithTheJob", "unreadNoticeStaysWithANewerFile", "failedUploadSaysWhatToDo",
    "failedRunSaysWhatToDo", "failedExportSaysWhatToDo",
])
def test_input_feedback_browser(scenario):
    run_browser_scenario("input_feedback.cjs", scenario)
