"""User settings: preferences in a JSON file, the API key in the Windows Credential Manager."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

KEYRING_SERVICE = "Spark2Code"
KEYRING_USER = "groq_api_key"
KEYRING_BACKUP_USER = "groq_api_key_2"
from app.config import DEFAULT_MODEL


def settings_dir() -> Path:
    base = os.getenv("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Spark2Code"


def default_projects_dir() -> Path:
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "Spark2Code"


@dataclass
class Settings:
    model: str = DEFAULT_MODEL
    projects_dir: str = ""
    guide_completed: bool = False

    @property
    def projects_path(self) -> Path:
        return Path(self.projects_dir) if self.projects_dir else default_projects_dir()

    @classmethod
    def load(cls) -> "Settings":
        path = settings_dir() / "impostazioni.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self) -> None:
        folder = settings_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "impostazioni.json").write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


# The key never goes in a plain file: keyring stores it in the Windows
# Credential Manager, protected by the user's Windows account.
_session_key = ""


def _keyring():
    """keyring with the Windows backend chosen explicitly (a compiled program
    cannot always discover backends on its own)."""
    import keyring

    if os.name == "nt":
        try:
            from keyring.backends.Windows import WinVaultKeyring

            if not isinstance(keyring.get_keyring(), WinVaultKeyring):
                keyring.set_keyring(WinVaultKeyring())
        except Exception:
            pass
    return keyring


def load_api_key() -> str:
    if _session_key:
        return _session_key
    try:
        keyring = _keyring()

        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER) or ""
    except Exception:
        return ""


def save_api_key(key: str) -> bool:
    """Save the key in the Credential Manager. Returns False if that is not possible;
    the key is then kept in memory for this session only."""
    global _session_key
    key = key.strip()
    try:
        keyring = _keyring()

        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
        _session_key = ""
        return True
    except Exception:
        _session_key = key
        return False


def load_backup_key() -> str:
    """The second Groq key, used when the first one reaches its limits."""
    try:
        return _keyring().get_password(KEYRING_SERVICE, KEYRING_BACKUP_USER) or ""
    except Exception:
        return ""


def save_backup_key(key: str) -> bool:
    try:
        _keyring().set_password(KEYRING_SERVICE, KEYRING_BACKUP_USER, key.strip())
        return True
    except Exception:
        return False


def delete_backup_key() -> None:
    try:
        _keyring().delete_password(KEYRING_SERVICE, KEYRING_BACKUP_USER)
    except Exception:
        pass


def delete_api_key() -> None:
    global _session_key
    _session_key = ""
    try:
        keyring = _keyring()

        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        pass


def mask_key(key: str) -> str:
    if len(key) <= 8:
        return "•" * len(key)
    return key[:4] + "•" * 8 + key[-4:]
