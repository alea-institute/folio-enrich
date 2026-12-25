"""A finished run that lost work says so near its status."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", ["lostWorkIsSaid", "completeRunStaysQuiet"])
def test_incomplete_run_browser(scenario):
    run_browser_scenario("incomplete_run.cjs", scenario)
