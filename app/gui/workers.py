"""Background threads, so the window stays responsive while the agents work."""

from __future__ import annotations

import traceback
from typing import Any

from PySide6.QtCore import QThread, Signal

from app.config import AppConfig
import app.llm as llm
from app.llm import PREFERRED_MODELS, check_api_key, choose_model, list_models
from app.runner import run_steps
from app.tools.python_env import find_python, python_version


def friendly_error(message: str) -> str:
    """Turn a technical error into a sentence the user can act on."""
    lower = message.lower()
    if "groq_api_key is not set" in lower:
        return "Manca la chiave Groq. Aprila da Impostazioni e incollala."
    if "model not found" in lower:
        return "Il modello scelto non è disponibile su Groq. Scegline un altro in Impostazioni."
    if "authentication failed" in lower:
        return "Groq non accetta la chiave. Controllala in Impostazioni o creane una nuova."
    if "not reachable" in lower or "connecterror" in lower:
        return "Non riesco a raggiungere Groq. Controlla la connessione a internet."
    if "too large" in lower:
        return "La richiesta supera i limiti del piano gratuito di Groq. Prova un'idea più piccola o un altro modello in Impostazioni."
    if "timeout" in lower:
        return "Groq non ha risposto in tempo. Riprova tra poco."
    if "daily quota used on every" in lower or "per day" in lower:
        return "Hai finito la quota giornaliera di Groq su tutte le chiavi e i modelli disponibili. Riprova più tardi o aggiungi una chiave di riserva in Impostazioni."
    if "rate limit" in lower or "429" in lower:
        return "Hai raggiunto il limite del piano gratuito di Groq. Aspetta qualche minuto e riprova."
    if "recursion" in lower:
        return "Il lavoro ha richiesto troppi passaggi ed è stato interrotto."
    return f"Qualcosa è andato storto: {message}"


class RunWorker(QThread):
    step = Signal(str, dict)
    finished_ok = Signal(dict)
    failed = Signal(str, str)
    model_changed = Signal(str, str)
    notice = Signal(str)

    def __init__(self, config: AppConfig, state: dict[str, Any], refine: bool) -> None:
        super().__init__()
        self.config = config
        self.state = state
        self.refine = refine
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def _check_model(self) -> None:
        """Make sure the chosen model is one this key can use; switch if not."""
        if self.config.use_mock_llm or not self.config.api_key:
            return
        available = list_models(self.config.api_key)
        if not available:
            return
        chosen = choose_model(self.config.groq_model, available)
        if chosen != self.config.groq_model:
            old = self.config.groq_model
            self.config.groq_model = chosen
            self.model_changed.emit(old, chosen)
        # Each model has its own daily quota: the others are a reserve.
        self.config.fallback_models = [m for m in PREFERRED_MODELS if m in available and m != chosen]

    def run(self) -> None:
        last: dict[str, Any] = dict(self.state)
        previous_notify = llm.notify
        llm.notify = self.notice.emit  # waits and switches appear in the diary
        try:
            self._check_model()
            for name, state in run_steps(self.config, self.state, refine=self.refine, should_stop=lambda: self._stop):
                last = state
                if name in ("done", "stopped"):
                    break
                self.step.emit(name, state)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            traceback.print_exc()
            self.failed.emit(friendly_error(str(exc)), str(exc))
            return
        finally:
            llm.notify = previous_notify
        self.finished_ok.emit(last)


class KeyCheckWorker(QThread):
    result = Signal(bool, str)

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key

    def run(self) -> None:
        ok, reason = check_api_key(self.key)
        self.result.emit(ok, reason)


class PythonCheckWorker(QThread):
    result = Signal(list, str)

    def run(self) -> None:
        cmd = find_python()
        self.result.emit(cmd, python_version(cmd))
