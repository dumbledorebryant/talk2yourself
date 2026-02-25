import uuid

import structlog
from botocore.exceptions import ClientError

from app.config import settings
from app.tools.base import BaseTool

logger = structlog.get_logger()


class FileStorageTool(BaseTool):
    """
    Object storage adapter backed by AWS S3.

    Uploads binary content (PDFs) and returns pre-signed URLs for
    secure, time-limited client access. Pre-signed URLs mean the client
    downloads directly from S3, keeping our API server out of the data path.

    To swap to GCS or Azure Blob: implement the same interface in a new class
    and update the DI binding in the API layer. Skills are unaffected.
    """

    name = "file_storage"
    description = "Object storage for generated PDFs via AWS S3"

    def __init__(self):
        import boto3

        self._s3 = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION,
        )
        self._bucket = settings.S3_BUCKET_NAME

    async def upload_file(
        self, content: bytes, key: str, content_type: str = "application/pdf"
    ) -> str:
        """Upload bytes to S3. Returns the object key on success."""
        try:
            self._s3.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=content,
                ContentType=content_type,
                # Enforce private access; use pre-signed URLs for retrieval
                ACL="private",
            )
            logger.info("s3_upload_success", bucket=self._bucket, key=key)
            return key
        except ClientError as e:
            logger.error("s3_upload_failed", key=key, error=str(e))
            raise

    async def generate_presigned_url(self, key: str, expires_in: int = 3600) -> str:
        """
        Generate a pre-signed GET URL.
        Default expiry: 1 hour. Reports use 7 days (604800s).
        """
        try:
            url = self._s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=expires_in,
            )
            return url
        except ClientError as e:
            logger.error("presigned_url_failed", key=key, error=str(e))
            raise

    @staticmethod
    def build_report_key(user_id: uuid.UUID, report_id: uuid.UUID) -> str:
        """Deterministic S3 key for a report PDF. Organized by user for IAM policies."""
        return f"reports/{user_id}/{report_id}.pdf"
