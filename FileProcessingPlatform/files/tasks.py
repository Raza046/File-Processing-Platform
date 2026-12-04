from math import ceil
import uuid

from celery import shared_task, chain, chord, Task
from django.db import transaction
from config.celery import app
from pydantic import ValidationError
from files.services.s3_service import ChunkIntegrityError, FileProcessingCancelled, download_from_localstack_s3
from files.services.file_content_hash import calculate_sha256
from pypdf import PdfReader
from PIL import Image
from io import BytesIO
import pandas as pd
from django.utils import timezone

from files.models import File, FileChunkProcessing, ProcessingHistory
from files.services.file_processor import process_file
from files.services.exceptions import (
    TransientStorageError,
    InvalidCSVError,
)
from files.services.processing_failures import (
    fail_processing_attempt,
)


import logging

logger = logging.getLogger(__name__)

"""
Work with the Chord here.

download
process
upload
metadata update in DB
"""


@shared_task(
    name="mfp.health_ping",
    ignore_result=False,
)
def health_ping():
    return "pong"



class MFPChunkTask(Task):
    abstract = True

    def on_failure(
        self, exc, task_id, args, kwargs, einfo
    ):
        # Expected task signature:
        # file_id, attempt_id, chunk_index, start, end

        file_id = args[0]
        attempt_id = args[1]
        chunk_index = args[2]

        # A sibling stopped because the workflow
        # was already cancelled. Preserve the
        # original failure reason.
        if isinstance(exc, FileProcessingCancelled):
            return

        is_corruption = isinstance(
            exc, ChunkIntegrityError
        )

        fail_processing_attempt(
            file_id=file_id,
            attempt_id=attempt_id,
            chunk_index=chunk_index,
            error_code=(
                "CHECKSUM_MISMATCH"
                if is_corruption
                else "CHUNK_PROCESSING_FAILED"
            ),
            error_message=(
                f"Chunk {chunk_index} failed: "
                f"{type(exc).__name__}"
            ),
            corrupted=is_corruption,
        )

        super().on_failure(
            exc, task_id, args, kwargs, einfo
        )


def check_file_cancelled(file_id, attempt_id):
    active = File.objects.filter(
        pk=file_id,
        active_attempt_id=attempt_id,
        status=File.FileStatus.PROCESSING,
        integrity_status=File.IntegrityStatus.VERIFYING,
    ).exists()

    if not active:
        raise FileProcessingCancelled(
            "Processing attempt is no longer active"
        )

def start_file_processing(file_id: int, attempt_id: uuid):

    file = File.objects.get(
        id=file_id,
        active_attempt_id=attempt_id,
        status=File.FileStatus.PROCESSING,
    )

    chain_tasks = []
    # total_chunks = get_chunks(file.file_size)
    
    file_size = file.file_size
    chunk_size = file.chunk_size

    if not file_size or not chunk_size or chunk_size <= 0:
        raise ValueError("Invalid file or chunk size")

    total_chunks = ceil(file_size / chunk_size)

    if len(file.chunk_hashes) != total_chunks:
        raise ValueError(
            "Number of chunk hashes does not match chunk count"
        )

    for chunk_index in range(total_chunks):
        print("INSIDE CHUNK LOOP")
        start  = chunk_index * chunk_size
        end = min(start + chunk_size, file_size) - 1
        # if chunk_index == total_chunks - 1:
        #     end = file.file_size - 1
        # else:
        #     end = start + chunk_size - 1

        print(
            f"Downloading chunk: file_id = {file_id}, start = {start}, end = {end}"
        )

        chain_tasks.append(chain(
            # process_file_chunk.s(file_id, start, end),
            process_csv.si(str(file_id), attempt_id, chunk_index, start, end)
            # process_file_task.s(file_id),
            # upload_file_chunk.s(file_id),
        ))
    print(chain_tasks)

    body = call_back.s(
        str(file_id),
        str(attempt_id),
    )

    body.on_error(
        workflow_failed.s(
            str(file_id),
            str(attempt_id),
        )
    )
    result = chord(chain_tasks)(body)

    print(f"Result: {result}")
    return result


# @app.task
# def call_back(results, file_id, attempt_id):
#     # file_instance = File.objects.get(id=file_id)

#     metadata = {
#         "total_chunks": len(results),
#         "all_chunks_verified": all(
#             result["integrity_verified"]
#             for result in results
#         ),
#     }

#     # file_instance.metadata = metadata
#     # file_instance.status =  File.FileStatus.COMPLETED
#     # file_instance.integrity_status = File.IntegrityStatus.VERIFIED
#     # file_instance.save(
#     #     update_fields=["metadata", "status", "integrity_status"]
#     # )

#     updated = File.objects.filter(
#         id=file_id,
#         status=File.FileStatus.PROCESSING,
#         integrity_status=File.IntegrityStatus.VERIFYING
#     ).update(
#         metadata=metadata,
#         status=File.FileStatus.COMPLETED,
#         integrity_status = File.IntegrityStatus.VERIFIED
#     )

#     if updated != 1:
#         raise ValueError("File cannot be finalized in its current state")

#     return metadata

