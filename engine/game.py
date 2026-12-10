"""Game parts that don't need a window, so they are easy to test:

  - the topic map: stars for each topic, and where each level sits on the map
  - the sorting game: put each statement in the right "bin"
    (e.g. which command word an exam answer was written for)

The screens that draw these are in gui.py (show_map, start_sorter).
"""
import random

# ---------------------------------------------------------------------------
# topic map
# ---------------------------------------------------------------------------

# The three stars a topic can earn, in order. Each one is earned on its own.
STAR_RULES = [
    "Explore: try at least half the topic",
    "Strong: 75% of your recent answers right",
    "Master: learn 80% of the topic",
]


def topic_stars(row):
    """0 to 3 stars for one topic. row is one row of Progress.topic_report()."""
    total = row["total"]
    stars = 0
    if total and row["seen"] * 2 >= total:          # seen at least half of it
        stars += 1
    if row["label"] == "Strong":                    # 75%+ of recent answers right
        stars += 1
    if total and row["mastered"] * 5 >= total * 4:  # 80%+ in box 4 or 5
        stars += 1
    return stars


def map_levels(rows, opt_in_topics=(), next_topic=None):
    """One level per topic, in course order, for the map screen.
    next_topic: the topic to suggest next (it gets the "Next" marker)."""
    levels = []
    for number, row in enumerate(rows, start=1):
        total = row["total"]
        levels.append({
            "number": number,
            "topic": row["topic"],
            "stars": topic_stars(row),
            "label": row["label"],                    # "Strong", "Needs work"...
            "seen": row["seen"] / total if total else 0.0,   # 0 to 1
            "seen_text": f"{row['seen']}/{total} seen",
            "bonus": row["topic"] in opt_in_topics,   # e.g. Exam Skills
            "next": row["topic"] == next_topic,
        })
    return levels


def map_positions(count, width, per_row=4, row_height=170, top=70, margin=110):
    """Where each level's circle goes: a winding path, like a game map.
    Row 1 goes left to right, row 2 right to left, and so on.
    Returns a list of (x, y) centres."""
    per_row = max(1, min(per_row, count))
    gap = (width - 2 * margin) / (per_row - 1) if per_row > 1 else 0
    positions = []
    for i in range(count):
        row, place = divmod(i, per_row)
        if row % 2 == 1:                 # every second row runs backwards
            place = per_row - 1 - place
        x = width / 2 if per_row == 1 else margin + place * gap
        positions.append((round(x), top + row * row_height))
    return positions


def map_path(positions, bend=90):
    """The points of the road that joins the levels. Where the road drops to
    the next row, it swings out to the side first, so it doesn't run through
    the name written under a level."""
    points = []
    for i, (x, y) in enumerate(positions):
        points.append((x, y))
        if i + 1 < len(positions) and positions[i + 1][1] != y:   # next level is a row down
            going_right = i == 0 or positions[i - 1][0] <= x
            side = bend if going_right else -bend
            next_y = positions[i + 1][1]
            points += [(x + side, y), (x + side, next_y)]
    return points


# ---------------------------------------------------------------------------
# sorting game
# ---------------------------------------------------------------------------

ROUND_SIZE = 10


class SortRound:
    """One round of the sorting game.

    sorter: the subject's sorter settings (subject.current().sorter), e.g.
        {"title": ..., "bins": [{"name": "Explain", "tip": ...}],
         "items": [{"id": ..., "text": ..., "answer": "Explain", "why": ...}]}
    Statements he got wrong before come first, then ones he hasn't seen,
    then the rest. Every answer is saved straight away.
    """

    def __init__(self, sorter, progress, size=ROUND_SIZE, rng=None):
        self.sorter = sorter
        self.progress = progress
        rng = rng or random.Random()
        self.tips = {b["name"]: b.get("tip", "") for b in sorter["bins"]}

        missed, unseen, rest = [], [], []
        for item in sorter["items"]:
            state = progress.sort_item(item["id"])
            if state is None:
                unseen.append(item)
            elif state["wrong"] >= state["right"]:
                missed.append(item)
            else:
                rest.append(item)
        for group in (missed, unseen, rest):
            rng.shuffle(group)
        self.queue = (missed + unseen + rest)[:max(1, size)]

        self.index = 0
        self.got = 0
        self.combo = 0          # right answers in a row
        self.best_combo = 0     # longest run this round
        self.missed = []        # statements he got wrong (for the summary)
        self.finished = False
        self.new_best = False

    def current(self):
        """The statement to sort now, or None when the round is over."""
        return self.queue[self.index] if self.index < len(self.queue) else None

    def position_text(self):
        return f"{min(self.index + 1, len(self.queue))} of {len(self.queue)}"

    def fraction_done(self):
        return self.index / len(self.queue)

    def answer(self, bin_name):
        """He picked a bin. Returns what the screen needs to show."""
        item = self.current()
        correct = bin_name == item["answer"]
        if correct:
            self.got += 1
            self.combo += 1
            self.best_combo = max(self.best_combo, self.combo)
        else:
            self.combo = 0
            self.missed.append(f"{short(item['text'])}  ->  {item['answer']}")
        self.progress.record_sort(item["id"], correct)
        self.progress.save()
        self.index += 1
        return {
            "correct": correct,
            "answer": item["answer"],
            "why": item.get("why") or self.tips.get(item["answer"], ""),
            "combo": self.combo,
        }

    def finish(self):
        """End the round (at the end, or early). Safe to call twice."""
        done = self.index
        if not self.finished:
            self.finished = True
            if done:
                self.new_best = self.progress.record_sort_round(self.best_combo)
                self.progress.log_session("sort", self.sorter["title"], self.got, done,
                                          self.missed)
            self.progress.save()
        note = f"Best combo this round: {self.best_combo} in a row."
        if self.new_best:
            note += "  NEW PERSONAL BEST!"
        return {"mode": "sort", "got": self.got, "out_of": done, "missed": list(self.missed),
                "note": note}


def short(text, length=70):
    """Shorten a long statement for lists, e.g. 'I chose the PPW because...'."""
    text = " ".join(text.split())
    return text if len(text) <= length else text[:length - 3].rstrip() + "..."
