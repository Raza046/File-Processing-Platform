import hashlib
import math
import uuid

import boto3
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from files.services.exceptions import (
    PermanentFileError,
    TransientStorageError,
)
from math import ceil

from django.conf import settings


s3_client = boto3.client(
    "s3",
    # endpoint_url=settings.AWS_S3_ENDPOINT_URL,
    # aws_access_key_id= settings.AWS_ACCESS_KEY_ID,
    # aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
    # region_name=settings.AWS_S3_REGION_NAME,

    endpoint_url= "http://localstack:4566",
    aws_access_key_id= "test",
    aws_secret_access_key= "test",
    region_name= "us-east-1",
)


class ChunkIntegrityError(Exception):
    pass


class FileProcessingCancelled(Exception):
    pass


TRANSIENT_S3_CODES = {
    "InternalError",
    "ServiceUnavailable",
    "SlowDown",
    "RequestTimeout",
    "Throttling",
    "ThrottlingException",
}


def classify_s3_error(exc):
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {})
        code = error.get("Code", "")
        http_status = exc.response.get(
            "ResponseMetadata", {}
        ).get("HTTPStatusCode")

        if code in TRANSIENT_S3_CODES or http_status in {
            429, 500, 502, 503, 504
        }:
            return TransientStorageError(
                "Temporary S3 service failure"
            )

        if code in {"NoSuchKey", "NotFound", "404"}:
            return PermanentFileError(
                "Required S3 object does not exist"
            )

        return PermanentFileError(
            "S3 rejected the storage request"
        )

    if isinstance(
        exc,
        (
            ConnectTimeoutError,
            ReadTimeoutError,
            EndpointConnectionError,
            ConnectionError,
            TimeoutError,
        ),
    ):
        return TransientStorageError(
            "Temporary S3 connection failure"
        )

    return exc


def download_from_localstack_s3(bucket_name, object_key, start, end, expected_hash):
    # Initialize the S3 client targeting LocalStack
    try:
        print("--------DOWNLOADING FILE----------")
        # Download the file to your specified local directory
        downloaded_chunk = s3_client.get_object(Bucket=bucket_name, Key=object_key, Range=f"bytes={start}-{end}")
        print(f"Successfully downloaded {object_key} with range : bytes= {start}-{end} ")
        response = {
            "object Key":object_key,
            "data":downloaded_chunk,
            "chunk_range": f"bytes={start}-{end}"
        }
        print(response['data']['Body'])
        print("--------DOWNLOADED FILE----------")


        # Here I have to verify the chunk

        try:
            # read the actual bytes from StreamingBody
            file_content = downloaded_chunk['Body'].read()

        finally:
            # closing the network stream
            downloaded_chunk["Body"].close()

        actual_hash = hashlib.sha256(
        file_content
        ).hexdigest()

        expected_size = end - start + 1

        if (
            len(file_content) != expected_size
            or actual_hash.lower() != expected_hash.lower()
        ):
            raise ChunkIntegrityError(
                f"Integrity failed: key={object_key}, "
                f"range={start}-{end}"
            )

        print("--------CHUNK VERIFIED----------")

        return {
            "object_key": object_key,
            "content": file_content,
            "integrity_verified": True,
            "sha256": actual_hash,
            "size": len(file_content),
        }

    # except ClientError as e:
    #     print("S3 download failed: %s", e)
    #     raise
    except (
        ClientError,
        ConnectTimeoutError,
        ReadTimeoutError,
        EndpointConnectionError,
        ConnectionError,
        TimeoutError,
    ) as exc:
        raise classify_s3_error(exc) from exc


def create_multipart_upload(file_name, file_size):

    key = file_name
    response = s3_client.create_multipart_upload(
        Bucket="my-bucket",
        Key=key
    )
    file_size_in_MBs = file_size / (1024 * 1024) # into MBs
    part_size = math.ceil(file_size_in_MBs / 10) # each part 50MB


    print("=============MULTIPART-UPLOAD===============")
    print(response)
    print("=============MULTIPART-UPLOAD===============")
    return {
        "upload_id": response.get("UploadId"),
        "key":key,
        "total_size":file_size,
        "part_size":part_size
        }


def generate_presigned_upload_url(key, upload_id, part_number):

#    unique_filename = f"{uuid.uuid4()}--{filename}"

    response = s3_client.generate_presigned_url(
        ClientMethod = "upload_part",
        Params={
            "Bucket": settings.AWS_STORAGE_BUCKET_NAME,
            "Key": key,
            "UploadId":upload_id,
            "PartNumber":part_number
        },
        ExpiresIn=3600,
    )

    return response


def complete_multipart_upload(key, upload_id, s3_parts):

    multipart_parts = [
        {
            "PartNumber": part["part_number"],
            "ETag": part["etag"],
        }
        for part in s3_parts
    ]

    response = s3_client.complete_multipart_upload(
        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
        Key=key,
        MultipartUpload={
            'Parts': multipart_parts
        },
        UploadId=upload_id,
    )

    print("=============COMPLETE MULTIPART-UPLOAD===============")
    print(response)
    print("=============COMPLETE MULTIPART-UPLOAD===============")
    return response


def abort_multipart_upload(key, upload_id):

    response = s3_client.abort_multipart_upload(
        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
        Key=key,
        UploadId=upload_id
    )
    print("=============ABORT MULTIPART-UPLOAD===============")
    print(response)
    print("=============ABORT MULTIPART-UPLOAD===============")
    return response


def list_parts_uploaded(key, upload_id):

    paginator = s3_client.get_paginator('list_parts')

    pages = paginator.paginate(
        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
        Key=key,
        UploadId=upload_id
    )
    print("=============LIST PARTS-UPLOADED===============")
    print(pages)
    print("=============LIST PARTS-UPLOADED===============")

    parts = []

    for page in pages:
        for part in page.get("Parts", []):
            parts.append({
                "part_number": part["PartNumber"],
                "etag": part["ETag"],
                "size": part["Size"],
            })

    return sorted(parts, key=lambda p: p["part_number"])


def calculate_missing_parts(uploaded_parts):

    file_size = 50 * 1024 * 1024
    part_size = 10 * 1024 * 1024

    total_parts = ceil(file_size / part_size)

    uploaded_numbers = {
        part["part_number"]
        for part in uploaded_parts
    }

    expected_numbers = set(range(1, total_parts + 1))

    return sorted(expected_numbers - uploaded_numbers)

