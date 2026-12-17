"""Use the same controls to label a planned recording and to review a saved take."""
import json
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLineEdit, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)
from backend.i18n import t as tr
from backend.ml.dataset import MODELS, FAULTS, report, scan, valid


class Labels(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.code = QLineEdit()
        self.code.setPlaceholderText(tr("Code e.g. P001"))
        self.fields = {}
        row.addWidget(self.code)
        for name, values in (("label", ["unlabelled", "correct", "incorrect"]),
                             ("lighting", ["daylight", "dim", "artificial", "backlit"]),
                             ("setting", ["indoor", "outdoor"])):
            box = self.fields[name] = QComboBox()
            for value in values:
                box.addItem(tr(value), value)
            row.addWidget(box)
        self.button = QPushButton()
        menu = QMenu(self.button)
        self.actions = {}
        for key, title in FAULTS.items():
            action = menu.addAction(tr(title))
            action.setCheckable(True)
            action.toggled.connect(self.count)
            self.actions[key] = action
        self.button.setMenu(menu)
        self.count()
        row.addWidget(self.button)

    def count(self):
        self.button.setText(tr("Faults ({0})", sum(a.isChecked() for a in self.actions.values())))

    def load(self, meta):
        self.code.setText(meta.get("performer", ""))
        for key, box in self.fields.items():
            box.setCurrentIndex(max(0, box.findData(meta.get(key))))
        for key, action in self.actions.items():
            action.setChecked(key in meta.get("faults", []))

    def read(self):
        meta = {key: box.currentData() for key, box in self.fields.items()}
        meta.update(performer=self.code.text().strip().upper(),
                    faults=[k for k, a in self.actions.items() if a.isChecked()])
        if not valid(meta):
            raise ValueError(tr("Use P and 3–8 digits. Mark faulty takes incorrect."))
        return meta


def inventory(parent, root):
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Dataset"))
    layout = QVBoxLayout(dialog)
    summary = QPlainTextEdit()
    summary.setReadOnly(True)
    summary.setStyleSheet("font-family: Consolas")
    layout.addWidget(summary)
    choose = QComboBox()
    layout.addWidget(choose)
    labels = Labels()
    layout.addWidget(labels)
    notes = QLineEdit()
    layout.addWidget(notes)
    save = QPushButton(tr("Save review"))
    layout.addWidget(save)

    def load():
        item = choose.currentData()
        save.setEnabled(bool(item))
        if item:
            labels.load(item[1])
            notes.setText(item[1].get("notes", ""))

    def refresh():
        rows = list(scan(root))
        queue = MODELS / "review.json"
        flags = json.loads(queue.read_text()) if queue.exists() else {}
        holdout = MODELS / "holdout.json"
        reserved = set(json.loads(holdout.read_text())["people"]) if holdout.exists() else set()
        rows.sort(key=lambda r: str(r[0].resolve()) not in flags)
        summary.setPlainText(report(rows))
        choose.clear()
        for path, meta, state in rows:
            if state != "broken" and meta.get("finished") and meta.get("performer") not in reserved:
                flag = "⚑ " if str(path.resolve()) in flags else ""
                choose.addItem(f"{flag}{path.parent.name} / {path.name} · {tr(state)}", (path, meta))
        load()

    def update():
        path, meta = choose.currentData()
        try:
            new = dict(meta, **labels.read(), notes=notes.text(), review=False)
            if new["performer"]:
                new.update(cadet="", cadet_id=None, instructor="")
            tmp = path / "review.tmp"
            tmp.write_text(json.dumps(new, indent=2), encoding="utf-8")
            tmp.replace(path / "take.json")
            queue = MODELS / "review.json"
            if queue.exists():
                from backend.ml.pipeline import read, save as save_queue
                flags = read(queue)
                flags.pop(str(path.resolve()), None)
                save_queue(queue, flags)
            refresh()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(dialog, tr("Dataset"), str(exc))

    choose.currentIndexChanged.connect(load)
    save.clicked.connect(update)
    refresh()
    dialog.resize(930, 710)
    dialog.exec()
