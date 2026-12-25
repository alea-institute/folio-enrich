"""Buttons, badges, and symbols stand out from their background in every theme."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "darkThemeIsReadable", "lightThemeIsReadable", "mixedThemeIsReadable", "canonIsReadableInDark",
])
def test_control_contrast_browser(scenario):
    run_browser_scenario("control_contrast.cjs", scenario)
