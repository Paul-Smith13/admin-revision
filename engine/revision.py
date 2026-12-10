"""Sorts the flashcards into units > topics for the revision page.

The question files don't say which topic inside a unit a card belongs to,
so each card is sorted by looking for key words in its term (and, if that
doesn't decide it, its definition). The rules are in the subject's
revision_topics.json: each unit lists groups, each with a regular
expression "pattern". They are checked top to bottom and the first match
wins. A card that matches nothing goes in "Other key terms", so nothing
is ever lost.

To move a card, add a word to the right pattern in revision_topics.json.
"""
from . import subject

OTHER = "Other key terms"


def units():
    """[(unit as used in the question files, name shown on screen)], in topic order."""
    return [(unit, name) for unit, name, _ in subject.current().units]


def unit_name(unit):
    return dict(units())[unit]


def is_key_term(card):
    """Cards whose term starts with one of the subject's "not_key_terms" (e.g.
    "Spot it" puzzles) are for quizzes only, so they stay off the revision page."""
    return not card["term"].lower().startswith(tuple(subject.current().not_key_terms))


def topic_of(card):
    """Which topic (inside its unit) a flashcard belongs to."""
    rules = next((groups for unit, _, groups in subject.current().units
                  if unit == card["topic"]), [])
    for text in (card["term"], card["definition"]):
        for name, pattern in rules:
            if pattern.search(text):
                return name
    return OTHER


def index(cards):
    """{unit: {topic: [cards sorted A-Z]}}, units and topics in course order."""
    result = {}
    for unit, _, rules in subject.current().units:
        topics = {name: [] for name, _ in rules}
        topics[OTHER] = []
        for card in cards:
            if card["topic"] == unit and is_key_term(card):
                topics[topic_of(card)].append(card)
        result[unit] = {name: sorted(found, key=lambda c: c["term"].lower())
                        for name, found in topics.items() if found}
    return result


def search(cards, text):
    """Key terms whose term or definition contains the text (any case)."""
    text = text.strip().lower()
    if not text:
        return []
    return sorted((c for c in cards if is_key_term(c) and
                   (text in c["term"].lower() or text in c["definition"].lower())),
                  key=lambda c: (text not in c["term"].lower(), c["term"].lower()))
