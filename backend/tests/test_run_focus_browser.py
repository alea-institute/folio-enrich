"""Starting a run from the keyboard keeps the reader's place."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "finishedRunReturnsFocus", "refusedRunReturnsFocus", "readerWhoMovedOnIsLeftAlone",
])
def test_run_focus_browser(scenario):
    run_browser_scenario("run_focus.cjs", scenario)
