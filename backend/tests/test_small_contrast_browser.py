"""Small labels, header symbols, and error text are readable in every theme."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "darkThemeIsReadable", "lightThemeIsReadable", "mixedThemeIsReadable",
])
def test_small_contrast_browser(scenario):
    run_browser_scenario("small_contrast.cjs", scenario)
