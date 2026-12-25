"""Leaving the related-tags dialog changes nothing."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "enterOnCancelChangesNothing", "clickOutsideLeavesNothingArmed", "enterStillApplies",
    "applyButtonAppliesOnce",
])
def test_cascade_cancel_browser(scenario):
    run_browser_scenario("cascade_cancel.cjs", scenario)
