import os
import tempfile
from contextlib import suppress
from pathlib import Path

from cryptography.fernet import Fernet

from app.core.config import Settings


def get_encryption_key(settings: Settings) -> str:
    configured = settings.telegram_encryption_key.get_secret_value()
    if configured:
        Fernet(configured.encode())
        return configured
    path = Path(settings.telegram_key_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        descriptor, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(Fernet.generate_key())
            with suppress(FileExistsError):
                os.link(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    key = path.read_text(encoding="ascii").strip()
    Fernet(key.encode())
    return key
