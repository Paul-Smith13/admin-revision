"""Saving his progress in the web version.

The desktop app saves to a file (save/higher_admin/progress.json). A web page can't
write files on an iPhone, so the web version saves the same information in the
browser's own storage ("localStorage") on that device instead.

WebProgress is the engine's Progress (engine/progress.py) with only the loading and
saving changed, so everything else (boxes, streaks, strong/weak topics) is exactly
the same code as the desktop app.

Also here:
    merge_progress()      joins two copies of his progress (e.g. iPhone + iPad)
    to_backup_code()      turns his progress into text he can copy to another device
    from_backup_code()    turns that text back into progress
"""
import base64
import json
import time

from engine import progress as engine_progress

# The name his progress is saved under in the browser. Don't change it, or his
# saved progress won't be found any more.
STORE_KEY = "higher-admin-progress-v1"
CODE_PREFIX = "HADMIN1:"
SESSIONS_KEPT = 200   # the same as the desktop app


class MemoryStore:
    """Pretend browser storage, for the tests (and if the browser won't let us save)."""

    def __init__(self, saved=None):
        self.saved = dict(saved or {})
        self.ok = True

    def get(self, key):
        return self.saved.get(key)

    def set(self, key, value):
        self.saved[key] = value


def now_ms():
    return int(time.time() * 1000)


def normalise(data):
    """Fill in anything missing (an older or damaged save), like the desktop app does."""
    fresh = engine_progress._empty()
    if not isinstance(data, dict):
        return fresh
    for key, value in fresh.items():
        if not isinstance(data.get(key), type(value)):
            data[key] = value
    if not isinstance(data["sorter"].get("items"), dict):
        data["sorter"]["items"] = {}
    if not isinstance(data["sorter"].get("best_combo"), int):
        data["sorter"]["best_combo"] = 0
    for key, value in fresh["settings"].items():
        data["settings"].setdefault(key, value)
    data.setdefault("updated", 0)
    return data


class WebProgress(engine_progress.Progress):
    """The engine's Progress, saving to the browser instead of a file.

    store: something with get(key) and set(key, text), e.g. the browser's localStorage.
    today: a function giving today's date (the tests pass a fake one)."""

    def __init__(self, store, today):
        self.store = store
        self.path = None
        self._today = today
        self.data = self._load()

    def _load(self):
        try:
            raw = self.store.get(STORE_KEY)
        except Exception:          # the browser refused: start fresh rather than crash
            raw = None
        if not raw:
            return normalise(None)
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("not a dictionary")
        except ValueError:
            # Keep the broken copy (like the desktop app's progress.broken file), start fresh.
            try:
                self.store.set(STORE_KEY + ".broken", raw)
            except Exception:
                pass
            return normalise(None)
        return normalise(data)

    def save(self):
        self.data["updated"] = now_ms()
        try:
            self.store.set(STORE_KEY, json.dumps(self.data))
        except Exception:
            pass   # e.g. Private Browsing: the page keeps working, it just can't save

    def log_session(self, mode, topic, correct, total, missed):
        super().log_session(mode, topic, correct, total, missed)
        # A time stamp, so the same session isn't counted twice when two devices are joined.
        self.data["sessions"][-1]["t"] = now_ms()


def _answered(state):
    return -1 if not state else state.get("right", 0) + state.get("wrong", 0)


def merge_progress(a, b):
    """Join two copies of his progress. Nothing is lost:
    - a card or question: keep the copy where he has answered it more times
    - answers per day and best combo: keep the bigger number
    - sessions: keep both lists, without doubles
    - settings: keep the copy that was saved most recently"""
    a = normalise(json.loads(json.dumps(a)))
    b = normalise(json.loads(json.dumps(b)))
    out = normalise(None)

    for item_id in set(a["items"]) | set(b["items"]):
        x, y = a["items"].get(item_id), b["items"].get(item_id)
        better_y = _answered(y) > _answered(x) or (
            _answered(y) == _answered(x) and (y.get("last") or "") > (x.get("last") or ""))
        out["items"][item_id] = y if better_y else x
    for qid in set(a["exam"]) | set(b["exam"]):
        x, y = a["exam"].get(qid), b["exam"].get(qid)
        out["exam"][qid] = y if not x or (y and y["attempts"] > x["attempts"]) else x
    for sid in set(a["sorter"]["items"]) | set(b["sorter"]["items"]):
        x, y = a["sorter"]["items"].get(sid), b["sorter"]["items"].get(sid)
        out["sorter"]["items"][sid] = y if _answered(y) > _answered(x) else x
    out["sorter"]["best_combo"] = max(a["sorter"]["best_combo"], b["sorter"]["best_combo"])

    for day in set(a["days"]) | set(b["days"]):
        out["days"][day] = max(a["days"].get(day, 0), b["days"].get(day, 0))
    for topic in set(a["recent"]) | set(b["recent"]):
        x, y = a["recent"].get(topic, []), b["recent"].get(topic, [])
        out["recent"][topic] = list(y if len(y) > len(x) else x)

    # A session in both copies is kept once. Two identical sessions in the SAME copy
    # are both real (e.g. saved in the same moment), so both are kept.
    def key(s):
        return json.dumps([s.get("t", ""), s.get("date"), s.get("mode"), s.get("topic"),
                           s.get("correct"), s.get("total")])
    in_a = {}
    for s in a["sessions"]:
        in_a[key(s)] = in_a.get(key(s), 0) + 1
    out["sessions"] = list(a["sessions"])
    for s in b["sessions"]:
        if in_a.get(key(s), 0) > 0:
            in_a[key(s)] -= 1          # already there from a
        else:
            out["sessions"].append(s)
    out["sessions"].sort(key=lambda s: (s.get("date", ""), s.get("t", 0)))
    del out["sessions"][:-SESSIONS_KEPT]

    out["settings"] = dict((b if b["updated"] > a["updated"] else a)["settings"])
    out["updated"] = max(a["updated"], b["updated"])
    return out


def to_backup_code(data):
    """His progress as one long line of text, starting HADMIN1:"""
    text = json.dumps(data, ensure_ascii=False)
    return CODE_PREFIX + base64.b64encode(text.encode("utf-8")).decode("ascii")


def from_backup_code(code):
    """The progress in a backup code, or None if it isn't a valid code.
    Spaces and line breaks (e.g. from pasting into Notes) are ignored."""
    code = "".join((code or "").split())
    if not code.startswith(CODE_PREFIX):
        return None
    try:
        data = json.loads(base64.b64decode(code[len(CODE_PREFIX):], validate=True).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        return None
    return normalise(data)
