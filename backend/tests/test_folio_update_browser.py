"""The FOLIO update dialog reports a refused or failed action as what it is."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "refusedCheckIsNotUpToDate", "failedCheckIsNotUpToDate", "refusedApplyRestoresTheButton",
    "refusedRollbackSaysSo", "statusFailureStopsLoading", "successStillAnnounces",
])
def test_folio_update_browser(scenario):
    run_browser_scenario("folio_update.cjs", scenario)
