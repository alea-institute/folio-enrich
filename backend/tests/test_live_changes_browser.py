"""The page follows items that a later stage changes or drops."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", ["droppedItemsLeaveThePage", "changedItemsReplaceTheOldOnes"])
def test_live_changes_browser(scenario):
    run_browser_scenario("live_changes.cjs", scenario)
