"""Serve stored bytes only after the calling view has authorized the object."""
import mimetypes
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404


class PrivateStorage(FileSystemStorage):
    def path(self, name):
        path = Path(super().path(name)).resolve()
        if not path.is_relative_to(Path(self.location).resolve()):
            raise SuspiciousFileOperation("File outside the media directory")
        return str(path)


def private_file(name, filename=None):
    root = Path(settings.MEDIA_ROOT).resolve()
    path = (root / str(name or "")).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise Http404
    # Constrain inline media with a sandbox and block subresource loads.
    mime = mimetypes.guess_type(filename or path.name)[0]
    inline = mime in {"image/svg+xml", "image/jpeg", "image/png", "image/webp", "image/gif", "video/mp4", "audio/mpeg"}
    response = FileResponse(path.open("rb"), as_attachment=not inline,
                            filename=filename or path.name,
                            content_type=mime if inline else "application/octet-stream")
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
