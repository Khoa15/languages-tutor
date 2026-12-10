"""File storage behind an interface (disk volume in the MVP, MinIO/S3 later).

Paths are built only from database IDs, never from user-supplied names (no path traversal)."""

import os
import shutil
import uuid
from pathlib import Path

from tutor.config import get_settings


class DiskStorage:
    def __init__(self, root: str | None = None):
        self.root = Path(root or get_settings().data_dir) / "uploads"

    def _user_dir(self, user_id: uuid.UUID | str) -> Path:
        return self.root / str(uuid.UUID(str(user_id)))

    def path(self, user_id: uuid.UUID | str, document_id: uuid.UUID | str) -> Path:
        return self._user_dir(user_id) / str(uuid.UUID(str(document_id)))

    def allocate(self, user_id, document_id, size: int) -> None:
        p = self.path(user_id, document_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "wb") as f:
            f.truncate(size)  # sparse file; parts are written at their offset

    def write_at(self, user_id, document_id, offset: int, data: bytes) -> None:
        fd = os.open(self.path(user_id, document_id), os.O_WRONLY)
        try:
            os.pwrite(fd, data, offset)
        finally:
            os.close(fd)

    def write_all(self, user_id, document_id, data: bytes) -> None:
        p = self.path(user_id, document_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def size(self, user_id, document_id) -> int:
        return self.path(user_id, document_id).stat().st_size

    def delete(self, user_id, document_id) -> None:
        self.path(user_id, document_id).unlink(missing_ok=True)

    def delete_user(self, user_id) -> None:
        shutil.rmtree(self._user_dir(user_id), ignore_errors=True)


def storage() -> DiskStorage:
    return DiskStorage()
