
import time

from django.core.management.base import BaseCommand, CommandError

from files.models import File
from files.tasks import start_file_processing


class Command(BaseCommand):
    help = "Submit Celery chain-and-chord workflows for load testing."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file-id",
            type=str,
            required=True,
            help="Existing File database record ID.",
        )
        parser.add_argument(
            "--count",
            type=int,
            default=100,
            help="Number of workflows to submit.",
        )
        parser.add_argument(
            "--rate",
            type=float,
            default=10.0,
            help="Target workflow submissions per second.",
        )

    def handle(self, *args, **options):
        file_id = options["file_id"]
        count = options["count"]
        rate = options["rate"]

        if count < 1:
            raise CommandError("--count must be at least 1")

        if rate <= 0:
            raise CommandError("--rate must be greater than 0")

        if not File.objects.filter(id=file_id).exists():
            raise CommandError(f"File ID {file_id} does not exist")

        self.stdout.write(
            f"Starting load test: file_id={file_id}, "
            f"workflows={count}, target_rate={rate}/sec"
        )

        started_at = time.monotonic()
        submitted = 0
        failed_submissions = 0

        for i in range(count):
            # Pace submissions at the requested rate.
            target_time = started_at + (i / rate)
            wait_time = target_time - time.monotonic()

            if wait_time > 0:
                time.sleep(wait_time)

            try:
                result = start_file_processing(file_id)
                submitted += 1

                # self.stdout.write(
                #     f"Submitted {submitted}/{count} "
                #     f"workflow_id={result.id}"
                # )

            except Exception as exc:
                failed_submissions += 1
                self.stderr.write(
                    f"Submission {i + 1} failed: {exc}"
                )

        elapsed = time.monotonic() - started_at
        actual_rate = submitted / elapsed if elapsed > 0 else 0

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Submission phase finished"))
        self.stdout.write(f"Requested workflows: {count}")
        self.stdout.write(f"Submitted workflows: {submitted}")
        self.stdout.write(f"Failed submissions: {failed_submissions}")
        self.stdout.write(f"Elapsed time: {elapsed:.2f} seconds")
        self.stdout.write(f"Actual submission rate: {actual_rate:.2f}/sec")
        self.stdout.write(
            "Monitor task completion and failures in Flower."
        )
