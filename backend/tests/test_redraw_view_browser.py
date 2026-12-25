"""Redrawing the text keeps the reader's highlights and filter."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "partsOfSpeechSurvive", "filterSurvives",
])
def test_redraw_view_browser(scenario):
    run_browser_scenario("redraw_view.cjs", scenario)
