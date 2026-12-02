"""Background threads, so the window stays responsive while the agents work."""

from __future__ import annotations

import traceback
from typing import Any

from PySide6.QtCore import QThread, Signal

from app.config import AppConfig
from app.llm import check_api_key
from app.runner import run_steps
from app.tools.python_env import find_python, python_version


def friendly_error(message: str) -> str:
    """Turn a technical error into a sentence the user can act on."""
    lower = message.lower()
    if "groq_api_key is not set" in lower:
        return "Manca la chiave Groq. Aprila da Impostazioni e incollala."
    if "authentication failed" in lower or "401" in lower:
        return "Groq non accetta la chiave. Controllala in Impostazioni o creane una nuova."
    if "not reachable" in lower or "connecterror" in lower:
        return "Non riesco a raggiungere Groq. Controlla la connessione a internet."
    if "rate limit" in lower or "429" in lower:
        return "Hai raggiunto il limite del piano gratuito di Groq. Aspetta qualche minuto e riprova."
    if "model not found" in lower:
        return "Il modello scelto non esiste su Groq. Cambialo in Impostazioni."
    if "recursion" in lower:
        return "Il lavoro ha richiesto troppi passaggi ed è stato interrotto."
    return f"Qualcosa è andato storto: {message}"


class RunWorker(QThread):
    step = Signal(str, dict)
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, config: AppConfig, state: dict[str, Any], refine: bool) -> None:
        super().__init__()
        self.config = config
        self.state = state
        self.refine = refine
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        last: dict[str, Any] = dict(self.state)
        try:
            for name, state in run_steps(self.config, self.state, refine=self.refine, should_stop=lambda: self._stop):
                last = state
                if name in ("done", "stopped"):
                    break
                self.step.emit(name, state)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            traceback.print_exc()
            self.failed.emit(friendly_error(str(exc)))
            return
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
