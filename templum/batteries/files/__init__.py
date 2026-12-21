"""File storage: the bytes of files, kept outside the database.

Entities keep the ``key`` of a file; handlers and the api put and get the
bytes through ``BaseFileStorage``. Missing files raise ``FileNotFoundError``.
"""

from templum.batteries.files.base import BaseFileStorage, StoredFile
from templum.batteries.files.local import LocalFileStorage
from templum.batteries.files.s3 import S3Client, S3FileStorage

__all__ = [
    "BaseFileStorage",
    "LocalFileStorage",
    "S3Client",
    "S3FileStorage",
    "StoredFile",
]
