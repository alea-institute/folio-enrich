"""Insights loads however its tab opens."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "linkOpensInsights", "clickLoadsOnce",
])
def test_insights_tab_browser(scenario):
    run_browser_scenario("insights_tab.cjs", scenario)
