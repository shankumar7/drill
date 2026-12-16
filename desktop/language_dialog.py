"""Ask for the language when the app starts, unless the user has made one the default."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

ASSETS = Path(__file__).parent / "assets"
# (saved value, what the button says): each in its own script, so anyone can find theirs
CHOICES = (("English", "English"), ("Hindi", "हिन्दी"), ("Hinglish", "Hinglish"))


class LanguageDialog(QDialog):
    """The language is not known yet, so the fixed wording is in both English and Hindi."""

    def __init__(self, current: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Drill Evaluation — Language / भाषा")
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)
        logos = QHBoxLayout()
        logos.addStretch(1)
        for name in ("sdd_logo.png", "logo.png"):
            pix = QPixmap(str(ASSETS / name))
            if not pix.isNull():
                label = QLabel()
                label.setPixmap(pix.scaledToHeight(84, Qt.TransformationMode.SmoothTransformation))
                logos.addWidget(label)
        logos.addStretch(1)
        root.addLayout(logos)
        title = QLabel("Choose your language  ·  भाषा चुनें")
        title.setObjectName("PageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)
        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        for value, shown in CHOICES:
            button = QPushButton(shown)
            button.setCheckable(True)
            button.setMinimumHeight(52)
            button.setProperty("language", value)
            # the chosen one is filled, so it is clear which will be used
            button.setStyleSheet("QPushButton { font-size: 14pt; } QPushButton:checked { background: #4b5d2a; color: white; font-weight: 700; }")
            button.setChecked(value == current)
            self.group.addButton(button)
            row.addWidget(button)
        if self.group.checkedButton() is None:
            self.group.buttons()[0].setChecked(True)
        root.addLayout(row)
        self.remember = QCheckBox("Make this the default and don't ask again\nइसे पक्का करें, दोबारा न पूछें")
        root.addWidget(self.remember)
        note = QLabel("You can change this later in Settings → General.\nबाद में सेटिंग → सामान्य में बदल सकते हैं।")
        note.setObjectName("Muted")
        root.addWidget(note)
        go = QPushButton("Continue  ·  आगे बढ़ें")
        go.setObjectName("Primary")
        go.setMinimumHeight(40)
        go.setDefault(True)
        go.clicked.connect(self.accept)
        root.addWidget(go)

    def chosen(self) -> str:
        return self.group.checkedButton().property("language")


def choose_language(settings) -> None:
    """Ask if the user wants to be asked. Closing the window keeps the language as it was."""
    if not settings.ask_language:
        return
    dialog = LanguageDialog(settings.coach_language)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    settings.coach_language = dialog.chosen()
    settings.ask_language = not dialog.remember.isChecked()
    try:
        settings.save()
    except OSError:
        pass  # the choice still applies to this run
