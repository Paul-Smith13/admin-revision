"""The subject being revised: everything that changes from one course to another.

A subject is a folder inside subjects/ (see CLAUDE.md for a full example):

    subjects/<folder>/
        subject.json            title, exam date, topics, links, encouragement... (needed)
        questions/              flashcards.json, mcqs.json, exam_questions.json (needed)
        marking.json            command words and words to ignore when marking (optional)
        revision_topics.json    how key terms are sorted on the revision page (optional)
        sorter.json             a sorting game, e.g. "which command word?" (optional)
        tests/test_*.py         extra checks just for this subject (optional)

Only one subject is used at a time. use() loads it and the rest of the
engine reads it with current(), e.g. current().topics.
"""
import datetime
import json
import re
from pathlib import Path

# Used when subject.json doesn't give its own.
DEFAULT_ENCOURAGEMENT = [
    "Nice one. Every session moves weak cards up a box.",
    "Done! The ones you missed will come back first next time.",
    "Good work. Short and often beats one giant cram.",
]
DEFAULT_SEARCH_HINT = "Nothing found. Try a shorter word."


class SubjectError(Exception):
    """Raised when a subject folder is missing or one of its settings files is broken."""


class Subject:
    """Everything the engine needs to know about one subject, read from its folder."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.name = self.folder.name          # e.g. "higher_business"; names the save file
        self.questions_folder = self.folder / "questions"
        problems = []

        settings = _read_json(self.folder / "subject.json", needed=True)
        if not isinstance(settings, dict):
            raise SubjectError(f"{self.folder / 'subject.json'} must be a {{...}} of settings")
        self.title = str(settings.get("title", "")).strip()
        if not self.title:
            problems.append("subject.json: missing 'title'")

        # Topics, in the order they are shown. Every question uses one of these names.
        self.topics = settings.get("topics")
        if not isinstance(self.topics, list) or not self.topics:
            problems.append("subject.json: 'topics' must be a list of topic names")
            self.topics = []
        if len(set(self.topics)) != len(self.topics):
            problems.append("subject.json: a topic is listed twice")

        # Opt-in topics (e.g. "Exam Skills") are only practised when ticked on
        # their own: "All topics" sessions and "Weakest topic" leave them out.
        self.opt_in_topics = settings.get("opt_in_topics", [])
        for topic in self.opt_in_topics:
            if topic not in self.topics:
                problems.append(f"subject.json: opt-in topic '{topic}' is not in 'topics'")
        self.main_topics = [t for t in self.topics if t not in self.opt_in_topics]
        if self.topics and not self.main_topics:
            problems.append("subject.json: at least one topic must not be opt-in")

        # The countdown on the home screen. No exam_date = no countdown.
        self.exam_name = settings.get("exam_name", "exam")
        self.exam_date = None
        if settings.get("exam_date"):
            try:
                self.exam_date = datetime.date.fromisoformat(settings["exam_date"])
            except (TypeError, ValueError):
                problems.append("subject.json: 'exam_date' must look like 2027-05-14")
        self.after_exam_message = settings.get(
            "after_exam_message", f"{self.exam_name.capitalize()} done. Keep it ticking over.")

        self.encouragement = settings.get("encouragement") or DEFAULT_ENCOURAGEMENT
        self.search_hint = settings.get("search_hint", DEFAULT_SEARCH_HINT)
        # Flashcards whose term starts with one of these (e.g. "Spot it") are
        # quiz puzzles, so they stay off the revision page.
        self.not_key_terms = [p.lower() for p in settings.get("not_key_terms", [])]

        # Useful websites (e.g. the official course page), shown on the "Links"
        # screen: [{"name": ..., "url": "https://...", "note": ... (optional)}].
        self.links = []
        for link in settings.get("links", []):
            name = str(link.get("name", "")).strip() if isinstance(link, dict) else ""
            url = str(link.get("url", "")).strip() if isinstance(link, dict) else ""
            if not name or not url.startswith(("https://", "http://")):
                problems.append(f"subject.json: each link needs a 'name' and a 'url' "
                                f"starting https:// (problem with {link!r})")
                continue
            self.links.append({"name": name, "url": url, "note": str(link.get("note", ""))})

        marking = _read_json(self.folder / "marking.json") or {}
        self.command_words = {word.lower(): tip
                              for word, tip in marking.get("command_words", {}).items()}
        self.ignore_words = {w.lower() for w in marking.get("ignore_words", [])}

        rules = _read_json(self.folder / "revision_topics.json") or {}
        self.units = self._units(rules.get("units", []), problems)

        # The sorting game (None if the subject has no sorter.json).
        self.sorter = self._sorter(_read_json(self.folder / "sorter.json"), problems)

        if problems:
            raise SubjectError(f"Problems in the subject folder {self.folder}:\n- "
                               + "\n- ".join(problems))

    def _units(self, units, problems):
        """Revision page units, in topic order: [(topic, name on screen, [(group, regex)])].
        A topic with no rules is one unit whose terms all go in OTHER."""
        given = {}
        for unit in units:
            topic = unit.get("topic")
            if topic not in self.topics:
                problems.append(f"revision_topics.json: unknown topic '{topic}'")
                continue
            groups = []
            for group in unit.get("groups", []):
                try:
                    groups.append((group["name"], re.compile(group["pattern"], re.IGNORECASE)))
                except (KeyError, re.error) as err:
                    problems.append(f"revision_topics.json: bad group in '{topic}': {err}")
            given[topic] = (unit.get("name", topic), groups)
        return [(topic,) + given.get(topic, (topic, [])) for topic in self.topics]

    def _sorter(self, data, problems):
        """Check sorter.json. It looks like:
            {"title": "Command word sorter",
             "instructions": "Which command word was this answer written for?",
             "bins": [{"name": "Explain", "tip": "cause and effect..."}, ...],
             "items": [{"id": "S01", "text": "...", "answer": "Explain",
                        "why": "(optional) why it's that bin"}, ...]}
        Returns the settings, or None if the file isn't there."""
        if data is None:
            return None
        where = "sorter.json"
        if not isinstance(data, dict):
            problems.append(f"{where} must be a {{...}} of settings")
            return None
        title = str(data.get("title", "")).strip()
        if not title:
            problems.append(f"{where}: missing 'title'")
        bins = data.get("bins")
        if not isinstance(bins, list) or not 2 <= len(bins) <= 9:
            problems.append(f"{where}: 'bins' must be a list of 2 to 9 bins (keys 1-9)")
            bins = []
        names = [str(b.get("name", "")).strip() if isinstance(b, dict) else "" for b in bins]
        if "" in names:
            problems.append(f"{where}: every bin needs a 'name'")
        if len(set(names)) != len(names):
            problems.append(f"{where}: a bin name is used twice")
        items = data.get("items")
        if not isinstance(items, list) or len(items) < 4:
            problems.append(f"{where}: 'items' must be a list of at least 4 statements")
            items = []
        ids = set()
        for item in items:
            label = f"{where} item {item.get('id', '(no id)') if isinstance(item, dict) else item!r}"
            if not isinstance(item, dict):
                problems.append(f"{label}: must be a {{...}}")
                continue
            for field in ("id", "text", "answer"):
                if not str(item.get(field, "")).strip():
                    problems.append(f"{label}: missing '{field}'")
            if item.get("answer") and item["answer"] not in names:
                problems.append(f"{label}: answer '{item['answer']}' is not one of the bins")
            if item.get("id") in ids:
                problems.append(f"{label}: id used twice")
            ids.add(item.get("id"))
        return {
            "title": title,
            "instructions": str(data.get("instructions") or "Which one does this belong to?"),
            "bins": [{"name": n, "tip": str(b.get("tip", ""))} for n, b in zip(names, bins)],
            "items": items,
        }

    def __repr__(self):
        return f"Subject({self.name!r})"


def _read_json(path, needed=False):
    if not path.exists():
        if needed:
            raise SubjectError(f"Missing file: {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise SubjectError(f"Typo in {path.name} near line {err.lineno}: {err.msg}")


def find(folder):
    """Every subject folder (one with a subject.json) inside folder, A-Z."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if (p / "subject.json").is_file())


_current = None


def use(folder):
    """Load a subject (a folder, or an already-loaded Subject) and make it the current one."""
    global _current
    _current = folder if isinstance(folder, Subject) else Subject(folder)
    return _current


def current():
    if _current is None:
        raise SubjectError("No subject loaded yet: call subject.use(folder) first.")
    return _current
