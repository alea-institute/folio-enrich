"""A slow export shows progress and starts once."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "slowExportShowsProgress", "failedExportCanBeRetried", "failedExportGivesTheReason",
])
def test_export_busy_browser(scenario):
    run_browser_scenario("export_busy.cjs", scenario)
