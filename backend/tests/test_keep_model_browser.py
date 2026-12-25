"""The saved provider and model outlast a submit."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "unlistedModelIsKept", "unlistedModelIsKeptBySettings", "earlySubmitKeepsTheProvider",
    "listedModelIsStillSaved",
])
def test_keep_model_browser(scenario):
    run_browser_scenario("keep_model.cjs", scenario)
