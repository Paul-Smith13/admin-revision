"""One practice session: a list of questions, his answers and his score.

The window (gui.py) asks the session for the current question, shows it,
and tells the session whether he got it right. The session saves progress
after every answer, so closing the window half-way loses nothing.

Each question in a session is a dict:
    {"kind": "flashcard" | "mcq" | "exam", "id": ..., "topic": ..., "data": {...}}
"""
import random

from . import content, scheduler, subject

MODES = {
    "mixed": "Quick mix (flashcards + multiple choice)",
    "flashcards": "Flashcards",
    "mcq": "Multiple choice",
    "exam": "Exam questions",
}

RETRY_GAP = 3  # a wrong answer comes back this many questions later (once)


MAX_SIZE = 200  # most questions allowed in one session


def topics_label(topic):
    """How a topic choice is shown on screen and in the session log."""
    if topic is None:
        return "All topics"
    if isinstance(topic, str):
        return topic
    subj = subject.current()
    topic = [t for t in subj.topics if t in set(topic)]  # course order
    if topic == subj.main_topics:
        return "All topics"
    if topic == subj.topics:
        return "All topics + " + ", ".join(subj.opt_in_topics)
    return ", ".join(topic)


def available(bank, mode, topic=None):
    """How many different questions a session with these choices could use."""
    if mode == "exam":
        return len(content.in_topic(bank["exam"], topic))
    cards, mcqs = _cards_and_mcqs(bank, topic, None)
    return len(cards) if mode == "flashcards" else len(cards) + len(mcqs)


def _cards_and_mcqs(bank, topic, only_ids):
    cards = content.in_topic(bank["flashcards"], topic)
    mcqs = content.in_topic(bank["mcqs"], topic)
    # Opt-in topics (e.g. "Exam Skills") are only included when he picks them,
    # so that "All topics" sessions are about the course content.
    if topic is None:
        opt_in = set(subject.current().opt_in_topics)
        cards = [c for c in cards if c["topic"] not in opt_in]
        mcqs = [q for q in mcqs if q["topic"] not in opt_in]
    # The revision page can ask for a quiz on just the cards it is showing.
    if only_ids is not None:
        cards = [c for c in cards if c["id"] in only_ids]
        mcqs = [q for q in mcqs if q["id"] in only_ids]
    return cards, mcqs


def build(bank, progress, mode, topic=None, size=10, rng=None, only_ids=None):
    """Make a new Session.
    topic: None (all topics), one topic name, or a list of topic names.
    size: how many questions (1 to MAX_SIZE).
    only_ids: if given, only use flashcards/questions with these ids.
    Returns None if there are no questions for that choice."""
    rng = rng or random.Random()
    size = max(1, min(int(size), MAX_SIZE))
    cards, mcqs = _cards_and_mcqs(bank, topic, only_ids)

    questions = []
    if mode == "flashcards":
        for card in scheduler.choose(cards, progress, size, rng):
            questions.append(_q("flashcard", card))
    elif mode == "mcq":
        # Hand-written questions + questions made from flashcards.
        for entry in scheduler.choose(mcqs + cards, progress, size, rng):
            if "term" in entry:
                entry = content.card_to_mcq(entry, bank["flashcards"], rng)
            questions.append(_q("mcq", entry))
    elif mode == "mixed":
        for entry in scheduler.choose(mcqs + cards, progress, size, rng):
            if "term" in entry and rng.random() < 0.5:
                questions.append(_q("flashcard", entry))
            elif "term" in entry:
                questions.append(_q("mcq", content.card_to_mcq(entry, bank["flashcards"], rng)))
            else:
                questions.append(_q("mcq", entry))
    elif mode == "exam":
        exam = content.in_topic(bank["exam"], topic)
        for q in scheduler.choose_exam(exam, progress, size, rng):
            questions.append(_q("exam", q))
    else:
        raise ValueError(f"unknown mode {mode!r}")

    if not questions:
        return None
    new = Session(questions, progress, mode, topic)
    new.only_ids = only_ids  # so "Go again" repeats the same choice
    return new


def _q(kind, data):
    return {"kind": kind, "id": data["id"], "topic": data["topic"], "data": data}


class Session:
    def __init__(self, questions, progress, mode, topic):
        self.queue = list(questions)
        self.progress = progress
        self.mode = mode
        self.topic = topic
        self.first_go = len(questions)  # number of different questions
        self.done = 0                   # answers given (including retries)
        self.correct = 0                # right first time
        self.marks = 0                  # exam marks gained
        self.marks_available = 0
        self.missed = []                # terms/questions he got wrong
        self.retried = set()
        self.finished = False
        self.only_ids = None

    # ----- reading -----

    def current(self):
        return self.queue[0] if self.queue else None

    def is_retry(self):
        q = self.current()
        return q is not None and q["id"] in self.retried

    def position_text(self):
        total = self.done + len(self.queue)
        return f"Question {self.done + 1} of {total}"

    def fraction_done(self):
        total = self.done + len(self.queue)
        return self.done / total if total else 1.0

    # ----- answering -----

    def answer(self, correct):
        """Flashcard or multiple choice: correct is True/False."""
        q = self.queue.pop(0)
        self.done += 1
        if q["id"] in self.retried:
            # Second go at a missed question: practice only, not recorded again.
            pass
        else:
            self.progress.record_answer(q["id"], q["topic"], correct)
            if correct:
                self.correct += 1
            else:
                self.missed.append(_name(q))
                self.retried.add(q["id"])
                self.queue.insert(min(RETRY_GAP, len(self.queue)), q)
        self._after_answer()

    def answer_exam(self, got):
        q = self.queue.pop(0)
        self.done += 1
        out_of = q["data"]["marks"]
        got = max(0, min(got, out_of))
        self.progress.record_exam(q["id"], q["topic"], got, out_of)
        self.marks += got
        self.marks_available += out_of
        if got * 2 < out_of:  # less than half marks
            self.missed.append(_name(q))
        else:
            self.correct += 1
        self._after_answer()

    def skip(self):
        """Move the current question to the end without marking it."""
        if len(self.queue) > 1:
            self.queue.append(self.queue.pop(0))

    def _after_answer(self):
        if not self.queue:
            self.finish()
        else:
            self.progress.save()

    def finish(self):
        """Ends the session early or at the end. Safe to call twice."""
        if self.finished:
            return self.summary()
        self.finished = True
        result = self.summary()
        if self.done:
            self.progress.log_session(self.mode, topics_label(self.topic), result["got"],
                                      result["out_of"], result["missed"])
        self.progress.save()
        return result

    def _retries_left(self):
        return sum(1 for q in self.queue if q["id"] in self.retried)

    def summary(self):
        """got/out_of = marks for exam sessions, otherwise right-first-time
        out of different questions answered (second goes don't count)."""
        if self.mode == "exam":
            return {"mode": "exam", "got": self.marks, "out_of": self.marks_available,
                    "missed": list(self.missed)}
        second_goes_done = len(self.retried) - self._retries_left()
        return {"mode": self.mode, "got": self.correct,
                "out_of": self.done - second_goes_done, "missed": list(self.missed)}


def _name(q):
    """A short name for the summary screen's "revise these" list."""
    data = q["data"]
    if "term" in data:  # flashcard, or multiple choice made from a flashcard
        return data["term"]
    text = data["question"].replace("\n", " ")
    return text if len(text) <= 90 else text[:87] + "..."
