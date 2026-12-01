
import os
import boto3

from botocore.exceptions import ClientError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Initialize LocalStack S3 bucket"

    def handle(self, *args, **options):
        bucket_name = os.getenv("S3_BUCKET_NAME", "my-bucket")

        s3 = boto3.client(
            "s3",
            endpoint_url=os.getenv(
                "AWS_ENDPOINT_URL",
                "http://localstack:4566",
            ),
            region_name="us-east-1",
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
        )

        try:
            s3.head_bucket(Bucket=bucket_name)

            self.stdout.write(
                self.style.SUCCESS(
                    f"S3 bucket '{bucket_name}' already exists."
                )
            )

        except ClientError as exc:
            code = exc.response["Error"]["Code"]

            if code not in ("404", "NoSuchBucket", "NotFound"):
                raise CommandError(
                    f"Failed to check S3 bucket: {exc}"
                ) from exc

            try:
                s3.create_bucket(Bucket=bucket_name)

                self.stdout.write(
                    self.style.SUCCESS(
                        f"S3 bucket '{bucket_name}' created successfully."
                    )
                )

            except ClientError as exc:
                raise CommandError(
                    f"Failed to create S3 bucket: {exc}"
                ) from exc
