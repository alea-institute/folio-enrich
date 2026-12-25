"""A reload shows the work another tab saved."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "reloadShowsAnotherTabsWork", "newerWorkHereStays", "unsentNoteStays",
    "unchangedJobIsNotRedrawn",
])
def test_reload_latest_browser(scenario):
    run_browser_scenario("reload_latest.cjs", scenario)
