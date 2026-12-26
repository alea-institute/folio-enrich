"""Exercise the main annotation view through the normal job and demo loaders."""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.browser_support import playwright_module

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "tests/browser/review_set_ui.cjs"
FRONTEND = BACKEND.parent / "frontend"


@pytest.mark.parametrize("scenario", [
    "reviewSet", "legacyDemo", "keyboardReview", "keyboardLayerReview", "importedStrings", "reviewConflict",
    "popoverConflict", "reviewAccess", "insightsLineage", "reviewDisabled",
    "sameLabelConflict", "missingSwapConflict", "ambiguousSwapConflict",
    "iriLessSwapConflict", "ordinaryJob", "catalogFailed", "catalogPending", "reviewReadOnly",
    "layerIdentityAndRendering", "unlinkedIndividual", "feedbackSnapshots",
    "sameCandidateIdentity", "overlappingLayerVerdicts", "ordinaryIndividualFallback",
    "rapidClassSwapReject", "rapidPropertySwapReject", "rapidIndividualSwapReject",
    "detailNavigation", "propertyCardPicker", "reviewReimport", "unratedNoteDraft",
    "pressWhilePanelOpens", "classExportTiming", "propertyExportTiming", "individualExportTiming", "staleOrdinaryControls",
    "rapidDoubleClick", "networkFailure", "timeoutSaved", "timeoutUnsaved", "recoveryFailure", "reloadDuringWrite",
    "cancelWinsAcrossPages", "staleExportAcrossPages", "transitionAndToggleGate",
    "heldVerdictAcrossRefresh", "heldRegularAcrossRefresh", "settlementRefreshRetry", "reloadSettlementRefreshRetry",
    "cancelledVerdictExport", "timedOutRegularExport", "verdictDownloadCleanup",
])
def test_review_set_browser(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    module = playwright_module(node)
    if module is None:
        pytest.skip("No Playwright package with a launchable Chromium")
    run = subprocess.run(
        [node, str(SCRIPT), module, str(FRONTEND), scenario],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert run.returncode == 0, run.stderr[-4000:]
