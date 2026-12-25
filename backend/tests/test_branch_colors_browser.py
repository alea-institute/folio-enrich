"""Branch names stay readable in every theme."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "mixedThemeIsReadable", "lightThemeIsReadable", "darkThemeIsReadable", "canonIsReadableInDark",
    "canonIsReadableInMixed", "colorsFollowAThemeChange",
])
def test_branch_colors_browser(scenario):
    run_browser_scenario("branch_colors.cjs", scenario)
