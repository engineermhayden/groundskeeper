"""Use the same configuration before selecting settings at every entry point."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def configure():
    load_dotenv(ROOT / ".env", interpolate=False)
    load_dotenv(ROOT / "data" / ".native-secrets", interpolate=False)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "groundskeeper.settings.native")
