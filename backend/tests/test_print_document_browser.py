"""The browser's Print gives the whole document on white paper, without the controls."""

import pytest

from tests.browser_support import run_browser_scenario


@pytest.mark.timeout(70)
@pytest.mark.parametrize("scenario", [
    "printsWholeDocument", "printsWholeDocumentFromPhone", "printsPropositionsWholeDocument", "printsInLightTheme",
])
def test_print_document_browser(scenario):
    run_browser_scenario("print_document.cjs", scenario)
