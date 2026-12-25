"""Local model setup reports a failed or cut download instead of success."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "failedDownloadIsNotReady", "failedSetupDownloadIsNotReady", "lostConnectionStopsTheSpinner",
    "cutDownloadIsNotReady", "setupStillFinishes",
])
def test_ollama_setup_browser(scenario):
    run_browser_scenario("ollama_setup.cjs", scenario)
