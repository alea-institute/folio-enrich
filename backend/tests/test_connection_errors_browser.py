"""A request that fails says what happened and what to do, not the browser's own error text."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", ["lostConnectionIsNamed", "errorPageIsNamed", "insightsCanBeTriedAgain"])
def test_connection_errors_browser(scenario):
    run_browser_scenario("connection_errors.cjs", scenario)
