"""A document on its way from the server says so."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "slowDocumentSaysItIsLoading", "missingDocumentReturnsTheWorkspace",
])
def test_loading_job_browser(scenario):
    run_browser_scenario("loading_job.cjs", scenario)
