from rest_framework.exceptions import APIException


class FileConflict(APIException):
    status_code = 409
    default_detail = "File cannot be processed in its current state."
    default_code = "FILE_STATE_CONFLICT"


class FileIntegrityError(APIException):
    status_code = 422
    default_detail = "File integrity verification failed."
    default_code = "CHECKSUM_MISMATCH"


class DependencyUnavailable(APIException):
    status_code = 503
    default_detail = "A required service is temporarily unavailable."
    default_code = "SERVICE_UNAVAILABLE"