@app.task(name="files.tasks.call_back")
def call_back(results, file_id, attempt_id):
    # Use the expected chunk count stored for
    # this processing attempt in production.
    if not results:
        raise ValueError("No chunk results received")

    if not all(
        result.get("integrity_verified") is True
        for result in results
    ):
        raise ValueError("Not all chunks verified")

    metadata = {
        "total_chunks": len(results),
        "all_chunks_verified": True,
    }

    with transaction.atomic():
        file = (
            File.objects
            .select_for_update()
            .get(pk=file_id)
        )

        if (
            str(file.active_attempt_id) != str(attempt_id)
            or file.status != File.FileStatus.PROCESSING
            or file.integrity_status
                != File.IntegrityStatus.VERIFYING
        ):
            raise ValueError(
                "Cannot finalize failed or stale workflow"
            )

        history_updated = ProcessingHistory.objects.filter(
            file_id=file_id,
            attempt_id=attempt_id,
            status=ProcessingHistory.ProcessingStatus.PROCESSING,
        ).update(
            status=ProcessingHistory.ProcessingStatus.COMPLETED,
            processing_completed_at=timezone.now(),
        )

        if history_updated != 1:
            raise ValueError(
                "Processing attempt is no longer active"
            )

        File.objects.filter(
            pk=file_id,
            active_attempt_id=attempt_id,
            status=File.FileStatus.PROCESSING,
            integrity_status=File.IntegrityStatus.VERIFYING,
        ).update(
            metadata=metadata,
            status=File.FileStatus.COMPLETED,
            integrity_status=File.IntegrityStatus.VERIFIED,
        )

    return metadata


@app.task
def process_file_chunk(file_id: int, start: int, end: int):
    pass
    # file_instance = File.objects.get(id=file_id)

    # content_type = file_instance.file_type

    # if content_type.startswith("image/"):
    #     return process_image.delay(str(file_instance.id))

    # elif content_type == "application/pdf":
    #     return process_pdf.delay(str(file_instance.id))

    # elif content_type in [
    #     "txt",
    #     "application/csv",
    #     "application/vnd.ms-excel",
    # ]:
    #     return process_csv(
    #         str(file_instance.id), file_instance.processing_history.attempt_id,
    #         str(start), str(end)
    #     )

    # else:
    #     raise ValueError(f"Unsupported file type: {content_type}")


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def process_pdf(self, file_instance_id):

    file_instance = File.objects.get(id=file_instance_id)

    file_obj = file_instance.file.open("rb")

    reader = PdfReader(file_obj)

    extracted_text = ""

    for page in reader.pages:
        text = page.extract_text()

        if text:
            extracted_text += text

    file_instance.extracted_text = extracted_text

    file_instance.save(
        update_fields=[
            "extracted_text"
        ]
    )

    return extracted_text



@shared_task(
    bind=True,
    base=MFPChunkTask,
    autoretry_for=(TransientStorageError,),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
)
def process_csv(self, file_instance_id, attempt_id, chunk_index, start, end):

    print("-------INSIDE PROCESS CSV-----------")
    # file_obj = file_instance.file.open("rb")
    file_instance = File.objects.only(
        "file_name",
        "chunk_hashes"
    ).get(id=file_instance_id)

    chunk = FileChunkProcessing.objects.get(
        processing_job__attempt_id=attempt_id,
        processing_job__file_id=file_instance_id,
        chunk_index=chunk_index,
    )

    if chunk.status == "completed":
        return chunk.metadata

    updated = FileChunkProcessing.objects.filter(
        id=chunk_index,
        status="pending",
    ).update(
        status="processing",
    )
    if updated != 1:
        raise FileProcessingCancelled(
            "File already in a processing state!"
        )

    # STEP 1 — Check before downloading
    check_file_cancelled(file_instance_id, attempt_id)

    # Download the file from S3.

    expected_hash = file_instance.chunk_hashes[
            chunk_index
        ]

    downloaded_file_response = download_from_localstack_s3(
        bucket_name="my-bucket",
        object_key=file_instance.file_name,
        start=start,
        end=end,
        expected_hash=expected_hash
    )

    check_file_cancelled(file_instance_id, attempt_id)
    # FileChunkProcessing.objects.create(
    #     processing_job=file_instance.processing_history,
    #     chunk_index=chunk_index, status="processing"
    # )

    try:
        file_content = downloaded_file_response["content"]
        print("++++++++++++++++++++++++++++")
        print("++++++++++++++++++++++++++++")
        print(downloaded_file_response["content"])
        print(file_content[:10])
        print("++++++++++++++++++++++++++++")
        print("++++++++++++++++++++++++++++")
        df = pd.read_csv(BytesIO(file_content))


    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise InvalidCSVError(
            "CSV content could not be parsed"
        ) from exc

    return {
        "chunk_index": chunk_index,
        "rows": len(df),
        "columns": len(df.columns),
        "integrity_verified": True,
    }


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def process_image(self, file_instance_id):

    file_instance = File.objects.get(id=file_instance_id)
    file_obj = file_instance.file.open("rb")

    image = Image.open(file_obj)

    width, height = image.size
    image_format = image.format

    thumbnail_size = (200, 200)

    image.thumbnail(thumbnail_size)

    thumb_io = BytesIO()

    image.save(thumb_io, format=image_format)

    thumb_io.seek(0)

    # TODO:
    # upload thumbnail to S3

    metadata = {
        "width": width,
        "height": height,
        "format": image_format,
    }

    file_instance.metadata = metadata
    file_instance.status = File.FileStatus.COMPLETED

    file_instance.save(update_fields=["metadata", "status"])

    return metadata


@app.task(name="files.tasks.workflow_failed")
def workflow_failed(
    request,
    exc,
    traceback,
    file_id,
    attempt_id,
):
    fail_processing_attempt(
        file_id=file_id,
        attempt_id=attempt_id,
        error_code="CHORD_FAILED",
        error_message=(
            "A processing task failed: "
            f"{type(exc).__name__}"
        ),
    )
