"""The entity graph shows the newest request and survives a failed one."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "newestGraphStays", "failedDescendantsKeepTheButton", "failedExpansionCanBeRetried",
    "doubleClickMovesToThatConcept", "aRedrawBetweenTheClicks",
    "aRedrawDuringTheSecondClick",
])
def test_entity_graph_browser(scenario):
    run_browser_scenario("entity_graph.cjs", scenario)
