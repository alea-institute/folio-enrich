"""The entity graph answers touch as well as a mouse."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "oneFingerMovesTheGraph", "twoFingersZoomTheGraph", "mouseStillMovesTheGraph",
])
def test_graph_touch_browser(scenario):
    run_browser_scenario("graph_touch.cjs", scenario)
