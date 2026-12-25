"""A keyboard reader can jump past the controls to the first tag."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "reachesFirstTag", "reachesFirstTagOnAPhone", "leavesAnotherTab", "absentWithoutTags",
    "goesWithTheDocument",
])
def test_skip_link_browser(scenario):
    run_browser_scenario("skip_link.cjs", scenario)
