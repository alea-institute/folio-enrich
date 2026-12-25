""""Remove all" can be undone."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "undoRestoresEveryTag", "partialUndoKeepsTheRest", "detailPanelOffersRestore",
])
def test_bulk_undo_browser(scenario):
    run_browser_scenario("bulk_undo.cjs", scenario)
