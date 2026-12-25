"""The page shows the reader's last choice of demo or sample, and nothing from an earlier one."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "lastDemoWins", "slowDemoGivesWayToAnotherChoice", "sampleTextDropsTheOldDemo",
    "failedDemoDropsTheOldDemo",
])
def test_demo_choice_browser(scenario):
    run_browser_scenario("demo_choice.cjs", scenario)
