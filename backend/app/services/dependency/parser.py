"""Enhanced dependency parser for SVO triple extraction.

Improvements over the original:
- Extracts triples from ALL sentences (no concept gate)
- Passive voice detection and normalization
- Compound verb handling (aux/auxpass chains)
- Conjunction splitting (conj children produce separate triples)
- Relative clause support (relcl)
- Prep + pobj chains ("ruled on the motion")
- Full subtree spans for noun phrases
- POS tag extraction per sentence
"""

from __future__ import annotations

import logging
from uuid import uuid4

from app.models.annotation import SPOTriple, SentencePOS, Span, StageEvent
from app.services.nlp.spacy_singleton import get_spacy_nlp

logger = logging.getLogger(__name__)

# spaCy refuses texts longer than ``nlp.max_length`` (1,000,000 chars by
# default, error E088), and the parser/NER need roughly 1 GB per 100k chars.
# Long documents are therefore processed in chunks of at most this size.
SPACY_CHUNK_CHARS = 100_000

# Preferred chunk boundaries, strongest first.
_CHUNK_SEPARATORS = ("\n\n", "\n", ". ", " ")


def iter_spacy_chunks(text: str, max_chars: int | None = None):
    """Yield ``(offset, chunk)`` pieces of *text* of at most *max_chars* chars.

    Texts that fit yield a single ``(0, text)`` piece, so short documents are
    processed exactly as before. Longer texts split at the last paragraph,
    line, sentence or word boundary in the back half of each window (hard cut
    only when none exists); ``offset`` maps chunk positions back to *text*.
    """
    limit = max_chars or SPACY_CHUNK_CHARS
    n = len(text)
    if n <= limit:
        yield 0, text
        return
    start = 0
    while start < n:
        end = min(start + limit, n)
        if end < n:
            window = text[start:end]
            for sep in _CHUNK_SEPARATORS:
                i = window.rfind(sep)
                if i >= limit // 2:
                    end = start + i + len(sep)
                    break
        yield start, text[start:end]
        start = end


def _is_blank(text: str) -> bool:
    """Whether *text* is a line to sign on, a leader, or stray punctuation, and so names nothing."""
    return not text.strip(" \t\r\n\u00a0_.,;:-\u2013\u2014\u2026*|/\\")


def _shift_span(span: Span | None, offset: int) -> Span | None:
    if span is None or not offset:
        return span
    return span.model_copy(update={"start": span.start + offset, "end": span.end + offset})


