"""The entity graph's controls stay on a phone's screen."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "phoneCanCloseTheGraph", "narrowPhoneCanCloseTheGraph",
])
def test_graph_phone_browser(scenario):
    run_browser_scenario("graph_phone.cjs", scenario)
