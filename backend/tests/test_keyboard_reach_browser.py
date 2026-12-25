"""Every control that answers a click also answers the keyboard."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "layerButtonsWork", "everyMarkOpensItsPopover", "cardsAndGroupsWork", "inputPanelClosesAndOpens",
    "documentTypesWork",
])
def test_keyboard_reach_browser(scenario):
    run_browser_scenario("keyboard_reach.cjs", scenario)
