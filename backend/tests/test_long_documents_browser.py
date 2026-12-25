"""A long document draws in proportion to its length and leaves the page usable."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "renderTimeGrowsWithLength", "streamingLeavesTimeForTheUser", "overlappingTagsKeepTheirOrder",
    "finishedJobOutlastsAWaitingRedraw", "streamedListsShareOneRedraw",
])
def test_long_documents_browser(scenario):
    run_browser_scenario("long_documents.cjs", scenario)
