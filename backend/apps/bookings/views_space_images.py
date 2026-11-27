from apps.object_storage_lifecycle import storage_lifecycle
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff
from apps.bookings.serializers_admin import (
    BookableSpaceAdminSerializer,
    BookableSpaceListResponseSerializer,
    BookableSpaceWriteSerializer,
    EmptyActionSerializer,
    SpaceImageFinalizeRequestSerializer,
    SpaceImagePresignRequestSerializer,
    SpaceImagePresignResponseSerializer,
    SpaceImageUploadSerializer,
)
from apps.bookings import services, services_images, storage
from apps.bookings.models import BookableSpace
from apps.evidence.responses import storage_unavailable_response
from apps.evidence.storage import StorageUnavailable
from apps.hardware_requests.view_helpers import (
    ERROR_400,
    ERROR_403,
    ERROR_404,
    ERROR_409,
    ERROR_503,
)
from apps.makerspaces.guards import require_module
from apps.makerspaces.models import Makerspace


from apps.bookings.views_space_common import manageable_space, _require_active, IMAGE_ERROR_RESPONSES


class BookableSpaceImagePresignView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin bookings'],
        summary='Create a space image upload URL',
        request=SpaceImagePresignRequestSerializer,
        responses={201: SpaceImagePresignResponseSerializer, **IMAGE_ERROR_RESPONSES},
    )
    def post(self, request, pk, *args, **kwargs):
        presigned = _presign(request, pk)
        if isinstance(presigned, Response):
            return presigned
        object_key, upload = presigned
        data = {'object_key': object_key, 'upload': upload}
        return Response(
            SpaceImagePresignResponseSerializer(data).data,
            status=status.HTTP_201_CREATED,
        )


def _presign(request, pk):
    """Shared by the split presign route and the uploader-protocol `image/` POST."""
    space = manageable_space(request.user, pk)
    _require_active(space)
    serializer = SpaceImagePresignRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    content_type = serializer.validated_data['content_type']
    ext = storage.ext_for(content_type, serializer.validated_data['filename'])
    object_key = storage.build_object_key(space.makerspace_id, space.pk, ext)
    try:
        return object_key, storage.presigned_upload(object_key, content_type)
    except StorageUnavailable:
        return storage_unavailable_response()


def _cleanup_new_upload(space, object_key):
    services_images.cleanup_unattached_space_image(
        space,
        object_key=object_key,
        storage=storage,
    )


class BookableSpaceImageFinalizeView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin bookings'],
        summary='Finalize and attach a space image',
        request=SpaceImageFinalizeRequestSerializer,
        responses={200: BookableSpaceAdminSerializer, **IMAGE_ERROR_RESPONSES},
    )
    def post(self, request, pk, *args, **kwargs):
        return _finalize(request, pk)


def _finalize(request, pk):
    space = manageable_space(request.user, pk)
    with storage_lifecycle(space.makerspace_id) as guard:
        _require_active(space)
        serializer = SpaceImageFinalizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        object_key = serializer.validated_data['object_key']
        services.validate_space_image_key(space, object_key)
        if object_key != space.image_key and storage.public_image_key_in_use(space.makerspace_id, object_key, space_id=space.pk):
            raise ValidationError({'object_key': 'This image is already in use.'})
        try:
            result = storage.finalize_upload(object_key)
        except StorageUnavailable:
            _cleanup_new_upload(space, object_key)
            return storage_unavailable_response()
        if result.status != 'ok':
            _cleanup_new_upload(space, object_key)
            raise ValidationError(
                {'object_key': storage.finalize_error_message(result)}
            )
        try:
            space = services.set_space_image(
                space,
                actor=request.user,
                object_key=object_key,
                size_bytes=result.size,
                guard=guard,
            )
        except Exception:
            _cleanup_new_upload(space, object_key)
            raise
        return Response(BookableSpaceAdminSerializer(space).data)


class SpaceImageFlatPresignResponseSerializer(SpaceImageUploadSerializer):
    object_key = serializers.CharField()


class BookableSpaceImageDeleteView(APIView):
    """`spaces/<pk>/image/`: DELETE clears; POST presigns and PUT attaches.

    POST/PUT speak the console's shared `ImageUploader` protocol (flat presign response,
    PUT `{object_key}` to attach), the same shape as event and machine images, so the
    space form can reuse that component. They run the exact checks of the split
    `presign/` and `finalize/` routes, which stay for existing clients.
    """

    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin bookings'],
        summary='Create a space image upload URL (uploader protocol)',
        request=SpaceImagePresignRequestSerializer,
        responses={201: SpaceImageFlatPresignResponseSerializer, **IMAGE_ERROR_RESPONSES},
    )
    def post(self, request, pk, *args, **kwargs):
        presigned = _presign(request, pk)
        if isinstance(presigned, Response):
            return presigned
        object_key, upload = presigned
        return Response(
            SpaceImageFlatPresignResponseSerializer({'object_key': object_key, **upload}).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        tags=['Admin bookings'],
        summary='Attach an uploaded space image (uploader protocol)',
        request=SpaceImageFinalizeRequestSerializer,
        responses={200: BookableSpaceAdminSerializer, **IMAGE_ERROR_RESPONSES},
    )
    def put(self, request, pk, *args, **kwargs):
        return _finalize(request, pk)

    @extend_schema(
        tags=['Admin bookings'],
        summary='Delete a space image',
        request=None,
        responses={204: None, **IMAGE_ERROR_RESPONSES},
    )
    def delete(self, request, pk, *args, **kwargs):
        space = manageable_space(request.user, pk)
        with storage_lifecycle(space.makerspace_id) as guard:
            services.remove_space_image(space, actor=request.user, guard=guard)
            return Response(status=status.HTTP_204_NO_CONTENT)
