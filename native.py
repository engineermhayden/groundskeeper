"""Offline setup and single-process ASGI launcher."""
import argparse
import os
from pathlib import Path
import secrets

from groundskeeper.config import configure

ROOT = Path(__file__).resolve().parent


def setup():
    from django.conf import settings
    from django.core.management import call_command

    for path in (settings.MEDIA_ROOT, settings.EMAIL_FILE_PATH):
        Path(path).mkdir(mode=0o700, parents=True, exist_ok=True)
    call_command("migrate", interactive=False)
    call_command("collectstatic", interactive=False, verbosity=0)
    # Earlier checkouts may have already collected these retired browser scripts.
    for stem in ("ai_assistant.js", "ai_settings.js"):
        for suffix in ("", ".gz", ".br"):
            (settings.STATIC_ROOT / "js" / (stem + suffix)).unlink(missing_ok=True)
    call_command("seed_reference_data")
    call_command("seed_accounts")


def initialize_secrets():
    state = ROOT / "data"
    state.mkdir(mode=0o700, exist_ok=True)
    destination = state / ".native-secrets"
    if destination.exists():
        return
    from tempfile import NamedTemporaryFile
    keys = ("DJANGO_SECRET_KEY", "DJANGO_SUPERUSER_PASSWORD", "DEMO_MANAGER_PASSWORD", "DEMO_TECH_PASSWORD")
    with NamedTemporaryFile(mode="w", dir=state, delete=False) as stream:
        temporary = Path(stream.name)
        for key in keys:
            stream.write(f"{key}={secrets.token_urlsafe(48)}\n")
    try:
        os.link(temporary, destination)
    except FileExistsError:
        pass
    finally:
        temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup", "start"])
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.command == "setup":
        initialize_secrets()
    configure()
    import django
    django.setup()
    from django.conf import settings
    if not settings.SECRET_KEY:
        raise SystemExit("Run python native.py setup first.")
    if args.command == "setup":
        setup()
    else:
        import uvicorn
        uvicorn.run("groundskeeper.asgi:application", host="127.0.0.1", port=8080,
                    lifespan="on", ws="websockets-sansio", proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
