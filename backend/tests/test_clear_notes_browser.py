"""Clearing feedback removes the notes shown on the open document."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "clearingRemovesNotes",
])
def test_clear_notes_browser(scenario):
    run_browser_scenario("clear_notes.cjs", scenario)
