
class TransientStorageError(Exception):
    """Temporary S3/network failure; safe to retry."""


class PermanentFileError(Exception):
    """Invalid or missing input; retrying won't help."""


class InvalidCSVError(PermanentFileError):
    """CSV content is invalid for this processor."""
