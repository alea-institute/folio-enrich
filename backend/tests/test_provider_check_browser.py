""""No AI provider configured" waits until the page knows."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "slowCheckDoesNotStopTheRun", "missingProviderIsStillExplained", "missingBrowserKeyIsExplainedAtOnce",
])
def test_provider_check_browser(scenario):
    run_browser_scenario("provider_check.cjs", scenario)
