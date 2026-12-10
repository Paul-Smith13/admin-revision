"""engine - the study app's code. It works for any subject in the subjects/ folder.

Modules (read them in this order to understand the app):
    config.py     - engine settings (Leitner box timings, file locations)
    subject.py    - loads a subject folder: title, exam date, topics, command words...
    content.py    - loads and checks the subject's question files
    progress.py   - saves what he has answered and works out strong/weak topics
    scheduler.py  - decides which questions to ask next (weakest first)
    marking.py    - helps mark typed exam answers
    session.py    - one practice session (a list of questions and his score)
    revision.py   - sorts key terms into units > topics for the revision page
    gui.py        - the window, buttons and screens (Tkinter)
    sounds.py, effects.py - sound effects, animations and memes

Only gui.py knows about the window. Everything else is plain Python,
which is why the tests can check it without opening a window.
"""
