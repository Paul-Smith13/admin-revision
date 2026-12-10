"""Starts the web version and connects it to the page.

This runs in the browser using PyScript (https://pyscript.net), which runs real Python
on the iPhone/iPad. PyScript copies the engine, webapp and content folders into the
browser first (they are listed in pyscript.json, which build_web.py writes).

This file only does the browser jobs:
  - load the subject and questions with the desktop app's engine
  - draw the current screen (webapp/app.py makes the HTML)
  - pass taps, typing and key presses to webapp/app.py
  - save progress in the browser (webapp/storage.py)
"""
import asyncio
import datetime
import random

from pyodide.ffi import create_proxy, jsnull
from pyscript import document, window

from engine import content, subject
from webapp import storage
from webapp.app import App


class BrowserStore:
    """The browser's saved storage for this website (localStorage)."""

    def get(self, key):
        return window.localStorage.getItem(key)

    def set(self, key, value):
        window.localStorage.setItem(key, value)


def today():
    """Today's date on his phone (its own time zone, so midnight is his midnight)."""
    now = window.Date.new()
    return datetime.date(now.getFullYear(), now.getMonth() + 1, now.getDate())


def find(element_id):
    """The element on the page with this id, or None if there isn't one."""
    element = document.getElementById(element_id)
    return None if element is None or element is jsnull else element


page = find("app")
subject.use("content")
app = App(subject.current(), content.load_bank(), storage.WebProgress(BrowserStore(), today),
          random.Random())


def draw():
    page.innerHTML = app.render()
    if not app.keep_scroll:
        window.scrollTo(0, 0)


def on_click(event):
    button = event.target.closest("[data-act]")
    if button is None or button is jsnull or button.disabled:
        return
    name = button.getAttribute("data-act")
    if name == "copycode":
        asyncio.ensure_future(copy_code())
        return
    fields = {}
    for box_id in ("answer", "code", "size"):
        box = find("codein" if box_id == "code" else box_id)
        if box is not None:
            fields[box_id] = box.value
    app.act(name, button.getAttribute("data-arg"), fields)
    draw()


async def copy_code():
    try:
        await window.navigator.clipboard.writeText(app.backup_code())
        app.copied(True)
    except Exception:            # older iPads, or the browser said no
        app.copied(False)
    app.keep_scroll = True
    draw()
    shown = find("codeout")
    if shown is not None:
        shown.focus()
        shown.select()


def on_input(event):
    """Typing in a box. Only part of the page changes, so the keyboard stays open."""
    box = event.target
    what = box.getAttribute("data-input")
    if what == "search":
        app.search = box.value
        find("results").innerHTML = app.search_html()
        find("unitlist").hidden = bool(box.value.strip())
    elif what == "size":
        app.set_size(box.value)


def on_change(event):
    """A tick box was ticked or unticked."""
    box = event.target
    what = box.getAttribute("data-change")
    if what == "funny":
        app.set_funny(box.checked)
    elif what == "tick":
        app.set_tick(box.getAttribute("data-arg"), box.checked)
        find("mark").textContent = app.mark_text()


KEY_NAMES = {"Enter": "enter", "Escape": "escape", " ": " "}


def on_key(event):
    """Keyboard shortcuts (on a laptop): 1-4 to answer, Enter for next, Esc to stop..."""
    if event.ctrlKey or event.metaKey or event.altKey:
        return
    typing = event.target.tagName in ("INPUT", "TEXTAREA", "SELECT")
    if typing and event.key != "Escape":
        return
    if not typing and event.target.tagName in ("BUTTON", "SUMMARY", "A") and event.key in ("Enter", " "):
        return   # let Enter/Space press the button he has selected
    key = KEY_NAMES.get(event.key, event.key.lower())
    if app.key(key):
        event.preventDefault()
        draw()


# create_proxy keeps these Python functions alive while the page uses them.
page.addEventListener("click", create_proxy(on_click))
page.addEventListener("input", create_proxy(on_input))
page.addEventListener("change", create_proxy(on_change))
document.addEventListener("keydown", create_proxy(on_key))
draw()
