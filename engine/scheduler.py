"""Decides which questions to ask in a session.

Order of priority:
  1. Questions he got wrong last time (box 1)  <- weakest first
  2. Questions he has never seen
  3. Other questions that are due for review
  4. Everything else (already learned, not due yet)

Inside each group the order is shuffled, so two sessions in a row
don't ask the same questions in the same order (a bug in the old quiz).
"""
import random


def choose(entries, progress, how_many, rng=random):
    """Pick up to how_many entries (each has an "id"). No repeats."""
    groups = {1: [], 2: [], 3: [], 4: []}
    for entry in entries:
        state = progress.item(entry["id"])
        if state is None:
            groups[2].append(entry)
        elif progress.is_due(entry["id"]) and state["box"] == 1:
            groups[1].append(entry)
        elif progress.is_due(entry["id"]):
            groups[3].append(entry)
        else:
            groups[4].append(entry)

    chosen = []
    for number in (1, 2, 3, 4):
        group = groups[number]
        rng.shuffle(group)
        if number == 4:
            # Not due yet: the ones due soonest come first.
            group.sort(key=lambda e: progress.item(e["id"])["due"])
        chosen.extend(group)
    return chosen[:how_many]


def choose_exam(questions, progress, how_many, rng=random):
    """Exam questions: never tried first, then the ones he scored lowest on."""
    def priority(q):
        state = progress.data["exam"].get(q["id"])
        if state is None:
            return (0, rng.random())
        return (1, state["best"] / max(1, state["out_of"]), rng.random())
    return sorted(questions, key=priority)[:how_many]
