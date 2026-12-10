"""Helps with exam questions: command word tips and suggested ticks.

The app can't really mark an exam answer, so he marks himself against the
marking scheme. To make that quicker, suggest_ticks() pre-ticks the
marking points his typed answer seems to mention. He can untick or tick
anything before saving, so it is a helper, not the final say.
"""
import re

from . import subject

# Little words that don't help decide what an answer is about. A subject can
# add its own in marking.json ("ignore_words"), e.g. "business" for Business.
STOPWORDS = set("""
a an the and or but if so as of to in on at by for from with without into onto
is are was were be been being it its this that these those there their they them
can could may might will would should must have has had do does did not no
which who whom whose what when where why how than then also more most less very
eg e.g example such other some any all each every own make makes made able
""".split())


def command_tip(question_text):
    """Find the first command word (Describe, Explain...) and return its tip.
    Searches the whole question, because some start with a scenario sentence.
    The words and tips come from the subject's marking.json."""
    tips = subject.current().command_words
    for word in re.findall(r"[a-z]+", question_text.lower()):
        if word in tips:
            return tips[word]
    return ""


def key_words(text):
    """The meaningful words in some text, cut to their first 5 letters
    so that 'inventory'/'inventories' or 'motivate'/'motivated' match."""
    words = re.findall(r"[a-z]+", text.lower())
    ignore = STOPWORDS | subject.current().ignore_words
    return {w[:5] for w in words if len(w) >= 4 and w not in ignore}


def suggest_ticks(answer, points):
    """For each marking point, guess whether the answer covers it.

    points is a list of strings. Returns a list of True/False.
    A point counts as covered when at least half of its key words appear in
    the answer (and at least 2 of them, unless the point only has 1).
    """
    answer_words = key_words(answer)
    ticks = []
    for point in points:
        words = key_words(point)
        overlap = len(words & answer_words)
        needed = min(len(words), max(2, (len(words) + 1) // 2))
        ticks.append(bool(words) and overlap >= needed)
    return ticks


def exam_score(ticks, max_marks):
    """Marks = number of ticked boxes, but never more than the question is worth."""
    return min(sum(1 for t in ticks if t), max_marks)


def checklist_lines(question):
    """Turn an exam question's points into the list of tick boxes shown on screen.

    Each point is one tick box (1 mark). If it has a development, that is a
    second tick box (+1 mark), shown indented underneath.
    """
    lines = []
    for p in question["points"]:
        lines.append({"text": p["point"], "develop": False})
        if p.get("develop"):
            lines.append({"text": p["develop"], "develop": True})
    return lines


def suggest_checklist_ticks(answer, lines):
    """suggest_ticks() for the checklist. A development can only be ticked
    if the point it develops is ticked too (that's how marking schemes work)."""
    ticks = suggest_ticks(answer, [line["text"] for line in lines])
    for i, line in enumerate(lines):
        if line["develop"] and i > 0 and not ticks[i - 1]:
            ticks[i] = False
    return ticks
