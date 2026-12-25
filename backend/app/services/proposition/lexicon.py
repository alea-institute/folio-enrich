"""Precision-first proposition frames for judicial prose.

Values are initial ledger guesses, not final adjudications. Provenance-driven
tuning belongs in a later phase.
"""

from __future__ import annotations

from dataclasses import dataclass


LEXICON_VERSION = "phase-b-v1"


@dataclass(frozen=True)
class PropositionFrame:
    proposition_type: str
    asserter_role: str
    disposition: str
    validator_mode: str | None = None
    pattern_name: str | None = None


PARTY_LAW = PropositionFrame("Legal Proposition", "party", "unresolved")
PARTY_FACT = PropositionFrame("Factual Statement", "party", "unresolved")
COURT_LAW = PropositionFrame("Judicial Legal Conclusion", "court", "accepted", "ruled")
COURT_FACT = PropositionFrame("Judicial Finding of Fact", "court", "accepted", "ruled")
SOURCE = PropositionFrame("cited-authority proposition", "secondary_source", "unresolved")
STIPULATION = PropositionFrame("stipulation", "both_parties", "accepted")


# Lemmas deliberately repeat a semantic frame where surface usage differs. The
# roughly fifty-entry set favors explicit attribution over broad speech verbs.
REPORTING_VERBS: dict[str, PropositionFrame] = {
    "contend": PARTY_LAW, "argue": PARTY_LAW, "assert": PARTY_LAW,
    "allege": PARTY_FACT, "maintain": PARTY_LAW, "claim": PARTY_LAW,
    "urge": PARTY_LAW, "submit": PARTY_LAW, "insist": PARTY_LAW,
    "suggest": PARTY_LAW, "counter": PARTY_LAW, "reply": PARTY_LAW,
    "respond": PARTY_LAW, "aver": PARTY_FACT, "testify": PARTY_FACT,
    "concede": PARTY_LAW, "acknowledge": PARTY_FACT, "admit": PARTY_FACT,
    "deny": PARTY_FACT, "dispute": PARTY_FACT, "contest": PARTY_LAW,
    "object": PARTY_LAW, "move": PARTY_LAW, "request": PARTY_LAW,
    "petition": PARTY_LAW, "appeal": PARTY_LAW,
    "stipulate": STIPULATION, "agree": STIPULATION,
    "hold": COURT_LAW, "conclude": COURT_LAW, "rule": COURT_LAW,
    "determine": COURT_LAW, "reason": COURT_LAW, "declare": COURT_LAW,
    "opine": COURT_LAW, "affirm": COURT_LAW, "reverse": COURT_LAW,
    "remand": COURT_LAW, "vacate": COURT_LAW, "overrule": COURT_LAW,
    "sustain": COURT_LAW, "grant": COURT_LAW, "find": COURT_FACT,
    "note": COURT_FACT, "observe": COURT_FACT, "assume": COURT_LAW,
    "presume": COURT_LAW, "emphasize": COURT_LAW, "reiterate": COURT_LAW,
    "caution": COURT_LAW, "disagree": COURT_LAW,
    "state": SOURCE, "explain": SOURCE, "report": SOURCE,
}


# Verbs that can wait for a clause after an interruption: "plaintiff alleges, and
# defendant denies, that ...". Without the commas the first group still needs its
# clause; the second also stands alone ("the court agreed and plaintiff argued
# that ...").
SHARED_CLAUSE_VERBS = frozenset(
    "contend argue assert allege maintain claim urge submit insist suggest aver testify "
    "concede acknowledge admit deny dispute contest stipulate hold conclude determine "
    "declare opine find note observe assume presume state".split()
)
SHARED_CLAUSE_VERBS_IF_PAUSED = frozenset({"agree", "disagree", "rule", "explain", "report"})


# The words between "assume" and "that" when a court declines to decide the point:
# "arguendo", "without deciding", "but do not decide", "for the sake of argument",
# "for purposes of this appeal". Any other word ends the phrase. Only an opener
# starts one: "assume the motion was timely" and "assumed the risk" are plain.
ARGUENDO_OPENERS = frozenset({"arguendo", "without", "but", "only", "for"})
# These need one of the other words after them: "assumed for himself" is plain too.
ARGUENDO_LINKS = frozenset("without but only for the of this so do does did not".split())
ARGUENDO_WORDS = frozenset(
    "arguendo without so deciding holding but do does did not decide only for the "
    "sake purpose purposes of this argument appeal analysis motion opinion".split()
)

ARGUENDO_FRAME = PropositionFrame(
    "arguendo assumption", "court", "assumed-arguendo", "declined"
)


# Names describe dependency rules; they are extraction-only diagnostics.
ASSERTION_FRAMES = {
    name: PropositionFrame("Judicial Legal Conclusion", "court", "accepted", "ruled", name)
    for name in ("copular-definition", "modal-deontic", "existential-obligation", "generic-rule")
}
MODAL_LEMMAS = {"must", "shall", "should", "may", "can"}

QUOTED_AUTHORITY_FRAME = PropositionFrame(
    "cited-authority proposition", "secondary_source", "unresolved", pattern_name="quoted-authority"
)
QUOTED_COURT_FRAME = PropositionFrame(
    "Judicial Legal Conclusion", "court", "accepted", "ruled", "quoted-court"
)
