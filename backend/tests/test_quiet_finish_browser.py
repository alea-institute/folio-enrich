"""A finished document stays still while the reader starts work."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "focusStaysOnTheTag", "triplesFilterStays",
])
def test_quiet_finish_browser(scenario):
    run_browser_scenario("quiet_finish.cjs", scenario)
