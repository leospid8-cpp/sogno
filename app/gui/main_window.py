"""Main window: the idea, the agents at work, the files and a place to try the result."""

from __future__ import annotations

import html
import os
import subprocess
from pathlib import Path
from typing import Any

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QScrollArea,
    QSizePolicy,
    QApplication,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import app as app_package
from app.config import AppConfig
from app.llm import check_api_key, choose_model, list_models
from app.gui import theme
from app.gui.project_store import export_zip, load_state, new_project_dir, recent_projects, save_state
from app.gui.settings import (
    Settings,
    delete_api_key,
    delete_backup_key,
    load_api_key,
    load_backup_key,
    mask_key,
    save_backup_key,
)
from app.gui.widgets import AgentStep, PythonHighlighter, panel, section
from app.gui.workers import PythonCheckWorker, RunWorker
from app.gui.wizard import SetupWizard
from app.state import create_initial_state
from app.tools.contract import GUI_FRAMEWORKS
from app.tools.filesystem import project_files
from app.tools.python_env import project_python
from app.tools.text import read_text_file

APP_ROOT = Path(app_package.__file__).resolve().parent.parent
MOCK = os.getenv("SPARK2CODE_MOCK", "0") == "1"

EXAMPLES = [
    "Un programma da riga di comando per gestire una lista della spesa: aggiungere, togliere, segnare come comprato e salvare tutto in un file",
    "Una finestra con un timer Pomodoro: 25 minuti di lavoro, 5 di pausa, pulsanti avvia, pausa e azzera",
    "Il gioco Snake: il serpente si muove con le frecce, mangia le mele e si allunga, la partita finisce se tocca i bordi o se stesso, con il punteggio e R per ricominciare",
    "Un piccolo gioco con Pygame: una navicella si muove con le frecce e deve evitare gli asteroidi che cadono, con il punteggio in alto",
    "Un convertitore di unità da riga di comando: lunghezze, pesi e temperature",
]

AGENTS = [
    ("spec", "Specifica", "Capisce cosa vuoi e sceglie il tipo di programma"),
    ("planner", "Pianificatore", "Divide il lavoro in tre passi"),
    ("builder", "Costruttore", "Scrive il codice di ogni passo"),
    ("reviewer", "Revisore", "Prova il programma e lo rimanda indietro se non va"),
    ("refiner", "Rifinitore", "Trasforma le tue richieste di modifica in passi"),
]

def last_error_line(text: str) -> str:
    """The most useful line of a test failure: the last 'SomethingError: ...' line."""
    import re

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if re.match(r"^[A-Za-z_.]*(Error|Exception|Failure)\b", line) or line.startswith("AssertionError"):
            return line[:200]
    return (lines[-1] if lines else text)[:200]


def service_reason(message: str) -> str:
    """Short Italian reason for an error from Groq."""
    lower = message.lower()
    if "timeout" in lower:
        return "non ha risposto in tempo"
    if "empty answer" in lower:
        return "risposta vuota"
    if "rate limit" in lower or "429" in lower:
        return "limite di velocità"
    if "http 5" in lower:
        return "problema temporaneo dei server di Groq"
    if "groq said:" in lower:
        return message.split("Groq said:", 1)[1].strip()[:140]
    if "http" in lower:
        return message.split(":", 1)[-1].strip()[:140]
    return message[:140]


