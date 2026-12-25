"""Icon buttons and unlabeled fields have names a screen reader can say."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "ratingButtonsSayWhatTheyDo", "fieldsHaveNames",
])
def test_control_names_browser(scenario):
    run_browser_scenario("control_names.cjs", scenario)
