"""Tab skips the controls of a collapsed input panel."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "collapsedPanelTakesNoFocus",
])
def test_collapsed_panel_browser(scenario):
    run_browser_scenario("collapsed_panel.cjs", scenario)
