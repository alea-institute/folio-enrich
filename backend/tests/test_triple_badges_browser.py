"""Link badges on Triples wrap inside their card."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "desktopBadgesStayInside", "phoneBadgesStayInside", "eachConceptShowsOnce",
])
def test_triple_badges_browser(scenario):
    run_browser_scenario("triple_badges.cjs", scenario)
