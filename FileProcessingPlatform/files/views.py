from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from rest_framework.viewsets import ReadOnlyModelViewSet
from rest_framework.generics import CreateAPIView, GenericAPIView, RetrieveAPIView, UpdateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action
from rest_framework import status
from rest_framework.response import Response
from rest_framework.exceptions import APIException

from files.permissions import IsOwnerOfFilePermission
from files.tasks import process_file_chunk, start_file_processing
from files.models import File, ProcessingHistory, FileChunkProcessing
from files.pagination import FileListPagination, ProcesingHistoryPagination
from files.serializers import ( CompleteMultipartUploadSerializer, FileListSerializer, FileProcessingHistorySerializer, FileUpdateSerializer,
                                FileUploadSerializer, GeneratePreSignedUrlSerializer, AbortMultipartUploadSerializer, ListPartsUploadedSerializer )
from files.services.s3_service import generate_presigned_upload_url, create_multipart_upload, complete_multipart_upload, list_parts_uploaded, abort_multipart_upload, calculate_missing_parts
# Create your views here.



def health_check(request):
    return JsonResponse({"status": "ok"}, status=200)

class FilesListView(ReadOnlyModelViewSet):
    serializer_class = FileListSerializer
    queryset = File.objects.select_related("uploaded_by")
    pagination_class = FileListPagination
    permission_classes = [IsAuthenticated]
    ordering = ["-created_at"]
    # filter_backends = []
    search_fields = [
        "file_name",
        "file_type",
    ]


class FileProcessingHistoryView(ReadOnlyModelViewSet):
    serializer_class = FileProcessingHistorySerializer
    queryset = ProcessingHistory.objects.select_related("file")
    pagination_class = ProcesingHistoryPagination
    permission_classes = [IsAuthenticated]
    ordering = ["-created_at"]
    # filter_backends = []
    search_fields = [
        "file_name",
        "file_type",
    ]



class InitiateFileUploadView(CreateAPIView):
    serializer_class = FileUploadSerializer
    model = File
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_instance = serializer.save()

        # presigned_url = generate_presigned_upload_url(
        #     file_instance.file_name
        #     )

        multipart_upload_response = create_multipart_upload(
            file_instance.file_name, file_instance.file_size
            )

        file_instance.storage_path = multipart_upload_response['key']
        file_instance.save(update_fields=['storage_path'])

        return Response(multipart_upload_response,
            # {
            #     "id": file_instance.id,
            #     "file_name": file_instance.file_name,
            #     "upload_id":presigned_url['upload_url'],
            # },
            status = status.HTTP_200_OK
        )


class GeneratePreSignedUrlView(CreateAPIView):
    serializer_class = GeneratePreSignedUrlSerializer
    model = File
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        response = serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        presigned_url = generate_presigned_upload_url(
            data["key"],
            data["upload_id"],
            data["part_number"]
        )

        print(presigned_url)

        return Response(presigned_url, status = status.HTTP_200_OK)


class CompleteFileUploadView(CreateAPIView):
    serializer_class = CompleteMultipartUploadSerializer
    model = File
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        print("=========COMPLETE VALIDATED DATA==========")
        print(data)
        print("=========COMPLETE VALIDATED DATA==========")
        response = complete_multipart_upload(
            data["key"],
            data["upload_id"],
            data["part_number"]
        )

        print(response)

        return Response(response, status = status.HTTP_200_OK)



