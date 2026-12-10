"""Loads a subject's question files (subjects/<folder>/questions/) and checks them for mistakes.

There are three files, all JSON (a list of {...} entries):

flashcards.json      {"id", "topic", "term", "definition",
                      "example" (optional), "funny" (optional)}
mcqs.json            {"id", "topic", "question", "options" (4 strings),
                      "answer" (index 0-3 of the right option), "explain",
                      "example" (optional), "funny" (optional)}

"example" is a serious example he could write in an exam. It is always shown.
"funny" is a jokey example. It only shows when "Funny examples" is switched on.
exam_questions.json  {"id", "topic", "question", "marks", "source",
                      "points": [{"point", "develop" (optional)}],
                      "must" (optional reminder, e.g. "1 advantage and 1 disadvantage")}

To add a question, copy an existing entry, give it a NEW id and edit it.
Then run the tests: they will tell you if you made a typo.
"""
import json
import random
from pathlib import Path

from . import subject

# Each kind of question can be split over several files: every file whose
# name starts with the prefix is loaded, e.g. flashcards.json AND
# flashcards_extra.json. The first file of each kind must exist.
FILES = {
    "flashcards": "flashcards",
    "mcqs": "mcqs",
    "exam": "exam_questions",
}


class ContentError(Exception):
    """Raised when a question file is missing or broken."""


def load_bank(data_folder=None):
    """Read all three question files. Returns {"flashcards": [...], "mcqs": [...], "exam": [...]}.
    data_folder: where they are (default: the current subject's questions folder)."""
    folder = Path(data_folder) if data_folder else subject.current().questions_folder
    bank = {}
    for key, prefix in FILES.items():
        main_file = folder / f"{prefix}.json"
        if not main_file.exists():
            raise ContentError(f"Missing question file: {main_file}")
        # The main file first, then any extras (e.g. flashcards_extra.json) in name order.
        paths = [main_file] + sorted(folder.glob(f"{prefix}_*.json"))
        bank[key] = []
        for path in paths:
            try:
                bank[key] += json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as err:
                # err.lineno tells you which line of the file has the typo.
                raise ContentError(f"Typo in {path.name} near line {err.lineno}: {err.msg}")
    problems = validate_bank(bank)
    if problems:
        raise ContentError("Problems in the question files:\n- " + "\n- ".join(problems[:15]))
    return bank


def validate_bank(bank):
    """Check every entry. Returns a list of problems (an empty list means all fine)."""
    problems = []
    seen_ids = set()
    topics = subject.current().topics

    def check_common(entry, kind, required):
        label = f"{kind} {entry.get('id', '(no id)')}"
        for field in required:
            value = entry.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                problems.append(f"{label}: missing '{field}'")
        if entry.get("topic") not in topics:
            problems.append(f"{label}: unknown topic '{entry.get('topic')}'")
        if entry.get("id") in seen_ids:
            problems.append(f"{label}: id used twice")
        seen_ids.add(entry.get("id"))
        return label

    for card in bank.get("flashcards", []):
        check_common(card, "flashcard", ["id", "topic", "term", "definition"])

    for q in bank.get("mcqs", []):
        label = check_common(q, "mcq", ["id", "topic", "question", "explain"])
        options = q.get("options", [])
        if len(options) != 4:
            problems.append(f"{label}: needs exactly 4 options")
        elif len(set(o.strip().lower() for o in options)) != 4:
            problems.append(f"{label}: two options are the same")
        if not isinstance(q.get("answer"), int) or not 0 <= q.get("answer", -1) < len(options):
            problems.append(f"{label}: 'answer' must be 0, 1, 2 or 3")

    for q in bank.get("exam", []):
        label = check_common(q, "exam", ["id", "topic", "question", "source"])
        if not isinstance(q.get("marks"), int) or not 1 <= q.get("marks", 0) <= 8:
            problems.append(f"{label}: 'marks' must be a whole number from 1 to 8")
        points = q.get("points", [])
        if not points:
            problems.append(f"{label}: needs at least one marking point")
        for p in points:
            if not str(p.get("point", "")).strip():
                problems.append(f"{label}: a marking point is empty")

    # Each topic needs at least 4 flashcards so made-up multiple choice
    # questions always have 3 wrong answers to choose from.
    for topic in topics:
        count = sum(1 for c in bank.get("flashcards", []) if c.get("topic") == topic)
        if 0 < count < 4:
            problems.append(f"topic '{topic}' has only {count} flashcards (need 4+)")
    return problems


def in_topic(entries, topic):
    """Filter a list of questions by topic.
    topic can be None (all topics), one topic name, or a list of topic names."""
    if topic is None:
        return list(entries)
    wanted = {topic} if isinstance(topic, str) else set(topic)
    return [e for e in entries if e["topic"] in wanted]


def card_to_mcq(card, all_cards, rng=random):
    """Turn a flashcard into a multiple choice question.

    Half the time: "Which term matches this definition?"
    Otherwise:     "What does <term> mean?"
    The 3 wrong answers come from other cards in the same topic, so they
    are believable. The question keeps the card's id, so getting it right
    or wrong counts towards that flashcard.
    """
    others = [c for c in all_cards if c["topic"] == card["topic"] and c["id"] != card["id"]]
    if len(others) < 3:  # tiny topic: borrow wrong answers from anywhere
        others = [c for c in all_cards if c["id"] != card["id"]]
    ask_for_term = rng.random() < 0.5
    field = "term" if ask_for_term else "definition"

    wrong = []
    for other in rng.sample(others, len(others)):
        text = other[field]
        if text != card[field] and text not in wrong:
            wrong.append(text)
        if len(wrong) == 3:
            break

    options = wrong + [card[field]]
    rng.shuffle(options)
    if ask_for_term:
        question = f"Which term matches this definition?\n\n\"{card['definition']}\""
    else:
        question = f"What does \"{card['term']}\" mean?"
    return {
        "id": card["id"],
        "topic": card["topic"],
        "term": card["term"],
        "question": question,
        "options": options,
        "answer": options.index(card[field]),
        "explain": f"{card['term']}: {card['definition']}",
        "example": card.get("example", ""),   # the serious, exam-ready example
        "funny": card.get("funny", ""),
    }