KIND_LABEL = {"none": "programma da riga di comando", "tkinter": "finestra con Tkinter", "pygame": "gioco con Pygame"}


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget) -> None:
        super().__init__(parent)
        self.settings = settings
        self.redo_guide = False
        self.setWindowTitle("Impostazioni")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(12)

        key = load_api_key()
        key_row = QHBoxLayout()
        self.key_label = QLabel(mask_key(key) if key else "nessuna chiave salvata")
        change = QPushButton("Cambia chiave")
        change.clicked.connect(self._change_key)
        remove = QPushButton("Elimina")
        remove.clicked.connect(self._remove_key)
        key_row.addWidget(self.key_label, 1)
        key_row.addWidget(change)
        key_row.addWidget(remove)
        form.addRow("Chiave Groq", key_row)

        backup = load_backup_key()
        backup_row = QHBoxLayout()
        self.backup_label = QLabel(mask_key(backup) if backup else "nessuna")
        backup_change = QPushButton("Aggiungi o cambia")
        backup_change.clicked.connect(self._change_backup)
        backup_remove = QPushButton("Elimina")
        backup_remove.clicked.connect(self._remove_backup)
        backup_row.addWidget(self.backup_label, 1)
        backup_row.addWidget(backup_change)
        backup_row.addWidget(backup_remove)
        form.addRow("Chiave di riserva", backup_row)
        backup_note = QLabel("Si usa da sola quando la chiave principale finisce la quota di Groq. Può essere di un altro account.")
        backup_note.setObjectName("muted")
        backup_note.setWordWrap(True)
        form.addRow("", backup_note)

        model_row = QHBoxLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItem(settings.model)
        refresh = QPushButton("Aggiorna elenco")
        refresh.clicked.connect(self._load_models)
        model_row.addWidget(self.model, 1)
        model_row.addWidget(refresh)
        form.addRow("Modello Groq", model_row)
        self.model_note = QLabel("")
        self.model_note.setObjectName("muted")
        self.model_note.setWordWrap(True)
        form.addRow("", self.model_note)

        folder_row = QHBoxLayout()
        self.folder = QLineEdit(str(settings.projects_path))
        browse = QPushButton("Sfoglia")
        browse.clicked.connect(self._browse)
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)
        form.addRow("Cartella dei progetti", folder_row)
        layout.addLayout(form)

        guide = QPushButton("Rifai la guida iniziale")
        guide.clicked.connect(self._guide)
        layout.addWidget(guide, 0, Qt.AlignmentFlag.AlignLeft)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salva")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if load_api_key() and self.model.count() <= 1:
            self._load_models()

    def _load_models(self) -> None:
        key = load_api_key()
        if not key:
            self.model_note.setText("Salva prima la chiave per vedere i modelli disponibili.")
            return
        self.model_note.setText("Chiedo a Groq i modelli disponibili...")
        QApplication.processEvents()
        available = list_models(key)
        if not available:
            self.model_note.setText("Non riesco a leggere l'elenco dei modelli da Groq.")
            return
        current = self.model.currentText().strip()
        self.model.clear()
        self.model.addItems(available)
        chosen = choose_model(current, available)
        self.model.setCurrentText(chosen)
        note = f"{len(available)} modelli disponibili con la tua chiave."
        if chosen != current:
            note += f" {current} non c'è più: ho scelto {chosen}."
        self.model_note.setText(note)

    def _change_key(self) -> None:
        SetupWizard(self.settings, self, start_at_key=True).exec()
        key = load_api_key()
        self.key_label.setText(mask_key(key) if key else "nessuna chiave salvata")

    def _change_backup(self) -> None:
        key, ok = QInputDialog.getText(
            self, "Chiave di riserva", "Incolla la seconda chiave Groq (inizia con gsk_):", QLineEdit.EchoMode.Password
        )
        key = key.strip()
        if not ok or not key:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            valid, reason = check_api_key(key)
        finally:
            QApplication.restoreOverrideCursor()
        if not valid and reason == "invalid":
            QMessageBox.warning(self, "Chiave non valida", "Groq non accetta questa chiave. Controlla di averla copiata tutta.")
            return
        if not valid:
            QMessageBox.warning(self, "Verifica non riuscita", "Non riesco a verificare la chiave con Groq adesso. Riprova tra poco.")
            return
        if save_backup_key(key):
            self.backup_label.setText(mask_key(key))
        else:
            QMessageBox.warning(self, "Chiave non salvata", "Non riesco a salvarla nella Gestione credenziali di Windows.")

    def _remove_backup(self) -> None:
        delete_backup_key()
        self.backup_label.setText("nessuna")

    def _remove_key(self) -> None:
        delete_api_key()
        self.key_label.setText("nessuna chiave salvata")

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Cartella dei progetti", self.folder.text())
        if chosen:
            self.folder.setText(chosen)

    def _guide(self) -> None:
        self.redo_guide = True
        self._save()

    def _save(self) -> None:
        self.settings.model = self.model.currentText().strip() or self.settings.model
        self.settings.projects_dir = self.folder.text().strip()
        self.settings.save()
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = Settings.load()
        self.state: dict[str, Any] = {}
        self.project_dir: Path | None = None
        self.config: AppConfig | None = None
        self.worker: RunWorker | None = None
        self.python_cmd: list[str] = []
        self.process: QProcess | None = None
        self.current_file: str = ""
        self.concerns: list[str] = []

        self.setWindowTitle("Spark2Code")
        self.resize(1320, 820)
        self._build_ui()
        self._set_running(False)
        self._refresh_project_ui()

        self.python_worker = PythonCheckWorker()
        self.python_worker.result.connect(self._on_python)
        self.python_worker.start()

    # -- layout ----------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 10)
        outer.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("Spark2Code")
        title.setObjectName("title")
        subtitle = QLabel("Dall'idea a un programma Python provato, con cinque agenti")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        self.new_btn = QPushButton("Nuovo progetto")
        self.new_btn.clicked.connect(self._new_project)
        self.open_btn = QPushButton("Apri progetto")
        self.open_menu = QMenu(self)
        self.open_menu.aboutToShow.connect(self._fill_open_menu)
        self.open_btn.setMenu(self.open_menu)
        settings_btn = QPushButton("Impostazioni")
        settings_btn.clicked.connect(self._open_settings)
        guide_btn = QPushButton("Guida")
        guide_btn.clicked.connect(self._open_guide)
        for button in (self.new_btn, self.open_btn, settings_btn, guide_btn):
            header.addWidget(button)
        outer.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QScrollArea()
        left.setWidget(self._build_left())
        left.setWidgetResizable(True)
        left.setFrameShape(QFrame.Shape.NoFrame)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.setMinimumWidth(300)
        splitter.addWidget(left)
        splitter.addWidget(self._build_right())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        self.main_splitter = splitter
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter, 1)
        self.setCentralWidget(root)

        self.path_label = QLabel("")
        self.path_label.setObjectName("muted")
        self.path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.folder_btn = QPushButton("Apri cartella")
        self.folder_btn.clicked.connect(self._open_folder)
        self.zip_btn = QPushButton("Esporta zip")
        self.zip_btn.clicked.connect(self._export_zip)
        self.statusBar().addWidget(self.path_label, 1)
        self.statusBar().addPermanentWidget(self.folder_btn)
        self.statusBar().addPermanentWidget(self.zip_btn)

    def _build_left(self) -> QWidget:
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(12)

        idea_panel, idea_layout = panel()
        idea_layout.addWidget(section("La tua idea"))
        self.idea = QPlainTextEdit()
        self.idea.setPlaceholderText(
            "Descrivi il programma che vuoi, anche in poche parole.\n\n"
            "Può essere uno strumento da riga di comando, una finestra o un piccolo gioco."
        )
        self.idea.setMinimumHeight(110)
        idea_layout.addWidget(self.idea)
        self.examples = QComboBox()
        self.examples.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.examples.setMinimumContentsLength(16)
        self.examples.addItem("Prendi spunto da un esempio...")
        for example in EXAMPLES:
            self.examples.addItem(example[:60] + ("..." if len(example) > 60 else ""), example)
        self.examples.activated.connect(self._use_example)
        idea_layout.addWidget(self.examples)
        buttons = QHBoxLayout()
        self.create_btn = QPushButton("Crea il programma")
        self.create_btn.setObjectName("primary")
        self.create_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("Ferma")
        self.stop_btn.clicked.connect(self._stop)
        buttons.addWidget(self.create_btn, 1)
        buttons.addWidget(self.stop_btn)
        idea_layout.addLayout(buttons)
        layout.addWidget(idea_panel)

        agents_panel, agents_layout = panel()
        agents_layout.addWidget(section("Gli agenti"))
        self.agent_rows: dict[str, AgentStep] = {}
        for key, name, description in AGENTS:
            row = AgentStep(name, description)
            self.agent_rows[key] = row
            agents_layout.addWidget(row)
        agents_layout.addSpacing(4)
        agents_layout.addWidget(section("Passi"))
        self.tasks = QListWidget()
        self.tasks.setMinimumHeight(90)
        agents_layout.addWidget(self.tasks)
        layout.addWidget(agents_panel)

        log_panel, log_layout = panel()
        log_layout.addWidget(section("Diario"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(160)
        log_layout.addWidget(self.log)
        layout.addWidget(log_panel, 1)
        return column

    def _build_right(self) -> QWidget:
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_files_tab(), "File")
        self.tabs.addTab(self._build_try_tab(), "Prova")
        self.tabs.addTab(self._build_review_tab(), "Revisione")
        layout.addWidget(self.tabs, 1)

        refine_panel, refine_layout = panel()
        refine_layout.addWidget(section("Vuoi cambiare qualcosa?"))
        row = QHBoxLayout()
        self.feedback = QLineEdit()
        self.feedback.setPlaceholderText("Per esempio: aggiungi un comando per cercare per nome")
        self.feedback.returnPressed.connect(self._refine)
        self.refine_btn = QPushButton("Applica la modifica")
        self.refine_btn.clicked.connect(self._refine)
        row.addWidget(self.feedback, 1)
        row.addWidget(self.refine_btn)
        refine_layout.addLayout(row)
        layout.addWidget(refine_panel)
        return column

    def _build_files_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderHidden(True)
        self.file_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.file_tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.file_tree.itemClicked.connect(self._show_file)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setFont(theme.mono_font())
        self.code.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.code.setPlaceholderText("I file creati compariranno qui.")
        self.highlighter = PythonHighlighter(self.code.document())
        split.addWidget(self.file_tree)
        split.addWidget(self.code)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        self.file_tree.setMinimumWidth(150)
        self.files_splitter = split
        layout.addWidget(split)
        return tab

    def _build_try_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        self.try_hint = QLabel("")
        self.try_hint.setObjectName("muted")
        self.try_hint.setWordWrap(True)
        layout.addWidget(self.try_hint)
        row = QHBoxLayout()
        self.args = QLineEdit("--help")
        self.args.setPlaceholderText("Argomenti, per esempio: aggiungi latte")
        self.args.returnPressed.connect(self._run_program)
        self.run_btn = QPushButton("Esegui")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self._run_program)
        self.kill_btn = QPushButton("Interrompi")
        self.kill_btn.clicked.connect(self._kill_program)
        self.terminal_btn = QPushButton("Apri nel terminale")
        self.terminal_btn.clicked.connect(self._open_terminal)
        self.tests_btn = QPushButton("Esegui i test")
        self.tests_btn.clicked.connect(self._run_tests)
        row.addWidget(self.args, 1)
        for button in (self.run_btn, self.kill_btn, self.terminal_btn, self.tests_btn):
            row.addWidget(button)
        layout.addLayout(row)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(theme.mono_font())
        layout.addWidget(self.output, 1)
        stdin_row = QHBoxLayout()
        self.stdin = QLineEdit()
        self.stdin.setPlaceholderText("Se il programma ti chiede qualcosa, rispondi qui e premi Invio")
        self.stdin.returnPressed.connect(self._send_stdin)
        stdin_row.addWidget(self.stdin, 1)
        layout.addLayout(stdin_row)
        return tab

    def _build_review_tab(self) -> QWidget:
        self.review = QTextBrowser()
        self.review.setOpenExternalLinks(True)
        return self.review

    # -- helpers ---------------------------------------------------------

    def _log(self, text: str, color: str | None = None) -> None:
        if color:
            self.log.appendHtml(f'<span style="color:{color}">{html.escape(text)}</span>')
        else:
            self.log.appendHtml(html.escape(text))
        self.log.moveCursor(QTextCursor.MoveOperation.End)

    def _framework(self) -> str:
        return str(self.state.get("spec", {}).get("framework", "none")).lower()

    def _set_running(self, running: bool) -> None:
        has_project = self.project_dir is not None and self.project_dir.is_dir()
        self.create_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.idea.setReadOnly(running)
        self.new_btn.setEnabled(not running)
        self.open_btn.setEnabled(not running)
        self.refine_btn.setEnabled(not running and has_project and bool(self.state.get("spec")))
        self.feedback.setEnabled(not running and has_project)
        # The program can be tried at any time, even while the agents are still
        # working on a later step or after a stop: main.py may already work.
        can_try = has_project and (self.project_dir / "main.py").is_file() and bool(self.python_cmd)
        for button in (self.run_btn, self.terminal_btn, self.tests_btn):
            button.setEnabled(can_try)
        for button in (self.folder_btn, self.zip_btn):
            button.setEnabled(has_project)
        self.kill_btn.setEnabled(self.process is not None)

    def _reset_agents(self) -> None:
        for row in self.agent_rows.values():
            row.set_state("idle")

    def _api_key(self) -> str:
        return load_api_key()

    def _make_config(self, project_dir: Path) -> AppConfig:
        return AppConfig(
            project_root=APP_ROOT,
            workspace_root=project_dir.parent,
            generated_project_name=project_dir.name,
            groq_model=self.settings.model,
            use_mock_llm=MOCK,
            api_key=self._api_key(),
            api_keys=[k for k in (self._api_key(), load_backup_key()) if k],
            python_cmd=list(self.python_cmd),
        )

    def _ready_to_run(self) -> bool:
        if not self.python_cmd:
            QMessageBox.warning(
                self,
                "Manca Python",
                "Spark2Code ha bispark2code di Python 3.10 o più recente per provare i programmi. "
                "Apri la Guida per installarlo.",
            )
            return False
        if not MOCK and not self._api_key():
            SetupWizard(self.settings, self, start_at_key=True).exec()
            return bool(self._api_key())
        return True

    # -- project actions -------------------------------------------------

    def _use_example(self, index: int) -> None:
        example = self.examples.itemData(index)
        if example:
            self.idea.setPlainText(example)
        self.examples.setCurrentIndex(0)

    def _start(self) -> None:
        idea = self.idea.toPlainText().strip()
        if len(idea) < 8:
            QMessageBox.information(self, "Scrivi un'idea", "Descrivi il programma che vuoi in almeno qualche parola.")
            return
        if not self._ready_to_run():
            return
        self.project_dir = new_project_dir(self.settings.projects_path, idea)
        self.config = self._make_config(self.project_dir)
        self.state = dict(create_initial_state(idea, self.config))
        self.concerns = []
        self.log.clear()
        self.output.clear()
        self.tasks.clear()
        self._reset_agents()
        self.agent_rows["refiner"].set_state("skipped")
        self.agent_rows["spec"].set_state("active")
        self._log("Inizio. La Specifica sta leggendo la tua idea...")
        self._launch(refine=False)

    def _refine(self) -> None:
        feedback = self.feedback.text().strip()
        if not feedback or self.project_dir is None or self.worker is not None:
            return
        if not self._ready_to_run():
            return
        self.config = self._make_config(self.project_dir)
        self.state["user_feedback"] = feedback
        self.state["workspace_dir"] = str(self.project_dir)
        self.feedback.clear()
        self._reset_agents()
        self.agent_rows["spec"].set_state("done")
        self.agent_rows["planner"].set_state("done")
        self.agent_rows["refiner"].set_state("active")
        self.concerns = []
        self._log(f"Modifica richiesta: {feedback}", theme.ACCENT)
        self._launch(refine=True)

    def _launch(self, refine: bool) -> None:
        assert self.config is not None
        self.worker = RunWorker(self.config, self.state, refine)
        self.worker.step.connect(self._on_step)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.model_changed.connect(self._on_model_changed)
        self.worker.notice.connect(lambda text: self._log(text, theme.MUTED))
        self._set_running(True)
        self._refresh_project_ui()
        self.worker.start()

    def _stop(self) -> None:
        if self.worker:
            self.worker.request_stop()
            self.stop_btn.setEnabled(False)
            self._log("Mi fermo appena l'agente di turno finisce...", theme.WARN)

    def _new_project(self) -> None:
        self.state = {}
        self.project_dir = None
        self.idea.clear()
        self.log.clear()
        self.output.clear()
        self.tasks.clear()
        self._reset_agents()
        self._refresh_project_ui()
        self._set_running(False)
        self.idea.setFocus()

    def _fill_open_menu(self) -> None:
        self.open_menu.clear()
        projects = recent_projects(self.settings.projects_path)
        for path in projects:
            action = self.open_menu.addAction(path.name)
            action.triggered.connect(lambda _=False, p=path: self._open_project(p))
        if projects:
            self.open_menu.addSeparator()
        browse = self.open_menu.addAction("Sfoglia...")
        browse.triggered.connect(self._browse_project)

    def _browse_project(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Apri un progetto di Spark2Code", str(self.settings.projects_path))
        if chosen:
            self._open_project(Path(chosen))

    def _open_project(self, path: Path) -> None:
        state = load_state(path)
        if state is None:
            QMessageBox.warning(self, "Progetto non valido", "Questa cartella non contiene un progetto creato da Spark2Code.")
            return
        self.project_dir = path
        self.state = state
        self.state["workspace_dir"] = str(path)
        self.idea.setPlainText(state.get("idea", ""))
        self.log.clear()
        self.output.clear()
        self._reset_agents()
        self._log(f"Progetto aperto: {path.name}")
        self._refresh_tasks()
        self._refresh_project_ui()
        self._set_running(False)

    # -- worker signals --------------------------------------------------

    def _on_step(self, name: str, state: dict) -> None:
        self.state = state
        rows = self.agent_rows
        if name == "spec":
            spec = state.get("spec", {})
            rows["spec"].set_state("done")
            rows["planner"].set_state("active")
            kind = KIND_LABEL.get(str(spec.get("framework", "none")), "programma")
            self._log(f"Specifica: {spec.get('goal', '')} Tipo: {kind}.", theme.OK)
            dropped = spec.get("out_of_scope", [])
            if dropped:
                self._log("Lasciato fuori: " + "; ".join(map(str, dropped[:3])), theme.MUTED)
        elif name in ("planner", "refiner"):
            rows[name].set_state("done")
            rows["builder"].set_state("active")
            titles = ", ".join(t.get("title", "") for t in state.get("tasks", []))
            who = "Pianificatore" if name == "planner" else "Rifinitore"
            self._log(f"{who}: {len(state.get('tasks', []))} passi ({titles}).", theme.OK)
        elif name == "builder":
            rows["builder"].set_state("done")
            rows["reviewer"].set_state("active")
            out = state.get("last_builder_output", {})
            files = ", ".join(f.get("path", "") for f in out.get("files", []))
            if out.get("builder_error"):
                if out.get("service_error"):
                    self._log(f"Costruttore: Groq non ha restituito codice utilizzabile ({service_reason(out['builder_error'])}). Riprovo.", theme.WARN)
                else:
                    self._log("Costruttore: la risposta non era nel formato giusto, riprovo.", theme.WARN)
            else:
                self._log(f"Costruttore: ho scritto {files or 'nessun file'}.")
        elif name == "reviewer":
            report = state.get("review_report", {})
            if report.get("status") == "approved":
                if report.get("concerns"):
                    concern = str(report["concerns"][0])
                    self.concerns.append(concern)
                    self._log(
                        f"Revisore: passo {report.get('task_id', '')} accettato solo perché i tentativi sono finiti. "
                        f"Problema rimasto: {concern}",
                        theme.WARN,
                    )
                else:
                    self._log(f"Revisore: passo {report.get('task_id', '')} approvato, il programma parte e i test passano.", theme.OK)
            else:
                issues = report.get("issues", [])
                first = str(issues[0]) if issues else "da rifare"
                if first.startswith("Reviewer: "):
                    first = first[len("Reviewer: "):]
                if first.startswith("Generated tests failed"):
                    first = "i test generati falliscono: " + last_error_line(first)
                elif "Traceback" in first:
                    first = "il programma va in errore all'avvio: " + last_error_line(first)
                elif first.startswith(("AI service error", "Builder error")):
                    first = "il Costruttore non ha prodotto codice in questo tentativo"
                elif len(first) > 160:
                    first = first[:160].rsplit(" ", 1)[0] + "... (dettagli nella scheda Revisione)"
                self._log(f"Revisore: rimandato al Costruttore (tentativo {report.get('attempt', '?')}): {first}", theme.WARN)
            if state.get("halt_reason"):
                rows["reviewer"].set_state("error")
            elif state.get("current_task_index", 0) < len(state.get("tasks", [])):
                rows["reviewer"].set_state("done")
                rows["builder"].set_state("active")
        self._refresh_tasks()
        self._refresh_files()
        self._refresh_review()
        self._refresh_try_hint()
        self._set_running(True)

    def _on_done(self, state: dict) -> None:
        self.state = state
        self.worker = None
        if self.project_dir:
            save_state(self.project_dir, state)
        final = state.get("final_output", {})
        halt = state.get("halt_reason", "")
        if halt == "Stopped by the user.":
            self._log("Fermato. Puoi guardare i file creati finora o ripartire.", theme.WARN)
        elif final.get("status") == "completed" and not halt:
            for row in self.agent_rows.values():
                if row.current == "active":
                    row.set_state("done")
            if self.concerns:
                self._log(
                    f"Finito, ma con {len(self.concerns)} problema/i che il Revisore non ha visto risolti. "
                    "Provalo nella scheda Prova e, se serve, chiedi una modifica qui sotto.",
                    theme.WARN,
                )
            else:
                self._log("Fatto. Il programma ha superato tutti i controlli. Provalo nella scheda Prova.", theme.ACCENT)
            self.tabs.setCurrentIndex(1)
        else:
            self._log(
                "Il Revisore non è riuscito ad approvare un passo dopo 3 tentativi. "
                "Guarda la scheda Revisione e chiedi una modifica qui sotto.",
                theme.ERROR,
            )
            self.tabs.setCurrentIndex(2)
        self._refresh_tasks()
        self._refresh_project_ui()
        self._set_running(False)

    def _on_model_changed(self, old: str, new: str) -> None:
        self.settings.model = new
        self.settings.save()
        self._log(f"Il modello {old} non è disponibile con la tua chiave: uso {new}.", theme.WARN)

    def _on_failed(self, message: str, detail: str = "") -> None:
        self.worker = None
        for row in self.agent_rows.values():
            if row.current == "active":
                row.set_state("error")
        self._log(message, theme.ERROR)
        if detail and detail not in message:
            self._log(f"Dettaglio: {detail[:600]}", theme.MUTED)
        if self.project_dir and self.project_dir.is_dir() and self.state.get("spec"):
            save_state(self.project_dir, self.state)
        self._refresh_project_ui()
        self._set_running(False)
        QMessageBox.warning(self, "Lavoro interrotto", message)

    def _on_python(self, cmd: list, version: str) -> None:
        self.python_cmd = list(cmd)
        if not cmd:
            self._log("Python non trovato: apri la Guida per installarlo.", theme.WARN)
        self._set_running(self.worker is not None)

    # -- refresh ---------------------------------------------------------

    def _refresh_project_ui(self) -> None:
        if self.project_dir:
            self.path_label.setText(str(self.project_dir))
        else:
            self.path_label.setText("Nessun progetto aperto")
        self._refresh_files()
        self._refresh_review()
        self._refresh_try_hint()

    def _refresh_tasks(self) -> None:
        self.tasks.clear()
        marks = {"completed": "✓", "in_progress": "●", "retry": "↻", "pending": "○"}
        for task in self.state.get("tasks", []):
            mark = marks.get(task.get("status", "pending"), "○")
            attempts = task.get("attempts", 0)
            extra = f"  (tentativo {attempts})" if task.get("status") in ("retry", "in_progress") and attempts else ""
            QListWidgetItem(f"{mark}  {task.get('title', task.get('id', ''))}{extra}", self.tasks)

    def _refresh_files(self) -> None:
        self.file_tree.clear()
        if not self.project_dir or not self.project_dir.is_dir():
            self.code.clear()
            return
        folders: dict[str, QTreeWidgetItem] = {}
        first_item = None
        for path in project_files(self.project_dir):
            relative = path.relative_to(self.project_dir)
            parent: QTreeWidget | QTreeWidgetItem = self.file_tree
            for depth in range(len(relative.parts) - 1):
                key = "/".join(relative.parts[: depth + 1])
                if key not in folders:
                    folders[key] = QTreeWidgetItem(parent, [relative.parts[depth] + "/"])
                    folders[key].setExpanded(True)
                parent = folders[key]
            item = QTreeWidgetItem(parent, [relative.name])
            item.setData(0, Qt.ItemDataRole.UserRole, relative.as_posix())
            if relative.as_posix() == (self.current_file or "main.py"):
                first_item = item
        if first_item:
            self.file_tree.setCurrentItem(first_item)
            self._show_file(first_item)

    def _show_file(self, item: QTreeWidgetItem) -> None:
        relative = item.data(0, Qt.ItemDataRole.UserRole)
        if not relative or not self.project_dir:
            return
        self.current_file = relative
        path = self.project_dir / relative
        self.highlighter.enabled = path.suffix == ".py"
        scroll = self.code.verticalScrollBar().value()
        self.code.setPlainText(read_text_file(path))
        self.code.verticalScrollBar().setValue(scroll)

    def _refresh_review(self) -> None:
        spec = self.state.get("spec", {})
        report = self.state.get("review_report", {})
        if not spec:
            self.review.setHtml(f'<p style="color:{theme.MUTED}">Qui vedrai la specifica e il giudizio del Revisore.</p>')
            return

        def items(values: list) -> str:
            return "".join(f"<li>{html.escape(str(v))}</li>" for v in values) or "<li>nessuno</li>"

        parts = [
            "<h3>Specifica</h3>",
            f"<p><b>Obiettivo:</b> {html.escape(str(spec.get('goal', '')))}<br>",
            f"<b>Tipo:</b> {KIND_LABEL.get(str(spec.get('framework', 'none')), 'programma')}<br>",
            f"<b>File:</b> {html.escape(', '.join(spec.get('file_structure', [])))}</p>",
            "<p><b>Funzioni</b></p><ul>" + items(spec.get("core_features", [])) + "</ul>",
        ]
        if spec.get("out_of_scope"):
            parts.append("<p><b>Lasciato fuori</b></p><ul>" + items(spec["out_of_scope"]) + "</ul>")
        if report:
            status = report.get("status", "")
            color = theme.OK if status == "approved" else theme.WARN
            label = "approvato" if status == "approved" else "da rifare"
            parts += [
                f"<h3>Ultima revisione: passo {html.escape(str(report.get('task_id', '')))}, "
                f'<span style="color:{color}">{label}</span></h3>',
                f"<p>{html.escape(str(report.get('summary', '')))}</p>",
            ]
            if report.get("issues"):
                parts.append("<p><b>Problemi</b></p><ul>" + items(report["issues"]) + "</ul>")
            if report.get("suggestions"):
                parts.append("<p><b>Consigli</b></p><ul>" + items(report["suggestions"]) + "</ul>")
            if report.get("warnings"):
                parts.append("<p><b>Avvisi</b></p><ul>" + items(report["warnings"]) + "</ul>")
            if report.get("files_checked"):
                parts.append(f"<p style=\"color:{theme.MUTED}\">Controllati: {html.escape(', '.join(report['files_checked']))}</p>")
        self.review.setHtml("".join(parts))

    def _refresh_try_hint(self) -> None:
        if not self.state.get("spec"):
            self.try_hint.setText("Quando il programma è pronto puoi provarlo da qui.")
            return
        if self._framework() in GUI_FRAMEWORKS:
            self.args.hide()
            self.run_btn.setText("Avvia")
            self.try_hint.setText("È un programma con una finestra: premi Avvia e si aprirà a parte.")
        else:
            self.args.show()
            self.run_btn.setText("Esegui")
            self.try_hint.setText(
                "È un programma da riga di comando. Scrivi gli argomenti e premi Esegui: "
                "parti da --help per vedere i comandi. Per un uso interattivo apri il terminale."
            )

    # -- trying the result ------------------------------------------------

    def _project_python(self) -> list[str]:
        assert self.project_dir is not None
        return project_python(self.project_dir, self.python_cmd)

    def _start_process(self, args: list[str], label: str) -> None:
        if self.project_dir is None or not self.python_cmd:
            return
        if self.process is not None:
            self._kill_program()
        python = self._project_python()
        self.output.appendPlainText(f"$ {label}\n")
        process = QProcess(self)
        process.setWorkingDirectory(str(self.project_dir))
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        env.remove("PYTHONHOME")
        env.remove("PYTHONPATH")
        process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read_output)
        process.finished.connect(self._process_finished)
        process.errorOccurred.connect(lambda _err: self.output.appendPlainText("Non riesco ad avviare il programma."))
        self.process = process
        process.start(python[0], [*python[1:], *args])
        self._set_running(self.worker is not None)

    def _run_program(self) -> None:
        if self._framework() in GUI_FRAMEWORKS:
            self._start_process(["main.py"], "python main.py")
            return
        try:
            import shlex

            args = shlex.split(self.args.text(), posix=True)
        except ValueError:
            args = self.args.text().split()
        self._start_process(["main.py", *args], f"python main.py {self.args.text()}".strip())

    def _run_tests(self) -> None:
        if self.project_dir and (self.project_dir / "tests").is_dir():
            self._start_process(["-m", "unittest", "discover", "-s", "tests", "-v"], "python -m unittest")
        else:
            self.output.appendPlainText("Questo progetto non ha test.")

    def _read_output(self) -> None:
        if self.process:
            data = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
            self.output.moveCursor(QTextCursor.MoveOperation.End)
            self.output.insertPlainText(data)
            self.output.moveCursor(QTextCursor.MoveOperation.End)

    def _process_finished(self, code: int, _status) -> None:
        self._read_output()
        self.output.appendPlainText(f"[terminato con codice {code}]\n")
        self.process = None
        self._set_running(self.worker is not None)

    def _kill_program(self) -> None:
        if self.process:
            self.process.kill()
            self.process.waitForFinished(2000)

    def _send_stdin(self) -> None:
        text = self.stdin.text()
        self.stdin.clear()
        if self.process:
            self.output.appendPlainText(text)
            self.process.write((text + "\n").encode("utf-8"))

    def _open_terminal(self) -> None:
        if self.project_dir is None or not self.python_cmd:
            return
        python = subprocess.list2cmdline(self._project_python())
        if self._framework() in GUI_FRAMEWORKS:
            command = f"{python} main.py"
        else:
            command = f"{python} main.py --help"
        subprocess.Popen(
            ["cmd", "/k", command],
            cwd=self.project_dir,
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )

    def _open_folder(self) -> None:
        if self.project_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project_dir)))

    def _export_zip(self) -> None:
        if not self.project_dir:
            return
        default = str(Path.home() / "Desktop" / f"{self.project_dir.name}.zip")
        target, _ = QFileDialog.getSaveFileName(self, "Esporta il progetto", default, "Archivio zip (*.zip)")
        if target:
            export_zip(self.project_dir, Path(target))
            self.statusBar().showMessage(f"Esportato in {target}", 6000)

    # -- dialogs ---------------------------------------------------------

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        dialog.exec()
        if dialog.redo_guide:
            self._open_guide()

    def _open_guide(self) -> None:
        wizard = SetupWizard(self.settings, self)
        if wizard.exec() and wizard.python_page.python_cmd:
            self.python_cmd = wizard.python_page.python_cmd

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        """Keep the columns in proportion to the window, at any size or scaling."""
        super().resizeEvent(event)
        width = self.main_splitter.width()
        if width > 0:
            left = max(300, min(int(width * 0.34), 560))
            self.main_splitter.setSizes([left, width - left])
        files_width = self.files_splitter.width()
        if files_width > 0:
            tree = max(150, min(int(files_width * 0.24), 320))
            self.files_splitter.setSizes([tree, files_width - tree])

    def maybe_show_guide(self) -> None:
        if not self.settings.guide_completed or (not MOCK and not load_api_key()):
            self._open_guide()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.worker is not None:
            answer = QMessageBox.question(
                self,
                "Gli agenti stanno lavorando",
                "Se chiudi adesso il progetto resta a metà. Chiudere comunque?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.request_stop()
            self.worker.wait(3000)
        self._kill_program()
        event.accept()