class AbortMultipartUploadView(CreateAPIView):
    serializer_class = AbortMultipartUploadSerializer
    model = File
    permission_classes = [IsAuthenticated, IsOwnerOfFilePermission]

    def post(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        response = abort_multipart_upload(
            data["key"],
            data["upload_id"],
            # data["part_number"]
        )

        print(response)

        return Response(response, status = status.HTTP_200_OK)


class ListPartsUploadedView(CreateAPIView):
    serializer_class = ListPartsUploadedSerializer
    model = File
    permission_classes = [IsAuthenticated, IsOwnerOfFilePermission]

    def post(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        response = list_parts_uploaded(
            data["key"],
            data["upload_id"]
        )
        print("=========FINAL RESPONSE============")
        print(response)
        print("=========FINAL RESPONSE============")
        response.append({'missing_parts': calculate_missing_parts(response)})

        return Response(response, status = status.HTTP_200_OK)


class FileProcessingConflict(APIException):
    status_code = 409
    default_detail = "File is already processing or not ready."
    default_code = "file_processing_conflict"

class StartProcessingFileView(GenericAPIView):
    serializer_class = None
    model = File
    queryset = File.objects.all()
    permission_classes = [IsAuthenticated, IsOwnerOfFilePermission]

    def get_queryset(self):
        return File.objects.filter(
            uploaded_by=self.request.user
        )

    def post(self, request, *args, **kwargs):
        file = self.get_object()
        attempt_id = uuid.uuid4()

        with transaction.atomic():
            updated = File.objects.filter(
                id=file.id,
                uploaded_by=request.user,
                status=File.FileStatus.PENDING,
                integrity_status=File.IntegrityStatus.PENDING,
            ).update(
                status=File.FileStatus.PROCESSING,
                integrity_status=File.IntegrityStatus.VERIFYING,
                active_attempt_id=attempt_id,
            )

            if updated != 1:
                raise FileProcessingConflict()

            processing_hist = ProcessingHistory.objects.create(
                file_id=file.id,
                attempt_id=attempt_id,
                status=(
                    ProcessingHistory
                    .ProcessingStatus.PROCESSING
                ),
                error_message="",
                processing_started_at=timezone.now(),
            )

            FileChunkProcessing.objects.bulk_create([
                FileChunkProcessing(
                    processing_job=processing_hist,
                    chunk_index=i,
                    start_byte=i * file.chunk_size,
                    end_byte=min(
                        (i + 1) * file.chunk_size,
                        file.file_size,
                    ) - 1,
                )
                for i in range(total_chunks)
            ])

            # FileChunkProcessing.objects.create(processing_job=processing_hist, chunk_index, status, metadata)

            transaction.on_commit(
                lambda: start_file_processing(
                    file.id,
                    attempt_id,
                )
            )

        return Response(
            {
                "file_id": str(file.id),
                "attempt_id": str(attempt_id),
                "status": "accepted",
            },
            status=status.HTTP_202_ACCEPTED,
        )

    # def get(self, request, *args, **kwargs):

    #     with transaction.atomic():

    #         # Perform database changes here.
    #         file = self.get_object()
    #         updated = File.objects.filter(
    #             id=file.id,
    #             status=File.FileStatus.PENDING,
    #             integrity_status=File.IntegrityStatus.PENDING,
    #         ).update(
    #             status=File.FileStatus.PROCESSING,
    #             integrity_status=File.IntegrityStatus.VERIFYING,
    #         )
    #         # file.status = File.FileStatus.PROCESSING
    #         # file.save(update_fields=['status'])

    #         if updated != 1:
    #             raise ValueError(
    #                 "File cannot be finalized in its current state"
    #             )
            
    #         transaction.on_commit(
    #             lambda: start_file_processing(file.id)
    #         )

    #     return Response("Processing Started..!", status = status.HTTP_200_OK)


# class FileUploadView(CreateAPIView):.
#     serializer_class = FileUploadSerializer
#     model = File
#     permission_classes = [IsAuthenticated]

#     def post(self, request, *args, **kwargs):

#         serializer = self.get_serializer(data=request.data)
#         serializer.is_valid(raise_exception=True)
#         file_instance = serializer.save()

#         presigned_url = generate_presigned_upload_url(
#             file_instance.file_name
#             )
#         file_instance.storage_path = presigned_url['filename']
#         file_instance.save(update_fields=['storage_path'])

#         return Response(
#             {
#                 "id": file_instance.id,
#                 "file_name": file_instance.file_name,
#                 "url":presigned_url['upload_url'],
#             },
#             status = status.HTTP_201_CREATED
#         )



class FileUpdateView(UpdateAPIView):
    serializer_class = FileUpdateSerializer
    queryset = File.objects.all()
    permission_classes = [IsAuthenticated, IsOwnerOfFilePermission]


    def put(self, request, *args, **kwargs):

        response = super().put(request, *args, **kwargs)

        # serializer = self.get_serializer(instance, data=request.data, partial=True)
        # serializer.is_valid(raise_exception=True)
        # file_instance = serializer.save()
        file_instance = self.get_object()
        # start celery task
        process_file_chunk(file_instance.id)

        return response


class FileStatusView(ReadOnlyModelViewSet):
    serializer_class = FileListSerializer
    queryset = File.objects.select_related("uploaded_by")
    permission_classes = [IsAuthenticated, IsOwnerOfFilePermission]
    ordering = ["-created_at"]
    lookup_field = 'id'
    # lookup_url_kwarg = "id"

    @action(detail=True, methods=["get"])
    def status(self, request, id=None):
        instance = self.get_object().status
        return Response({"status":instance})

