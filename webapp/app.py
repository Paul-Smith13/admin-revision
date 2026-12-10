"""The screens of the web version, written in Python.

How it works:
  - App keeps track of which screen is showing and what he has chosen.
  - render() returns the HTML for the current screen. main.py puts it on the page.
  - Buttons have data-act="name" (and sometimes data-arg="..."). When one is tapped,
    main.py calls app.act(name, arg), then render() again.
  - All the thinking (boxes, sessions, marking, the game) is the desktop app's engine:
    this file only decides what to show.

Nothing here needs a browser, so the tests can tap every button (tests/test_app.py).
"""
import html
import random

from engine import game, marking, revision, session as sessions
from webapp import storage


def esc(text):
    """Make text safe to put in HTML (so a < in a question can't break the page)."""
    return html.escape("" if text is None else str(text), quote=True)


def lines(text):
    """Like esc(), but keeps line breaks."""
    return esc(text).replace("\n", "<br>")


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


LABEL_CLASS = {"Strong": "strong", "Getting there": "getting", "Needs work": "weak"}


class App:
    def __init__(self, subject, bank, progress, rng=None):
        """subject: engine Subject (already passed to subject.use()). bank: the questions
        from content.load_bank(). progress: a WebProgress."""
        self.subject = subject
        self.bank = bank
        self.progress = progress
        self.rng = rng or random.Random()

        self.screen = "home"
        self.keep_scroll = False   # True: redraw without jumping back to the top
        self.keys = {}             # keyboard shortcuts on this screen: key -> (action, arg)
        self.chosen = set(subject.main_topics)
        self.size = 10
        self.message = ""          # a one-off note on the home screen
        self.notice = ""           # a one-off note on the "Move progress" screen
        self.shown_code = ""       # backup code shown on screen when copying isn't allowed

        self.session = None
        self.sort_round = None
        self.again = None          # what "Go again" does
        self.result = None         # the last summary
        self.flipped = False
        self.mcq = None            # {"q": question, "picked": n} after answering
        self.exam = None           # {"typed", "lines", "ticks"} after "Show marking scheme"
        self.sort = None           # {"item", "result", "position", "fraction"} after answering
        self.weakest_two = []

        self.revise_unit = None    # index into self.units
        self.revise_group = None
        self.search = ""
        found = revision.index(bank["flashcards"])
        self.units = [{"topic": unit, "name": name,
                       "groups": [{"name": g, "cards": cards} for g, cards in found[unit].items()]}
                      for unit, name in revision.units()]

    # =====================================================================
    # actions: what each button does
    # =====================================================================

    def act(self, name, arg=None, fields=None):
        """A button was tapped. fields: text typed on the page, e.g. {"answer": "..."}."""
        handler = getattr(self, "do_" + str(name), None)
        if handler is None:
            return
        self.keep_scroll = False
        handler(arg, fields or {})

    def key(self, key):
        """A key was pressed (on a laptop). Returns True if it did something."""
        if key not in self.keys:
            return False
        name, arg = self.keys[key]
        self.act(name, arg)
        return True

    # ----- home -----

    def do_home(self, arg, fields):
        self.session = None
        self.sort_round = None
        self.screen = "home"

    def do_quick(self, arg, fields):
        self.start("mixed", None, 10)

    def do_weakest(self, arg, fields):
        weakest = self.progress.weakest_topics(self.bank, 1)
        if weakest:
            self.start("mixed", weakest[0], 10)

    def do_topic(self, arg, fields):
        topic = self.subject.topics[int(arg)]
        self.chosen.symmetric_difference_update({topic})
        self.keep_scroll = True

    def do_all(self, arg, fields):
        self.chosen = set(self.subject.main_topics)
        self.keep_scroll = True

    def do_none(self, arg, fields):
        self.chosen = set()
        self.keep_scroll = True

    def do_size(self, arg, fields):
        self.set_size(arg)
        self.keep_scroll = True

    def set_size(self, value):
        try:
            n = int(str(value).strip())
        except ValueError:
            return
        if 1 <= n <= sessions.MAX_SIZE:
            self.size = n

    def do_mode(self, arg, fields):
        if "size" in fields:
            self.set_size(fields["size"])
        self.start(arg, "chosen")

    def set_funny(self, on):
        self.progress.set_setting("funny", bool(on))

    def funny_on(self):
        return self.progress.setting("funny", True) is not False

    # ----- sessions -----

    def start(self, mode, topic, size=None, only_ids=None):
        """topic: None = all topics, a topic name, a list of names, or "chosen"."""
        if topic == "chosen":
            topic = [t for t in self.subject.topics if t in self.chosen]
            if not topic:
                self.message = "Tick at least one topic first."
                self.screen = "home"
                self.keep_scroll = True
                return
        size = self.size if size is None else size
        new = sessions.build(self.bank, self.progress, mode, topic, size, self.rng, only_ids)
        if new is None:
            self.message = ("There are no exam questions for those topics. Try another mode."
                            if mode == "exam" else "No questions for that choice.")
            self.screen = "home"
            self.keep_scroll = True
            return
        self.session = new
        first_go = new.first_go
        self.again = lambda: self.start(mode, topic, first_go, only_ids)
        self.show_question()

    def show_question(self):
        self.flipped = False
        self.mcq = None
        self.exam = None
        if self.session.current() is None:
            self.show_summary(self.session.finish(), self.again)
        else:
            self.screen = "question"

    def do_stop(self, arg, fields):
        if self.session:
            self.show_summary(self.session.finish(), self.again)

    def do_flip(self, arg, fields):
        self.flipped = True
        self.keep_scroll = True

    def do_knew(self, arg, fields):
        self.session.answer(arg == "1")
        self.show_question()

    def do_option(self, arg, fields):
        if self.mcq:                       # one answer per question
            return
        q = self.session.current()
        picked = int(arg)
        self.mcq = {"q": q, "picked": picked, "head": self._head()}
        self.session.answer(picked == q["data"]["answer"])   # saved now; screen moves on at Next
        self.keep_scroll = True

    def do_next(self, arg, fields):
        self.show_question()

    def do_scheme(self, arg, fields):
        q = self.session.current()
        typed = str(fields.get("answer", "")).strip()
        checklist = marking.checklist_lines(q["data"])
        ticks = (marking.suggest_checklist_ticks(typed, checklist) if typed
                 else [False] * len(checklist))
        self.exam = {"typed": typed, "lines": checklist, "ticks": ticks}
        self.keep_scroll = True

    def set_tick(self, index, on):
        if self.exam:
            self.exam["ticks"][int(index)] = bool(on)

    def mark_text(self):
        q = self.session.current()
        got = marking.exam_score(self.exam["ticks"], q["data"]["marks"])
        return f"Your mark: {got} / {q['data']['marks']}"

    def do_saveexam(self, arg, fields):
        q = self.session.current()
        self.session.answer_exam(marking.exam_score(self.exam["ticks"], q["data"]["marks"]))
        self.show_question()

    def show_summary(self, result, again):
        self.result = result
        self.again = again
        self.result["encouragement"] = self.rng.choice(self.subject.encouragement)
        self.screen = "summary"

    def do_again(self, arg, fields):
        if self.again:
            self.again()
        else:
            self.do_home(arg, fields)

    # ----- other screens -----

    def do_progress(self, arg, fields):
        self.screen = "progress"

    def do_practise(self, arg, fields):
        topics = self.weakest_two
        if arg is not None and int(arg) < len(topics):
            self.start("mixed", topics[int(arg)], 10)

    def do_map(self, arg, fields):
        self.screen = "map"

    def do_links(self, arg, fields):
        self.screen = "links"

    def do_backup(self, arg, fields):
        self.notice = ""
        self.shown_code = ""
        self.screen = "backup"

    # ----- revise key terms -----

    def do_revise(self, arg, fields):
        self.revise_unit = None
        self.revise_group = None
        self.screen = "revise"

    def do_unit(self, arg, fields):
        self.revise_unit = int(arg)
        self.revise_group = None
        self.screen = "revise"

    def do_group(self, arg, fields):
        self.revise_group = int(arg)

    def do_reviseback(self, arg, fields):
        if self.revise_group is not None:
            self.revise_group = None
        elif self.revise_unit is not None:
            self.revise_unit = None
        else:
            self.do_home(arg, fields)

    def do_quizgroup(self, arg, fields):
        unit = self.units[self.revise_unit]
        cards = unit["groups"][self.revise_group]["cards"]
        self.start("mixed", unit["topic"], len(cards), [c["id"] for c in cards])

    def do_quizunit(self, arg, fields):
        unit = self.units[self.revise_unit]
        ids = [c["id"] for g in unit["groups"] for c in g["cards"]]
        self.start("mixed", unit["topic"], len(ids), ids)

    # ----- the sorting game -----

    def do_sorter(self, arg, fields):
        if self.subject.sorter:
            self.start_sorter()

    def start_sorter(self):
        self.sort_round = game.SortRound(self.subject.sorter, self.progress, rng=self.rng)
        self.sort = None
        self.screen = "sort"

    def do_bin(self, arg, fields):
        if self.sort:                      # one answer per statement
            return
        r = self.sort_round
        item, position, fraction = r.current(), r.position_text(), r.fraction_done()
        picked = self.subject.sorter["bins"][int(arg)]["name"]
        result = r.answer(picked)
        result["picked"] = picked
        self.sort = {"item": item, "result": result, "position": position, "fraction": fraction}
        self.keep_scroll = True

    def do_nextsort(self, arg, fields):
        self.sort = None
        if self.sort_round.current() is None:
            self.show_summary(self.sort_round.finish(), self.start_sorter)

    def do_stopsort(self, arg, fields):
        self.sort = None
        self.show_summary(self.sort_round.finish(), self.start_sorter)

    # ----- moving progress between devices -----

    def backup_code(self):
        return storage.to_backup_code(self.progress.data)

    def copied(self, worked):
        """main.py says whether copying the backup code worked."""
        if worked:
            self.notice = "Copied. Paste it into a note or message, then add it on your other device."
            self.shown_code = ""
        else:
            self.notice = ("Select all of the code below and copy it, "
                           "then paste it into a note or message.")
            self.shown_code = self.backup_code()

    def do_addcode(self, arg, fields):
        other = storage.from_backup_code(fields.get("code", ""))
        self.shown_code = ""
        if other is None:
            self.notice = "That doesn't look like a backup code. Copy the whole thing, starting with HADMIN1:"
            return
        self.progress.data = storage.merge_progress(self.progress.data, other)
        self.progress.save()
        self.notice = "Done. The progress from the code has been added to this device."

    # =====================================================================
    # drawing the screens
    # =====================================================================

    def render(self):
        self.keys = {}
        return getattr(self, "draw_" + self.screen)()

    def _status(self):
        return ('<p class="status">Progress is saved on this device. "Move progress" makes a '
                'backup code for another device.</p>')

    def _examples(self, data):
        out = ""
        if data.get("example"):
            out += f'<div class="example"><b>Exam-ready example</b>{lines(data["example"])}</div>'
        if data.get("funny") and self.funny_on():
            out += f'<div class="funny"><b>Funny version</b>{lines(data["funny"])}</div>'
        return out

    def countdown_text(self):
        """The same wording as the desktop app's countdown."""
        date, name = self.subject.exam_date, self.subject.exam_name
        name = name[:1].upper() + name[1:]   # "SQA exam" stays "SQA exam"
        if date is None:
            return ""
        days = (date - self.progress.today()).days
        when = f"{date:%A} {date.day} {date:%B}"
        if days > 1:
            return f"{name} in {days} days ({when})"
        if days == 1:
            return f"{name} is TOMORROW. Quick 10 then sleep!"
        if days == 0:
            return f"{name} is TODAY. You've got this."
        return self.subject.after_exam_message

    # ----- home -----

    def draw_home(self):
        p, subj = self.progress, self.subject
        streak = p.streak()
        weakest = p.weakest_topics(self.bank, 1)
        chosen = [t for t in subj.topics if t in self.chosen]
        if self.message:
            available = self.message
        elif not chosen:
            available = "Tick at least one topic."
        else:
            available = (f"Available: {sessions.available(self.bank, 'flashcards', chosen)} flashcards, "
                         f"{sessions.available(self.bank, 'mcq', chosen)} multiple choice, "
                         f"{sessions.available(self.bank, 'exam', chosen)} exam questions")
        self.message = ""

        buttons = ""
        if weakest:
            buttons += f'<button class="btn warn" data-act="weakest">Weakest: {esc(weakest[0])}</button>'
        buttons += '<button class="btn" data-act="revise">Revise key terms</button>'
        if subj.sorter:
            buttons += f'<button class="btn" data-act="sorter">Game: {esc(subj.sorter["title"])}</button>'
            self.keys["s"] = ("sorter", None)

        chips = "".join(
            f'<button class="chip" data-act="topic" data-arg="{i}" '
            f'aria-pressed="{"true" if t in self.chosen else "false"}">{esc(t)}</button>'
            for i, t in enumerate(subj.topics))
        sizes = "".join(
            f'<button class="chip" data-act="size" data-arg="{n}" '
            f'aria-pressed="{"true" if self.size == n else "false"}">{n}</button>'
            for n in (5, 10, 20, 50))
        modes = "".join(
            f'<button class="btn primary" data-act="mode" data-arg="{mode}">{label}</button>'
            for mode, label in (("flashcards", "Flashcards"), ("mcq", "Multiple choice"),
                                ("exam", "Exam questions"), ("mixed", "Mixed")))

        rows = ""
        for r in p.topic_report(self.bank):
            cls = LABEL_CLASS.get(r["label"], "none")
            width = round((r["accuracy"] or 0) * 100)
            rows += (f'<div class="trow"><span class="name">{esc(r["topic"])}</span>'
                     f'<span class="meter"><i class="m-{cls}" style="width:{width}%"></i></span>'
                     f'<span class="label l-{cls}">{esc(r["label"])}</span>'
                     f'<span class="seen">{r["seen"]}/{r["total"]} seen</span></div>')

        self.keys.update({"enter": ("quick", None), "r": ("revise", None),
                          "p": ("progress", None), "l": ("links", None), "m": ("map", None)})
        return f"""
<section class="band hero">
  <div class="hero-top">
    <h1>Higher Admin &amp; IT</h1>
    <label class="switch"><input type="checkbox" data-change="funny" {"checked" if self.funny_on() else ""}> Funny examples</label>
  </div>
  <p class="count">{esc(self.countdown_text())}</p>
  <div class="stats">
    <span><b>{streak}</b> day{"" if streak == 1 else "s"} streak</span>
    <span><b>{p.answered_today()}</b> answered today</span>
  </div>
  <button class="go" data-act="quick">Just start: Quick 10</button>
  <div class="hero-row">{buttons}</div>
</section>
<section class="band">
  <div class="card">
    <h2>Build your own session</h2>
    <div class="row" style="margin-bottom:10px"><span class="small muted grow">Tap topics to pick them.</span>
      <button class="btn small" data-act="all">All</button>
      <button class="btn small" data-act="none">None</button></div>
    <div class="chips">{chips}</div>
    <p class="small muted" style="margin-top:10px">{esc(available)}</p>
    <div class="row">
      <span>How many questions?</span>
      <input type="number" id="size" min="1" max="{sessions.MAX_SIZE}" value="{self.size}" data-input="size" aria-label="How many questions">
      {sizes}
    </div>
    <div class="row" style="margin-top:12px">{modes}</div>
  </div>
  <div class="card">
    <h2>How each topic is going</h2>
    <div class="topics">{rows}</div>
    <div class="row" style="margin-top:14px">
      <button class="btn" data-act="progress">Full progress report</button>
      <button class="btn" data-act="map">Topic map</button>
      <button class="btn" data-act="links">Official links</button>
      <button class="btn" data-act="backup">Move progress</button>
    </div>
  </div>
  {self._status()}
</section>"""

    # ----- questions -----

    def _head(self, title=None, stop="stop", fraction=None):
        s = self.session
        if title is None:
            q = s.current()
            title = f"{esc(q['topic'])} &nbsp;|&nbsp; {esc(s.position_text())}"
            if s.is_retry():
                title += " &nbsp;|&nbsp; Second go!"
            fraction = s.fraction_done()
        return (f'<div class="top"><span class="small muted">{title}</span>'
                f'<button class="btn small" data-act="{stop}">Stop and save</button></div>'
                f'<div class="bar"><i style="width:{round(fraction * 100)}%"></i></div>')

    def draw_question(self):
        if self.mcq:
            return self.draw_mcq(self.mcq["q"])
        q = self.session.current()
        return {"flashcard": self.draw_flashcard, "mcq": self.draw_mcq,
                "exam": self.draw_exam}[q["kind"]](q)

    def draw_flashcard(self, q):
        d = q["data"]
        out = (f'<section class="band">{self._head()}<div class="card">'
               f'<p class="small muted">What does this mean? Say it out loud, then flip.</p>'
               f'<p class="big">{esc(d["term"])}</p></div>')
        if not self.flipped:
            out += '<div class="footer"><button class="btn primary" data-act="flip">Flip card</button></div>'
            self.keys = {" ": ("flip", None), "enter": ("flip", None), "escape": ("stop", None)}
        else:
            out += (f'<div class="card" aria-live="polite"><p class="qtext">{lines(d["definition"])}</p>'
                    f'{self._examples(d)}</div>'
                    '<div class="footer row">'
                    '<button class="btn bad grow" data-act="knew" data-arg="0">1. Didn\'t know it</button>'
                    '<button class="btn good grow" data-act="knew" data-arg="1">2. Knew it</button></div>')
            self.keys = {"1": ("knew", "0"), "2": ("knew", "1"), "escape": ("stop", None)}
        return out + "</section>"

    def draw_mcq(self, q):
        d = q["data"]
        picked = self.mcq["picked"] if self.mcq else None
        answered = picked is not None
        head = self.mcq["head"] if self.mcq else self._head()
        options = ""
        for i, option in enumerate(d["options"]):
            cls = ""
            if answered and i == d["answer"]:
                cls = " right"
            elif answered and i == picked:
                cls = " wrong"
            elif answered:
                continue   # hide the others to make room for the explanation
            options += (f'<button class="btn option{cls}" data-act="option" data-arg="{i}"'
                        f'{" disabled" if answered else ""}><span class="n">{i + 1}.</span> '
                        f'{esc(option)}</button>')
        out = (f'<section class="band">{head}<div class="card"><p class="qtext">{lines(d["question"])}</p>'
               f'</div><div class="options">{options}</div>')
        if answered:
            ok = picked == d["answer"]
            out += (f'<div class="feedback {"ok" if ok else "no"}" aria-live="polite">'
                    f'<p class="big">{"Correct!" if ok else "Not quite."}</p>'
                    f'<p>{lines(d["explain"])}</p>{self._examples(d)}</div>'
                    '<div class="footer"><button class="btn primary" data-act="next">Next</button></div>')
            self.keys = {"enter": ("next", None), " ": ("next", None), "escape": ("stop", None)}
        else:
            self.keys = {str(i + 1): ("option", str(i)) for i in range(len(d["options"]))}
            self.keys["escape"] = ("stop", None)
        return out + "</section>"

    def draw_exam(self, q):
        d = q["data"]
        tip = marking.command_tip(d["question"])
        out = (f'<section class="band">{self._head()}<div class="card">'
               f'<p class="qtext">{lines(d["question"])} <b>[{plural(d["marks"], "mark")}]</b></p>'
               f'<p class="small muted">From: {esc(d["source"])}</p>'
               + (f'<p class="small tip">{esc(tip)}</p>' if tip else "")
               + (f'<p class="small must">To get full marks: {esc(d["must"])}</p>' if d.get("must") else "")
               + "</div>")
        ex = self.exam
        if not ex:
            out += ('<p class="small muted">Type your answer (or write it on paper), then check it '
                    'against the marking scheme:</p>'
                    '<textarea id="answer" aria-label="Your answer"></textarea>'
                    '<div class="footer"><button class="btn primary" data-act="scheme">'
                    'Show marking scheme</button></div>')
            self.keys = {"escape": ("stop", None)}
        else:
            if ex["typed"]:
                out += (f'<details class="term"><summary>Your answer</summary>'
                        f'<div>{lines(ex["typed"])}</div></details>')
                note = ("Tick each point you made. Ones your answer seems to mention are "
                        "pre-ticked: be honest and fix them!")
            else:
                note = "Tick each point you made."
            ticks = "".join(
                f'<label class="tickline{" dev" if line["develop"] else ""}">'
                f'<input type="checkbox" data-change="tick" data-arg="{i}"{" checked" if ex["ticks"][i] else ""}>'
                f'<span>{"+1 more if developed: " if line["develop"] else ""}{esc(line["text"])}</span></label>'
                for i, line in enumerate(ex["lines"]))
            out += (f'<p class="small muted" style="margin-top:12px">{note}</p>'
                    f'<div class="ticks">{ticks}</div>'
                    '<div class="footer row"><button class="btn primary" data-act="saveexam">'
                    f'Save mark and continue</button><span class="mark" id="mark">{esc(self.mark_text())}</span></div>')
            self.keys = {"enter": ("saveexam", None), "escape": ("stop", None)}
        return out + "</section>"

    # ----- summary -----

    def draw_summary(self):
        r = self.result
        got, out_of = r["got"], r["out_of"]
        good = out_of > 0 and got * 2 >= out_of
        what = {"exam": "marks", "sort": "right"}.get(r["mode"], "right first time")
        out = '<section class="band"><h1>Session finished</h1>'
        if out_of:
            out += (f'<p class="score {"good" if good else "low"}">{got} / {out_of}</p>'
                    f'<p class="muted">{what}</p>')
        out += f'<p>{esc(r["encouragement"])}</p>'
        if r.get("note"):
            out += f'<p><b>{esc(r["note"])}</b></p>'
        if r["missed"]:
            items = "".join(f"<li>{esc(m)}</li>" for m in r["missed"][:10])
            out += f'<div class="card"><h3>Have another look at these:</h3><ul class="plain">{items}</ul></div>'
        out += ('<div class="row"><button class="btn primary" data-act="again">Go again</button>'
                '<button class="btn" data-act="home">Home</button></div>'
                f'<div style="margin-top:16px">{self._status()}</div></section>')
        self.keys = {"enter": ("again", None), "h": ("home", None), "escape": ("home", None)}
        return out

    # ----- progress report -----

    def trickiest(self, how_many=8):
        """Terms he keeps getting wrong (the same as the desktop app's list)."""
        names = {c["id"]: c["term"] for c in self.bank["flashcards"]}
        trouble = sorted(((s["wrong"] - s["right"], names[i])
                          for i, s in self.progress.data["items"].items()
                          if i in names and s["wrong"] > 0), reverse=True)
        return [name for _, name in trouble[:how_many]]

    def draw_progress(self):
        rows = ""
        for r in self.progress.topic_report(self.bank):
            cls = LABEL_CLASS.get(r["label"], "none")
            accuracy = "-" if r["accuracy"] is None else f"{r['accuracy']:.0%}"
            exam = (f"{r['exam_got']}/{r['exam_tried']} marks ({r['exam_done']} of {r['exam_total']} tried)"
                    if r["exam_done"] else f"0 of {r['exam_total']} tried")
            rows += (f'<tr><td>{esc(r["topic"])}</td><td data-l="Strength" class="l-{cls}">{esc(r["label"])}</td>'
                     f'<td data-l="Accuracy" class="num">{accuracy}</td>'
                     f'<td data-l="Learned" class="num">{r["mastered"]} of {r["total"]}</td>'
                     f'<td data-l="Exam">{exam}</td></tr>')
        self.weakest_two = self.progress.weakest_topics(self.bank, 2)
        practise = "".join(f'<button class="btn bad" data-act="practise" data-arg="{i}">Practise {esc(t)}</button>'
                           for i, t in enumerate(self.weakest_two))
        trouble = self.trickiest()
        trouble_html = ("<ul class=\"plain\">" + "".join(f"<li>{esc(t)}</li>" for t in trouble) + "</ul>"
                        if trouble else '<p class="small muted">None yet: get practising and this fills up.</p>')
        recent = self.progress.data["sessions"][-8:][::-1]
        recent_html = ""
        for s in recent:
            mode = "Sorting game" if s["mode"] == "sort" else \
                sessions.MODES.get(s["mode"], s["mode"]).split(" (")[0]
            recent_html += (f'<li>{esc(str(s["date"])[5:])} {esc(mode)}, {esc(s["topic"])}: '
                            f'<b>{esc(s["correct"])}/{esc(s["total"])}</b></li>')
        recent_html = (f'<ul class="plain">{recent_html}</ul>' if recent
                       else '<p class="small muted">No sessions yet.</p>')
        self.keys = {"escape": ("home", None), "h": ("home", None)}
        return f"""
<section class="band">
  <div class="row"><h1 class="grow">Progress report</h1><button class="btn" data-act="home">Back</button></div>
  <div class="card" style="margin-top:16px"><table class="stack">
    <thead><tr><th>Topic</th><th>Strength</th><th>Recent accuracy</th><th>Learned</th><th>Exam questions</th></tr></thead>
    <tbody>{rows}</tbody></table>
    <p class="small muted" style="margin-top:10px">"Learned" = got it right several times in a row.
      "Recent accuracy" = last 30 answers in that topic.</p></div>
  <div class="row">{practise}</div>
  <div class="two" style="margin-top:14px">
    <div class="card"><h3>Trickiest terms so far</h3>{trouble_html}</div>
    <div class="card"><h3>Recent sessions</h3>{recent_html}</div>
  </div>
  {self._status()}
</section>"""

    # ----- topic map -----

    def draw_map(self):
        rows = self.progress.topic_report(self.bank)
        weakest = self.progress.weakest_topics(self.bank, 1)
        levels = game.map_levels(rows, self.subject.opt_in_topics, weakest[0] if weakest else None)
        cards = ""
        for level in levels:
            stars = "★" * level["stars"] + "☆" * (3 - level["stars"])
            tags = ""
            if level["next"]:
                tags += ' <span class="tag">Next</span>'
            if level["bonus"]:
                tags += ' <span class="tag">Bonus</span>'
            index = self.subject.topics.index(level["topic"])
            cards += (f'<button class="btn level" data-act="maptopic" data-arg="{index}">'
                      f'<span class="lnum">{level["number"]}</span>'
                      f'<span class="lname">{esc(level["topic"])}{tags}<br>'
                      f'<span class="small muted">{esc(level["label"])}, {esc(level["seen_text"])}</span></span>'
                      f'<span class="stars" aria-label="{level["stars"]} of 3 stars">{stars}</span></button>')
        rules = "".join(f"<li>{esc(r)}</li>" for r in game.STAR_RULES)
        self.keys = {"escape": ("home", None), "h": ("home", None)}
        return f"""
<section class="band">
  <div class="row"><h1 class="grow">Topic map</h1><button class="btn" data-act="home">Back</button></div>
  <p class="muted" style="margin-top:8px">Each topic is a level. Tap one to practise it.</p>
  <div class="list levels">{cards}</div>
  <div class="card" style="margin-top:14px"><h3>How to earn the 3 stars</h3><ul class="plain">{rules}</ul></div>
</section>"""

    def do_maptopic(self, arg, fields):
        self.start("mixed", self.subject.topics[int(arg)], 10)

    # ----- revise key terms -----

    def term_details(self, card):
        return (f'<details class="term"><summary>{esc(card["term"])}</summary><div>'
                f'<p>{lines(card["definition"])}</p>{self._examples(card)}</div></details>')

    def search_html(self):
        """The search results (main.py redraws just this part while he types)."""
        text = self.search.strip()
        if not text:
            return ""
        found = revision.search(self.bank["flashcards"], text)
        if not found:
            return f'<p class="muted">{esc(self.subject.search_hint)}</p>'
        return "".join(self.term_details(c) for c in found[:40])

    def draw_revise(self):
        unit = None if self.revise_unit is None else self.units[self.revise_unit]
        group = None if unit is None or self.revise_group is None else unit["groups"][self.revise_group]
        title = group["name"] if group else unit["name"] if unit else "Revise key terms"
        out = (f'<section class="band"><div class="row"><h1 class="grow">{esc(title)}</h1>'
               '<button class="btn" data-act="reviseback">Back</button></div>')
        if group:
            out += (f'<p class="muted" style="margin-top:8px">{esc(unit["name"])}: tap a term to see what it means.</p>'
                    f'<div class="list">{"".join(self.term_details(c) for c in group["cards"])}</div>'
                    f'<div class="footer"><button class="btn primary" data-act="quizgroup">'
                    f'Quiz me on these {len(group["cards"])}</button></div>')
        elif unit:
            count = sum(len(g["cards"]) for g in unit["groups"])
            buttons = "".join(f'<button class="btn" data-act="group" data-arg="{i}"><span>{esc(g["name"])}</span>'
                              f'<span>{plural(len(g["cards"]), "term")}</span></button>'
                              for i, g in enumerate(unit["groups"]))
            out += (f'<div class="list" style="margin-top:14px">{buttons}</div>'
                    f'<div class="footer"><button class="btn primary" data-act="quizunit">'
                    f'Quiz me on all {count} in this topic</button></div>')
        else:
            buttons = ""
            for i, u in enumerate(self.units):
                n = sum(len(g["cards"]) for g in u["groups"])
                if n:
                    buttons += (f'<button class="btn" data-act="unit" data-arg="{i}"><span>{esc(u["name"])}</span>'
                                f'<span>{plural(n, "term")}</span></button>')
            hidden = " hidden" if self.search.strip() else ""
            out += ('<p class="muted" style="margin-top:8px">Pick a topic, or search for a term.</p>'
                    f'<input type="search" placeholder="Search, e.g. GDPR, Gantt, lookup, agenda" '
                    f'value="{esc(self.search)}" data-input="search" aria-label="Search key terms">'
                    f'<div id="results" class="list" style="margin-top:10px">{self.search_html()}</div>'
                    f'<div class="list" style="margin-top:14px" id="unitlist"{hidden}>{buttons}</div>')
        self.keys = {"escape": ("reviseback", None)}
        return out + "</section>"

    # ----- official links -----

    def draw_links(self):
        cards = "".join(
            f'<div class="card"><h3><a href="{esc(link["url"])}" target="_blank" rel="noopener">'
            f'{esc(link["name"])}</a></h3><p class="small">{esc(link["note"])}</p></div>'
            for link in self.subject.links if link["url"].startswith("https://"))
        self.keys = {"escape": ("home", None), "h": ("home", None)}
        return (f'<section class="band links"><div class="row"><h1 class="grow">Official links</h1>'
                '<button class="btn" data-act="home">Back</button></div>'
                '<p class="muted" style="margin-top:8px">From SQA (now Qualifications Scotland) and the '
                "UK's data protection regulator. They open in a new tab.</p>"
                f"{cards}</section>")

    # ----- the sorting game -----

    def draw_sort(self):
        r = self.sort_round
        res = self.sort["result"] if self.sort else None
        item = self.sort["item"] if self.sort else r.current()
        position = self.sort["position"] if self.sort else r.position_text()
        fraction = self.sort["fraction"] if self.sort else r.fraction_done()
        combo = f' <span class="combo">Combo x{r.combo}</span>' if r.combo >= 2 else ""
        head = self._head(f"{esc(r.sorter['title'])} &nbsp;|&nbsp; {esc(position)}{combo}",
                          "stopsort", fraction)
        bins = ""
        for i, b in enumerate(r.sorter["bins"]):
            cls = ""
            if res and b["name"] == res["answer"]:
                cls = " right"
            elif res and b["name"] == res["picked"]:
                cls = " wrong"
            bins += (f'<button class="btn option{cls}" data-act="bin" data-arg="{i}"'
                     f'{" disabled" if res else ""}><span class="n">{i + 1}.</span> {esc(b["name"])}</button>')
        out = (f'<section class="band">{head}<div class="card">'
               f'<p class="small muted">{esc(r.sorter["instructions"])}</p>'
               f'<p class="qtext">{lines(item["text"])}</p></div><div class="options">{bins}</div>')
        if res:
            out += (f'<div class="feedback {"ok" if res["correct"] else "no"}" aria-live="polite">'
                    f'<p class="big">{"Correct!" if res["correct"] else "Not quite: it&#x27;s " + esc(res["answer"]) + "."}</p>'
                    + (f'<p>{esc(res["why"])}</p>' if res["why"] else "")
                    + '</div><div class="footer"><button class="btn primary" data-act="nextsort">Next</button></div>')
            self.keys = {"enter": ("nextsort", None), " ": ("nextsort", None), "escape": ("stopsort", None)}
        else:
            self.keys = {str(i + 1): ("bin", str(i)) for i in range(len(r.sorter["bins"]))}
            self.keys["escape"] = ("stopsort", None)
        return out + "</section>"

    # ----- moving progress -----

    def draw_backup(self):
        notice = f'<p class="notice">{esc(self.notice)}</p>' if self.notice else ""
        code = (f'<textarea class="code" id="codeout" readonly aria-label="Your backup code">'
                f'{esc(self.shown_code)}</textarea>' if self.shown_code else "")
        self.keys = {"escape": ("home", None)}
        return f"""
<section class="band">
  <div class="row"><h1 class="grow">Move progress</h1><button class="btn" data-act="home">Back</button></div>
  {self._status()}
  {notice}
  <div class="card"><h3>1. Copy a backup code from this device</h3>
    <p class="small">It holds all your progress. Paste it into a note or message to yourself.</p>
    <button class="btn primary" data-act="copycode">Copy my backup code</button>
    {code}</div>
  <div class="card"><h3>2. Paste a code from another device</h3>
    <p class="small">Your progress here and the progress in the code are joined together. Nothing is lost.</p>
    <textarea class="code" id="codein" placeholder="Paste the code here (it starts with HADMIN1:)" aria-label="Backup code to add"></textarea>
    <div class="row" style="margin-top:10px"><button class="btn primary" data-act="addcode">Add it to this device</button></div></div>
</section>"""
