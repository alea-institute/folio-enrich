"""Removing and restoring tags keeps keyboard focus in the reader's place."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "removeAndUndoKeepThePlace", "hiddenTagPassesFocusOn", "refusedRemovalKeepsThePlace",
    "detailPanelKeepsFocus", "undoWaitsForItsReader",
])
def test_remove_focus_browser(scenario):
    run_browser_scenario("remove_focus.cjs", scenario)
