"""Saves his answers to save/<subject>/progress.json and works out strong and weak topics.

What is saved (you can open progress.json in Notepad to look):

    "items":   one entry per flashcard / multiple choice question:
               {"box": 1-5, "right": n, "wrong": n, "last": date, "due": date}
    "recent":  per topic, his last 30 answers as 1 (right) or 0 (wrong)
    "exam":    per exam question: best mark, last mark, marks available, attempts
    "sessions": a log of every finished practice session
    "days":    how many questions he answered on each date (for the streak)
    "sorter":  the sorting game: right/wrong per statement and his best combo
    "settings": e.g. whether funny examples are switched on
"""
import datetime
import json
import os
import shutil
from pathlib import Path

from . import config, subject

SAVE_VERSION = 1


def _empty():
    return {
        "version": SAVE_VERSION,
        "items": {},
        "recent": {},
        "exam": {},
        "sessions": [],
        "days": {},
        "sorter": {"items": {}, "best_combo": 0},
        "settings": {"funny": True},
    }


class Progress:
    def __init__(self, path=None, today=None):
        """path: where to save. today: a function returning today's date
        (the tests pass a fake one so they can pretend days have passed)."""
        self.path = Path(path) if path else config.progress_file(subject.current().name)
        self._today = today or datetime.date.today
        self.data = self._load()

    # ---------- loading and saving ----------

    def _load(self):
        """Load the save file. A missing file means a fresh start.
        A broken file is copied to progress.broken-<time>.json (so nothing
        is lost) and he starts fresh, instead of the app crashing."""
        if not self.path.exists():
            return _empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not a dictionary")
        except (ValueError, OSError):
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = self.path.with_name(f"progress.broken-{stamp}.json")
            try:
                shutil.copy(self.path, backup)
            except OSError:
                pass
            return _empty()
        # Fill in anything missing (e.g. a save from an older version).
        fresh = _empty()
        for key, value in fresh.items():
            data.setdefault(key, value)
        for key, value in fresh["settings"].items():
            data["settings"].setdefault(key, value)
        return data

    def save(self):
        """Write to a temporary file first, then swap it in. If the computer
        dies half-way through saving, the old save file is still intact."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        os.replace(temp, self.path)

    # ---------- small helpers ----------

    def today(self):
        return self._today()

    def setting(self, name, default=None):
        return self.data["settings"].get(name, default)

    def set_setting(self, name, value):
        self.data["settings"][name] = value
        self.save()

    def item(self, item_id):
        """Progress for one question, or None if he has never seen it."""
        return self.data["items"].get(item_id)

    def is_due(self, item_id):
        state = self.item(item_id)
        if state is None:
            return True
        return datetime.date.fromisoformat(state["due"]) <= self.today()

    # ---------- recording answers ----------

    def record_answer(self, item_id, topic, correct):
        """Flashcard or multiple choice answer. Moves the card between boxes."""
        today = self.today()
        state = self.data["items"].setdefault(
            item_id, {"box": 1, "right": 0, "wrong": 0, "last": None, "due": None})
        if correct:
            state["right"] += 1
            state["box"] = min(5, state["box"] + 1)
        else:
            state["wrong"] += 1
            state["box"] = 1
        state["last"] = today.isoformat()
        wait = config.BOX_WAIT_DAYS[state["box"]]
        state["due"] = (today + datetime.timedelta(days=wait)).isoformat()
        self._remember(topic, 1 if correct else 0)

    def record_exam(self, question_id, topic, got, out_of):
        """Self-marked exam answer, e.g. got=3 out_of=4."""
        state = self.data["exam"].setdefault(
            question_id, {"best": 0, "last": 0, "out_of": out_of, "attempts": 0})
        state["attempts"] += 1
        state["last"] = got
        state["best"] = max(state["best"], got)
        state["out_of"] = out_of
        state["date"] = self.today().isoformat()
        # Counts towards topic strength as a fraction (3/4 = 0.75).
        self._remember(topic, round(got / out_of, 2) if out_of else 0)

    def _remember(self, topic, score):
        recent = self.data["recent"].setdefault(topic, [])
        recent.append(score)
        del recent[:-config.RECENT_ANSWERS_PER_TOPIC]  # keep only the newest 30
        self._count_today()

    def _count_today(self):
        """One more answer today (this is what keeps the streak going)."""
        day = self.today().isoformat()
        self.data["days"][day] = self.data["days"].get(day, 0) + 1

    # ---------- the sorting game ----------

    def sort_item(self, item_id):
        """{"right": n, "wrong": n} for one sorting-game statement, or None if never seen."""
        return self.data["sorter"]["items"].get(item_id)

    def record_sort(self, item_id, correct):
        """One statement sorted. It counts towards the streak like any other answer."""
        state = self.data["sorter"]["items"].setdefault(item_id, {"right": 0, "wrong": 0})
        state["right" if correct else "wrong"] += 1
        self._count_today()

    def record_sort_round(self, best_combo):
        """Keep his longest combo ever. Returns True if this round beat it."""
        if best_combo > self.data["sorter"]["best_combo"]:
            self.data["sorter"]["best_combo"] = best_combo
            return True
        return False

    def log_session(self, mode, topic, correct, total, missed):
        self.data["sessions"].append({
            "date": self.today().isoformat(),
            "mode": mode,
            "topic": topic or "All topics",
            "correct": correct,
            "total": total,
            "missed": missed,
        })
        del self.data["sessions"][:-200]  # keep the newest 200

    # ---------- reports ----------

    def answered_today(self):
        return self.data["days"].get(self.today().isoformat(), 0)

    def streak(self):
        """Days in a row (up to today) with at least one answer.
        If he hasn't practised yet today, yesterday's streak still counts."""
        day = self.today()
        if self.data["days"].get(day.isoformat(), 0) == 0:
            day -= datetime.timedelta(days=1)
        count = 0
        while self.data["days"].get(day.isoformat(), 0) > 0:
            count += 1
            day -= datetime.timedelta(days=1)
        return count

    def topic_report(self, bank):
        """One row per topic, used by the home and progress screens."""
        rows = []
        for topic in subject.current().topics:
            card_ids = [c["id"] for c in bank["flashcards"] if c["topic"] == topic]
            mcq_ids = [q["id"] for q in bank["mcqs"] if q["topic"] == topic]
            exam_qs = [q for q in bank["exam"] if q["topic"] == topic]
            all_ids = card_ids + mcq_ids

            seen = [i for i in all_ids if self.item(i)]
            mastered = [i for i in seen if self.item(i)["box"] >= config.MASTERED_BOX]
            recent = self.data["recent"].get(topic, [])
            accuracy = sum(recent) / len(recent) if recent else None

            exam_got = sum(self.data["exam"][q["id"]]["best"] for q in exam_qs
                           if q["id"] in self.data["exam"])
            exam_tried = sum(q["marks"] for q in exam_qs if q["id"] in self.data["exam"])

            # Weak cards: seen, and wrong more often than right, or stuck in box 1.
            weak = [i for i in seen
                    if self.item(i)["box"] == 1 or self.item(i)["wrong"] > self.item(i)["right"]]

            rows.append({
                "topic": topic,
                "total": len(all_ids),
                "seen": len(seen),
                "mastered": len(mastered),
                "accuracy": accuracy,
                "answers": len(recent),
                "exam_got": exam_got,
                "exam_tried": exam_tried,
                "exam_total": len(exam_qs),
                "exam_done": sum(1 for q in exam_qs if q["id"] in self.data["exam"]),
                "weak_ids": weak,
                "label": strength_label(accuracy, len(recent)),
                "score": topic_score(accuracy, len(seen), len(all_ids)),
            })
        return rows

    def weakest_topics(self, bank, how_many=2, include_opt_in=False):
        """The topics most in need of practice. Opt-in topics (e.g. Exam Skills)
        are left out unless include_opt_in is True."""
        opt_in = set(subject.current().opt_in_topics)
        rows = [r for r in self.topic_report(bank)
                if include_opt_in or r["topic"] not in opt_in]
        rows.sort(key=lambda r: r["score"])
        return [r["topic"] for r in rows[:how_many]]


def strength_label(accuracy, answers):
    if answers < 5:
        return "Not started" if answers == 0 else "Just started"
    if accuracy >= 0.75:
        return "Strong"
    if accuracy >= 0.5:
        return "Getting there"
    return "Needs work"


def topic_score(accuracy, seen, total):
    """0 to 1. Mixes how accurate he is with how much of the topic he has covered,
    so a topic he has never tried counts as weak, not strong."""
    if total == 0:
        return 1.0
    coverage = seen / total
    return 0.7 * (accuracy or 0) + 0.3 * coverage
