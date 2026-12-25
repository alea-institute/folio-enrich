"""A tag's name for a screen reader keeps the document's own words."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "namesStartWithTheWords", "overlappingTagsReadOnce",
])
def test_tag_words_browser(scenario):
    run_browser_scenario("tag_words.cjs", scenario)
