"""Each of several overlapping tags can be rated."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "eachTagKeepsItsOwnRating", "refusedRatingSaysSo",
])
def test_overlap_rating_browser(scenario):
    run_browser_scenario("overlap_rating.cjs", scenario)
