"""A failed settings save says so, and local-model settings reach the server."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "blankModelSaysWhatToDo", "refusedSaveStaysOpen", "localModelSettingsSave", "unknownOptionIsNotOverwritten",
])
def test_settings_save_browser(scenario):
    run_browser_scenario("settings_save.cjs", scenario)