class DependencyParser:
    """Extract SPO triples and POS data from text using spaCy dependency parsing."""

    def _get_nlp(self):
        return get_spacy_nlp()

    def extract_triples_and_pos(
        self, text: str
    ) -> tuple[list[SPOTriple], list[SentencePOS], list[dict]]:
        """Extract SPO triples, POS tags, and NER entities from all sentences.

        Returns (triples, sentence_pos_data, ner_entities).
        NER entities are dicts with keys: text, start, end, label. They are
        harvested from the SAME spaCy ``doc`` used for triples/POS (zero extra
        spaCy passes). Guarded so a doc without an NER component simply yields [].
        """
        nlp = self._get_nlp()
        triples: list[SPOTriple] = []
        pos_data: list[SentencePOS] = []
        ner_entities: list[dict] = []

        # Long texts are parsed chunk by chunk; spans are shifted back to
        # absolute offsets and sentence indices continue across chunks.
        for offset, chunk in iter_spacy_chunks(text):
            doc = nlp(chunk)
            chunk_triples, chunk_pos, chunk_ner = self._extract_from_doc(
                doc, sent_base=len(pos_data)
            )
            if offset:
                for t in chunk_triples:
                    t.subject_span = _shift_span(t.subject_span, offset)
                    t.predicate_span = _shift_span(t.predicate_span, offset)
                    t.object_span = _shift_span(t.object_span, offset)
                for p in chunk_pos:
                    p.start += offset
                    p.end += offset
                for e in chunk_ner:
                    e["start"] += offset
                    e["end"] += offset
            triples.extend(chunk_triples)
            pos_data.extend(chunk_pos)
            ner_entities.extend(chunk_ner)

        return triples, pos_data, ner_entities

    def _extract_from_doc(
        self, doc, sent_base: int = 0
    ) -> tuple[list[SPOTriple], list[SentencePOS], list[dict]]:
        """Extract triples, POS and NER from one parsed doc (chunk-relative offsets)."""
        triples: list[SPOTriple] = []
        pos_data: list[SentencePOS] = []

        for sent_idx, sent in enumerate(doc.sents, start=sent_base):
            # POS data for every sentence
            pos_data.append(SentencePOS(
                sentence_index=sent_idx,
                start=sent.start_char,
                end=sent.end_char,
                text=sent.text,
                tokens=[t.text for t in sent],
                pos_tags=[t.pos_ for t in sent],
                fine_tags=[t.tag_ for t in sent],
                dep_labels=[t.dep_ for t in sent],
                head_indices=[t.head.i - sent.start for t in sent],
            ))

            # Find root verbs
            for token in sent:
                if token.dep_ == "ROOT" and token.pos_ in ("VERB", "AUX"):
                    sent_triples = self._extract_from_verb(token, sent_idx, sent)
                    triples.extend(sent_triples)

                # Relative clauses: relcl children of nouns produce secondary triples
                if token.dep_ == "relcl" and token.pos_ in ("VERB", "AUX"):
                    relcl_triples = self._extract_from_verb(
                        token, sent_idx, sent, relcl_head=token.head
                    )
                    triples.extend(relcl_triples)

        # Harvest NER entities from the already-processed doc (zero overhead —
        # entities were produced by the existing spaCy pipeline pass). Guarded so
        # a doc missing the NER component (or an empty ents tuple) yields [].
        ner_entities = [
            {
                "text": ent.text,
                "start": ent.start_char,
                "end": ent.end_char,
                "label": ent.label_,
            }
            for ent in getattr(doc, "ents", ()) or ()
        ]

        triples = [t for t in triples if not (_is_blank(t.subject) or _is_blank(t.object))]
        return triples, pos_data, ner_entities

    def _extract_from_verb(self, verb, sent_idx: int, sent, relcl_head=None) -> list[SPOTriple]:
        """Extract triples rooted at a given verb token."""
        results: list[SPOTriple] = []

        # Detect voice
        is_passive = any(
            child.dep_ in ("nsubjpass", "auxpass") for child in verb.children
        )

        # Build compound predicate text: walk aux/auxpass chain
        predicate_lemma = verb.lemma_
        predicate_text = self._build_compound_verb(verb)

        # Gather subjects and objects
        subjects = []
        objects = []
        prep_objects = []  # (prep_text, obj_token) pairs

        for child in verb.children:
            if child.dep_ in ("nsubj", "nsubjpass"):
                subjects.append(child)
                # Check for conj children of subject (compound subjects)
                for conj in child.children:
                    if conj.dep_ == "conj":
                        subjects.append(conj)
            elif child.dep_ in ("dobj", "attr", "oprd"):
                objects.append(child)
                for conj in child.children:
                    if conj.dep_ == "conj":
                        objects.append(conj)
            elif child.dep_ == "pobj":
                objects.append(child)
            elif child.dep_ == "prep":
                # Prep + pobj chains: "ruled on the motion"
                for pobj in child.children:
                    if pobj.dep_ == "pobj":
                        prep_objects.append((child.text, pobj))
            elif child.dep_ == "agent":
                # Passive voice agent: "by the judge"
                for pobj in child.children:
                    if pobj.dep_ == "pobj":
                        # Agent in passive = logical subject
                        subjects.append(pobj)
            elif child.dep_ == "conj" and child.pos_ in ("VERB", "AUX"):
                # Conjunction splitting: "filed and argued" → separate triples
                conj_triples = self._extract_from_verb(child, sent_idx, sent)
                # Inherit subject from parent verb if conj verb has no subject
                if conj_triples:
                    results.extend(conj_triples)
                elif subjects:
                    # The conj verb has its own objects but no subject
                    conj_objects = [c for c in child.children if c.dep_ in ("dobj", "attr", "oprd", "pobj")]
                    for subj in subjects:
                        for obj in conj_objects:
                            results.append(self._make_triple(
                                subj, child, obj, sent_idx, sent,
                                is_passive=False, predicate_override=child.lemma_,
                            ))

        # For relative clauses, the head noun is an implicit subject
        if relcl_head is not None and not subjects:
            subjects = [relcl_head]

        # If passive and we have agents, they're the real subjects
        # The nsubjpass is the real object
        if is_passive:
            passive_subjects = [c for c in verb.children if c.dep_ == "nsubjpass"]
            agent_subjects = [s for s in subjects if any(
                c.dep_ == "pobj" and c == s for c in s.head.children
            ) or s.dep_ not in ("nsubj", "nsubjpass")]

            if agent_subjects and passive_subjects:
                # Agent found: swap roles
                for agent_subj in agent_subjects:
                    for pass_obj in passive_subjects:
                        results.append(self._make_triple(
                            agent_subj, verb, pass_obj, sent_idx, sent,
                            is_passive=True, normalized=True,
                            predicate_override=predicate_lemma,
                        ))
                return results
            elif passive_subjects:
                # No agent: use passive subject as object, predicate stays
                for pass_subj in passive_subjects:
                    for obj in objects:
                        results.append(self._make_triple(
                            pass_subj, verb, obj, sent_idx, sent,
                            is_passive=True,
                            predicate_override=predicate_lemma,
                        ))
                    # Also try prep_objects
                    for prep_text, pobj in prep_objects:
                        results.append(self._make_triple(
                            pass_subj, verb, pobj, sent_idx, sent,
                            is_passive=True,
                            predicate_override=f"{predicate_lemma} {prep_text}",
                        ))
                if not objects and not prep_objects:
                    # Passive with no explicit object or prep: emit triple with passive_subj as object
                    for pass_subj in passive_subjects:
                        verb_bonus = 0.10 if verb.pos_ in ("VERB", "AUX") else 0.0
                        results.append(SPOTriple(
                            id=str(uuid4()),
                            subject="[agent]",
                            predicate=predicate_lemma,
                            object=self._subtree_text(pass_subj),
                            sentence=sent.text,
                            sentence_index=sent_idx,
                            object_span=self._subtree_span(pass_subj),
                            predicate_span=self._token_span(verb),
                            voice="passive",
                            normalized=True,
                            confidence=max(0.30, 0.4 + verb_bonus),
                            source="spacy",
                        ))
                return results

        # Active voice: standard S-V-O
        for subj in subjects:
            for obj in objects:
                results.append(self._make_triple(
                    subj, verb, obj, sent_idx, sent,
                    is_passive=False,
                    predicate_override=predicate_lemma,
                ))
            # Prep + pobj
            for prep_text, pobj in prep_objects:
                results.append(self._make_triple(
                    subj, verb, pobj, sent_idx, sent,
                    is_passive=False,
                    predicate_override=f"{predicate_lemma} {prep_text}",
                ))

        return results

    def _compute_triple_confidence(
        self, subj_token, verb_token, obj_token, is_passive: bool
    ) -> float:
        """Compute confidence based on POS quality of triple components."""
        base = 0.50
        if subj_token.pos_ in ("NOUN", "PROPN"):
            base += 0.10
        if verb_token.pos_ in ("VERB", "AUX"):
            base += 0.10
        if obj_token.pos_ in ("NOUN", "PROPN"):
            base += 0.10
        if is_passive:
            base -= 0.05
        return min(0.85, max(0.30, base))

    def _make_triple(
        self, subj_token, verb_token, obj_token,
        sent_idx: int, sent,
        is_passive: bool = False,
        normalized: bool = False,
        predicate_override: str | None = None,
    ) -> SPOTriple:
        """Create an SPOTriple from tokens."""
        return SPOTriple(
            id=str(uuid4()),
            subject=self._subtree_text(subj_token),
            predicate=predicate_override or verb_token.lemma_,
            object=self._subtree_text(obj_token),
            sentence=sent.text,
            sentence_index=sent_idx,
            subject_span=self._subtree_span(subj_token),
            predicate_span=self._token_span(verb_token),
            object_span=self._subtree_span(obj_token),
            voice="passive" if is_passive else "active",
            normalized=normalized,
            confidence=self._compute_triple_confidence(
                subj_token, verb_token, obj_token, is_passive
            ),
            source="spacy",
        )

    @staticmethod
    def _subtree_bounds(token) -> tuple[int, int, str]:
        """Character bounds and source text covering the token's full subtree.

        Text comes from a spaCy Span, never ``token.doc.text[...]``: spaCy
        rebuilds ``Doc.text`` on every access, which made each call O(doc) and
        triple extraction quadratic in document length.
        """
        subtree = list(token.subtree)
        first = min(subtree, key=lambda t: t.i)
        last = max(subtree, key=lambda t: t.i)
        text = token.doc[first.i : last.i + 1].text
        return first.idx, last.idx + len(last.text), text

    @classmethod
    def _subtree_text(cls, token) -> str:
        """Get full noun phrase text from token's subtree, exactly as written."""
        return cls._subtree_bounds(token)[2]

    @classmethod
    def _subtree_span(cls, token) -> Span:
        """Get character span covering the token's full subtree."""
        start, end, text = cls._subtree_bounds(token)
        return Span(start=start, end=end, text=text)

    @staticmethod
    def _token_span(token) -> Span:
        """Get character span for a single token."""
        return Span(
            start=token.idx,
            end=token.idx + len(token.text),
            text=token.text,
        )

    @staticmethod
    def _build_compound_verb(verb) -> str:
        """Build compound verb text (e.g., 'has been filing' → 'has been filing')."""
        parts = []
        for child in verb.children:
            if child.dep_ in ("aux", "auxpass") and child.i < verb.i:
                parts.append(child.text)
        parts.append(verb.text)
        return " ".join(parts)

    # Legacy compatibility method
    def extract_triples(
        self, text: str, concept_spans: list[dict] | None = None
    ) -> list[SPOTriple]:
        """Extract triples (legacy interface, ignores concept_spans)."""
        triples, _, _ = self.extract_triples_and_pos(text)
        return triples
