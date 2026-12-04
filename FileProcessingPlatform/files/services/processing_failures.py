import logging

from django.db import transaction
from django.utils import timezone

from files.models import File, ProcessingHistory

logger = logging.getLogger(__name__)


def fail_processing_attempt(
    *,
    file_id,
    attempt_id,
    error_code,
    error_message,
    chunk_index=None,
    corrupted=False,
):
    with transaction.atomic():

        # Serialize terminal-state changes on the parent File.
        file = (
            File.objects
            .select_for_update()
            .get(pk=file_id)
        )

        # A previous attempt must not fail the current one.
        if str(file.active_attempt_id) != str(attempt_id):
            return False

        # Do not overwrite an existing terminal state
        # or its original root-cause error.
        history_updated = ProcessingHistory.objects.filter(
            file_id=file_id,
            attempt_id=attempt_id,
            status__in=[
                ProcessingHistory.ProcessingStatus.PENDING,
                ProcessingHistory.ProcessingStatus.PROCESSING,
            ],
        ).update(
            status=ProcessingHistory.ProcessingStatus.FAILED,
            error_code=error_code,
            error_message=error_message[:500],
            failed_chunk_index=chunk_index,
            processing_completed_at=timezone.now(),
        )

        if history_updated != 1:
            return False

        File.objects.filter(
            pk=file_id,
            active_attempt_id=attempt_id,
            status=File.FileStatus.PROCESSING,
        ).update(
            status=File.FileStatus.FAILED,
            integrity_status=(
                File.IntegrityStatus.CORRUPTED
                if corrupted
                else File.IntegrityStatus.VERIFYING
            ),
        )

    logger.error(
        "MFP failure: file=%s attempt=%s chunk=%s code=%s",
        file_id,
        attempt_id,
        chunk_index,
        error_code,
    )

    return True
