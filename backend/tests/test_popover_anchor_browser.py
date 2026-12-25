"""An open popover stays beside the words it describes."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "staysBesideWhenThePanelOpens", "followsTheText", "noteSurvivesScrolling",
])
def test_popover_anchor_browser(scenario):
    run_browser_scenario("popover_anchor.cjs", scenario)
