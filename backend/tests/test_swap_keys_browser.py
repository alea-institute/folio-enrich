"""A reader corrects a tag's concept without a mouse."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "keyboardSwapsTheConcept", "mouseStillSwaps", "failedDetailsReturnToTheTag",
])
def test_swap_keys_browser(scenario):
    run_browser_scenario("swap_keys.cjs", scenario)
