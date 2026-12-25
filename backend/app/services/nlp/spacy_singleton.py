"""Shared spaCy model singletons.

Avoids loading the same model multiple times across pipeline stages.
"""

from __future__ import annotations

import logging
import threading

import spacy
from spacy.language import Language
from spacy.tokens import Doc, Span

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_full_nlp: Language | None = None
_tokenizer_nlp: Language | None = None


@Language.component("folio_paragraph_breaks")
def _start_sentences_at_paragraphs(doc: Doc) -> Doc:
    """End every sentence at a blank line.

    Without this, a heading joins the paragraph under it: names, clauses, and
    triples then span both. The parser and the NER respect a preset start.
    """
    for token in doc[:-1]:
        if token.is_space and token.text.count("\n") > 1:
            doc[token.i + 1].is_sent_start = True
    return doc


@Language.component("folio_trim_entities")
def _trim_entities(doc: Doc) -> Doc:
    """Drop the line breaks that the NER leaves at the end of a name."""
    kept = []
    for ent in doc.ents:
        end = ent.end
        while end > ent.start and doc[end - 1].is_space:
            end -= 1
        if end > ent.start:
            kept.append(Span(doc, ent.start, end, label=ent.label_))
    doc.ents = kept
    return doc


def get_spacy_nlp() -> Language:
    """Return the full spaCy pipeline (tagger + parser + NER).

    Used by DependencyParser, entity extractors, and other stages that
    need POS tags, dependency trees, or named-entity recognition.
    """
    global _full_nlp
    if _full_nlp is not None:
        return _full_nlp
    with _lock:
        if _full_nlp is not None:
            return _full_nlp
        nlp = spacy.load("en_core_web_sm")
        nlp.add_pipe("folio_paragraph_breaks", before="parser")
        nlp.add_pipe("folio_trim_entities", after="ner")
        _full_nlp = nlp
        logger.info("Loaded spaCy full pipeline (en_core_web_sm)")
        return _full_nlp


def get_spacy_tokenizer() -> Language:
    """Return a lightweight spaCy pipeline (tokenizer + lemmatizer only).

    Used by property matcher for verb lemmatisation without the overhead
    of parsing or NER.
    """
    global _tokenizer_nlp
    if _tokenizer_nlp is not None:
        return _tokenizer_nlp
    with _lock:
        if _tokenizer_nlp is not None:
            return _tokenizer_nlp
        _tokenizer_nlp = spacy.load("en_core_web_sm", disable=["ner", "parser"])
        logger.info("Loaded spaCy tokenizer pipeline (en_core_web_sm, no NER/parser)")
        return _tokenizer_nlp
