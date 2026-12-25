"""Object storage in S3 and what speaks its protocol (MinIO, Cloudflare R2,
...). Needs the ``s3`` extra (``templum[s3]``).

The setup creates one ``S3Client(config.S3)``, registers it and passes it to
an ``S3ObjectStorage`` per bucket.
"""

from templum.batteries.s3.client import S3Client
from templum.batteries.s3.config import S3Config
from templum.batteries.s3.object_storage import S3ObjectStorage

__all__ = ["S3Client", "S3Config", "S3ObjectStorage"]
