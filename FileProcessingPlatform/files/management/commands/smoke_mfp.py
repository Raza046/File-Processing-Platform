
import os

import boto3
from celery import current_app
from django.core.management.base import BaseCommand, CommandError
from django.core.management import call_command
from django.db import connection


class Command(BaseCommand):
    help = "Verify critical MFP dependencies"

    def handle(self, *args, **options):
        try:
            # 1. Django
            call_command("check")
            self.stdout.write("[OK] Django")

            # 2. PostgreSQL
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                assert cursor.fetchone()[0] == 1

            self.stdout.write("[OK] PostgreSQL")

            # 3. LocalStack S3
            s3 = boto3.client(
                "s3",
                endpoint_url=os.environ["AWS_ENDPOINT_URL"],
                region_name=os.environ.get(
                    "AWS_DEFAULT_REGION", "us-east-1"
                ),
                aws_access_key_id=os.environ.get(
                    "AWS_ACCESS_KEY_ID", "test"
                ),
                aws_secret_access_key=os.environ.get(
                    "AWS_SECRET_ACCESS_KEY", "test"
                ),
            )

            s3.head_bucket(
                Bucket=os.environ["S3_BUCKET_NAME"]
            )

            self.stdout.write("[OK] S3 bucket")

            # 4. RabbitMQ + Celery + Redis
            result = current_app.send_task(
                "mfp.health_ping",
                queue="celery",
            )

            if result.get(timeout=10) != "pong":
                raise CommandError(
                    "Celery health task returned incorrect result"
                )

            self.stdout.write("[OK] RabbitMQ")
            self.stdout.write("[OK] Celery worker")
            self.stdout.write("[OK] Redis result backend")

            self.stdout.write(
                self.style.SUCCESS(
                    "All MFP smoke tests passed!"
                )
            )

        except Exception as exc:
            raise CommandError(
                f"MFP smoke test failed: {exc}"
            ) from exc
