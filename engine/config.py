"""Engine settings: the same for every subject.

Anything about one subject (title, exam date, topics...) is in
subjects/<folder>/subject.json instead. See engine/subject.py.
"""
import sys
from pathlib import Path

ENGINE_TITLE = "Study Engine"   # window title before a subject is picked

# Leitner boxes: a card moves up a box each time he gets it right and
# drops back to box 1 when he gets it wrong. This is how many days to
# wait before asking a card again in each box. Kept short because
# exams tend to be close by the time anyone revises.
BOX_WAIT_DAYS = {1: 0, 2: 1, 3: 2, 4: 4, 5: 7}
MASTERED_BOX = 4  # box 4 or 5 counts as "mastered" on the progress screen

# How many recent answers per topic are used to judge strong/weak.
RECENT_ANSWERS_PER_TOPIC = 30


def is_exe():
    """True when running as a PyInstaller .exe instead of a .py file."""
    return getattr(sys, "frozen", False)


def app_folder():
    """The folder the app lives in (the .exe's folder, or study_engine/)."""
    if is_exe():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def subjects_folder():
    """Where the subject folders are.

    Inside a one-file .exe, PyInstaller unpacks bundled files into a
    temporary folder whose path is stored in sys._MEIPASS.
    """
    if is_exe():
        return Path(getattr(sys, "_MEIPASS", app_folder())) / "subjects"
    return app_folder() / "subjects"


def save_folder():
    """Where progress is saved. Kept next to the app so it is easy to find and back up."""
    return app_folder() / "save"


def progress_file(subject_name):
    """Each subject has its own save file, e.g. save/higher_business/progress.json."""
    return save_folder() / subject_name / "progress.json"
