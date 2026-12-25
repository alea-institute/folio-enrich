"""The workspace fits a phone and a small tablet without cutting anything off."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "nothingIsCutOff", "resultsComeIntoViewOnce", "tappedTagStaysVisible", "inputCollapsesByTouch",
    "desktopKeepsItsColumns", "popoverFitsTheScreen",
    "longNamesWrapInThePopover",
])
def test_phone_layout_browser(scenario):
    run_browser_scenario("phone_layout.cjs", scenario)
