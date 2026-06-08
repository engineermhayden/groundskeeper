"""
Audit stored AI keys for undecryptable ciphertext (Step 13).

A BYOK secret is encrypted at rest with Fernet using the key resolved in
``ai.crypto`` (``FERNET_KEY`` when set, else derived from ``SECRET_KEY``). If that
key changes after a secret was stored, the old ciphertext can no longer be
decrypted and any AI request routed through it would fail. This command scans
every :class:`~ai.models.AIKey` and reports which ones can no longer be
decrypted, so the affected keys can be re-entered.

Usage::

    python manage.py audit_ai_keys              # report only
    python manage.py audit_ai_keys --mark-invalid  # also flag bad keys invalid

``--mark-invalid`` sets ``validation_state=invalid`` on each undecryptable key so
the UI prompts a re-entry; it never deletes or rewrites the stored secret.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from ai.crypto import DecryptionError
from ai.models import AIKey


class Command(BaseCommand):
    help = "Report AI keys whose stored secret can no longer be decrypted."

    def add_arguments(self, parser):
        parser.add_argument(
            "--mark-invalid",
            action="store_true",
            help="Mark each undecryptable key as invalid so the UI prompts re-entry.",
        )

    def handle(self, *args, **options):
        mark_invalid = options["mark_invalid"]

        total = 0
        bad = 0
        for key in AIKey.objects.all().order_by("organization_id", "scope", "-created_at"):
            total += 1
            try:
                key.get_key()
                continue
            except DecryptionError:
                bad += 1
            except Exception as exc:  # noqa: BLE001 - surface any other decode issue
                bad += 1
                self.stderr.write(
                    self.style.WARNING(
                        f"  key id={key.pk} raised {type(exc).__name__}: {exc}"
                    )
                )

            who = key.user.email if key.user_id else key.organization.name
            self.stdout.write(
                self.style.ERROR(
                    f"UNDECRYPTABLE  id={key.pk}  org={key.organization.name!r}  "
                    f"scope={key.scope}  who={who!r}  hint={key.masked_display}"
                )
            )

            if mark_invalid:
                key.mark_invalid("Secret could not be decrypted; please re-enter the key.")
                key.save(
                    update_fields=[
                        "validation_state",
                        "last_validated_at",
                        "validation_error",
                    ]
                )

        if bad == 0:
            self.stdout.write(
                self.style.SUCCESS(f"All {total} AI key(s) decrypt cleanly.")
            )
            return

        suffix = " (marked invalid)" if mark_invalid else ""
        self.stdout.write(
            self.style.WARNING(
                f"{bad} of {total} AI key(s) are undecryptable{suffix}. "
                "Re-enter these keys to re-encrypt them under the current FERNET_KEY."
            )
        )
