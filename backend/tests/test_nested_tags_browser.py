"""Words with several kinds of tag let the reader reach each one."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "conceptUnderAnIndividualCanBeRemoved", "worksOnAPhone", "conceptAroundAPropertyCanBeReached",
    "buttonsAreLargeEnoughToTap", "singleTagHasNoSwitch", "keyboardReachesTheSwitch",
])
def test_nested_tags_browser(scenario):
    run_browser_scenario("nested_tags.cjs", scenario)
