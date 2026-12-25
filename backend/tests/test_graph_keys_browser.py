"""The keyboard moves through the entity graph."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "arrowsMoveBetweenConcepts", "enterExpandsAndKeepsFocus", "aLargeGraphStaysReadable", "aMouseClickLeavesTheView",
    "aClickMovesTheTabStop", "thePhoneShowsTheWholeHint",
])
def test_graph_keys_browser(scenario):
    run_browser_scenario("graph_keys.cjs", scenario)
