"""Insights keeps this document's feedback apart from everyone's."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "noDocumentShowsNoOtherFeedback", "clearingSaysHowMuchItRemoves",
])
def test_insights_scope_browser(scenario):
    run_browser_scenario("insights_scope.cjs", scenario)
