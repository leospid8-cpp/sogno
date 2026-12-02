"""First-run guide: what Spark2Code does, Python check, Groq key, safety note."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from app.gui import theme
from app.gui.settings import Settings, load_api_key, save_api_key
from app.gui.workers import KeyCheckWorker, PythonCheckWorker

GROQ_KEYS_URL = "https://console.groq.com/keys"
PYTHON_URL = "https://www.python.org/downloads/windows/"


def _text(html: str) -> QLabel:
    label = QLabel(html)
    label.setWordWrap(True)
    label.setOpenExternalLinks(True)
    return label


def _status(text: str, color: str) -> str:
    return f'<span style="color:{color}">●</span>&nbsp; {text}'


class WelcomePage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Benvenuto in Spark2Code")
        layout = QVBoxLayout(self)
        layout.addWidget(_text(
            "Scrivi un'idea e Spark2Code la trasforma in un piccolo programma Python che funziona davvero."
            "<br><br>Cinque agenti lavorano in fila:"
            "<ul>"
            "<li><b>Specifica</b> capisce cosa vuoi.</li>"
            "<li><b>Pianificatore</b> divide il lavoro in tre passi.</li>"
            "<li><b>Costruttore</b> scrive il codice.</li>"
            "<li><b>Revisore</b> prova il programma e lo rimanda indietro se qualcosa non va.</li>"
            "<li><b>Rifinitore</b> applica le modifiche che chiedi dopo.</li>"
            "</ul>"
            "Può creare tre tipi di programma: uno strumento da riga di comando, una finestra con Tkinter "
            "o un piccolo gioco con Pygame."
            "<br><br>Prima di iniziare servono due cose: Python installato sul computer e una chiave gratuita di Groq. "
            "Questa guida ti accompagna in due minuti."
        ))
        layout.addStretch(1)


class PythonPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("1. Python sul computer")
        self.python_cmd: list[str] = []
        layout = QVBoxLayout(self)
        layout.addWidget(_text(
            "Spark2Code prova ogni programma che crea, quindi ha bispark2code di Python 3.10 o più recente."
        ))
        self.status = _text(_status("Controllo in corso...", theme.MUTED))
        layout.addWidget(self.status)
        self.help = _text(
            "Se manca, scaricalo da python.org. Durante l'installazione spunta "
            "<b>Add python.exe to PATH</b>, poi torna qui e premi <i>Controlla di nuovo</i>."
        )
        layout.addWidget(self.help)
        buttons = QHBoxLayout()
        download = QPushButton("Scarica Python")
        download.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PYTHON_URL)))
        self.retry = QPushButton("Controlla di nuovo")
        self.retry.clicked.connect(self.check)
        buttons.addWidget(download)
        buttons.addWidget(self.retry)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.worker: PythonCheckWorker | None = None

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        self.check()

    def check(self) -> None:
        self.status.setText(_status("Controllo in corso...", theme.MUTED))
        self.retry.setEnabled(False)
        self.worker = PythonCheckWorker()
        self.worker.result.connect(self._on_result)
        self.worker.start()

    def _on_result(self, cmd: list, version: str) -> None:
        self.retry.setEnabled(True)
        self.python_cmd = list(cmd)
        if cmd:
            self.status.setText(_status(f"Trovato Python {version}. Tutto pronto.", theme.OK))
            self.help.hide()
        else:
            self.status.setText(_status("Python non trovato.", theme.WARN))
            self.help.show()
        self.completeChanged.emit()

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return bool(self.python_cmd)


class KeyPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("2. La tua chiave Groq")
        self.verified = False
        layout = QVBoxLayout(self)
        layout.addWidget(_text(
            "Gli agenti usano i modelli di Groq. Ognuno usa la propria chiave, che ha un piano gratuito con dei limiti di uso."
            "<ol>"
            "<li>Apri la pagina delle chiavi di Groq con il pulsante qui sotto.</li>"
            "<li>Accedi o crea un account gratuito.</li>"
            "<li>Premi <b>Create API Key</b>, dai un nome qualsiasi e copia la chiave (inizia con <code>gsk_</code>).</li>"
            "<li>Incollala qui e premi <b>Verifica</b>.</li>"
            "</ol>"
        ))
        open_btn = QPushButton("Apri console.groq.com/keys")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GROQ_KEYS_URL)))
        row0 = QHBoxLayout()
        row0.addWidget(open_btn)
        row0.addStretch(1)
        layout.addLayout(row0)

        row = QHBoxLayout()
        self.field = QLineEdit(load_api_key())
        self.field.setPlaceholderText("gsk_...")
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.textChanged.connect(self._on_edit)
        self.show_btn = QPushButton("Mostra")
        self.show_btn.setCheckable(True)
        self.show_btn.toggled.connect(
            lambda on: (
                self.field.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password),
                self.show_btn.setText("Nascondi" if on else "Mostra"),
            )
        )
        self.check_btn = QPushButton("Verifica")
        self.check_btn.setObjectName("primary")
        self.check_btn.clicked.connect(self.check)
        row.addWidget(self.field, 1)
        row.addWidget(self.show_btn)
        row.addWidget(self.check_btn)
        layout.addLayout(row)
        self.status = _text("")
        layout.addWidget(self.status)
        layout.addWidget(_text(
            '<span style="color:%s">La chiave viene salvata nella Gestione credenziali di Windows, '
            "protetta dal tuo account. Non finisce in nessun file e viene inviata solo a Groq.</span>" % theme.MUTED
        ))
        layout.addStretch(1)
        self.worker: KeyCheckWorker | None = None

    def _on_edit(self) -> None:
        self.verified = False
        self.status.setText("")
        self.completeChanged.emit()

    def check(self) -> None:
        key = self.field.text().strip()
        if not key:
            self.status.setText(_status("Incolla prima la chiave.", theme.WARN))
            return
        self.check_btn.setEnabled(False)
        self.status.setText(_status("Verifico la chiave con Groq...", theme.MUTED))
        self.worker = KeyCheckWorker(key)
        self.worker.result.connect(self._on_result)
        self.worker.start()

    def _on_result(self, ok: bool, reason: str) -> None:
        self.check_btn.setEnabled(True)
        if ok:
            stored = save_api_key(self.field.text())
            self.verified = True
            note = "" if stored else " Non riesco a salvarla: resterà valida solo finché il programma è aperto."
            self.status.setText(_status("La chiave funziona ed è stata salvata." + note, theme.OK))
        elif reason == "invalid":
            self.status.setText(_status("Groq non accetta questa chiave. Controlla di averla copiata tutta.", theme.ERROR))
        elif reason == "network":
            self.status.setText(_status("Non riesco a raggiungere Groq. Controlla la connessione e riprova.", theme.WARN))
        else:
            self.status.setText(_status("Groq ha risposto con un errore. Riprova tra poco.", theme.WARN))
        self.completeChanged.emit()

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return self.verified


class SafetyPage(QWizardPage):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.setTitle("3. Prima di iniziare")
        layout = QVBoxLayout(self)
        layout.addWidget(_text(
            "<ul>"
            f"<li>I progetti vengono salvati in <b>{settings.projects_path}</b>. Puoi cambiare cartella in Impostazioni.</li>"
            "<li>Per controllarli, Spark2Code <b>esegue sul tuo computer</b> il codice che crea. "
            "Le librerie necessarie vengono installate in un ambiente separato dentro la cartella del progetto, "
            "non nel Python del sistema.</li>"
            "<li>L'idea e il codice vengono inviati a Groq per essere elaborati. Non scrivere dati personali o segreti nell'idea.</li>"
            "<li>È una beta: a volte il revisore non riesce ad approvare un passo. In quel caso puoi guardare i file "
            "e chiedere una modifica.</li>"
            "</ul>"
        ))
        layout.addStretch(1)


class SetupWizard(QWizard):
    def __init__(self, settings: Settings, parent=None, start_at_key: bool = False) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Guida iniziale di Spark2Code")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setMinimumSize(640, 520)
        self.setButtonText(QWizard.WizardButton.NextButton, "Avanti")
        self.setButtonText(QWizard.WizardButton.BackButton, "Indietro")
        self.setButtonText(QWizard.WizardButton.FinishButton, "Inizia")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Annulla")
        self.python_page = PythonPage()
        self.key_page = KeyPage()
        if not start_at_key:
            self.addPage(WelcomePage())
            self.addPage(self.python_page)
        self.addPage(self.key_page)
        if not start_at_key:
            self.addPage(SafetyPage(settings))

    def accept(self) -> None:
        self.settings.guide_completed = True
        self.settings.save()
        super().accept()
