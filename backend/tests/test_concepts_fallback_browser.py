"""The Concepts tab lists its concepts even when their hierarchy cannot load."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "serverErrorListsConcepts", "lostConnectionListsConcepts",
])
def test_concepts_fallback_browser(scenario):
    run_browser_scenario("concepts_fallback.cjs", scenario)
