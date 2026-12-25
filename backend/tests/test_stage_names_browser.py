"""A screen reader can name and open each pipeline stage."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "everyStageHasAName", "progressIsStillReported",
])
def test_stage_names_browser(scenario):
    run_browser_scenario("stage_names.cjs", scenario)
