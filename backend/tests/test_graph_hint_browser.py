"""The entity graph's hint names the gestures of the device in hand."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "touchNamesGestures", "mouseNamesClicks",
])
def test_graph_hint_browser(scenario):
    run_browser_scenario("graph_hint.cjs", scenario)
