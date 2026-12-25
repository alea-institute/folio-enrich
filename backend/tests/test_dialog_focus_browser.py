"""Every dialog has a name, takes focus, holds Tab, and gives focus back."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "everyDialogTakesAndReturnsFocus", "tabStaysInside", "oneDialogLeadsToAnother",
])
def test_dialog_focus_browser(scenario):
    run_browser_scenario("dialog_focus.cjs", scenario)
