"""Category serializer for the staff console, split from `serializers_inventory_products`
when that file reached the 300-line ceiling; re-exported there and from `serializers_inventory`."""

from django.utils.text import slugify
from rest_framework import serializers

from apps.inventory.item_codes import CATEGORY_CODE_RE
from apps.inventory.models import Category


class CategoryAdminSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    code = serializers.CharField(
        required=False, allow_blank=True, max_length=4, trim_whitespace=True
    )
    product_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Category
        fields = [
            "id",
            "makerspace",
            "name",
            "slug",
            "code",
            "display_order",
            "icon",
            "product_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "makerspace",
            "product_count",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        makerspace_id = self.context.get("makerspace_id") or getattr(
            self.instance, "makerspace_id", None
        )
        name = attrs.get("name", getattr(self.instance, "name", None))
        provided_slug = (attrs.get("slug") or "").strip()
        if provided_slug:
            slug = provided_slug
        elif self.instance is not None and self.instance.slug:
            # PATCH that omits slug: keep the existing (possibly custom) slug
            # instead of silently re-deriving it from the name.
            slug = self.instance.slug
        else:
            slug = slugify(name or "")
        if not slug:
            raise serializers.ValidationError(
                {"slug": "Provide a name that yields a valid slug."}
            )
        duplicate = (
            Category.objects.filter(makerspace_id=makerspace_id, slug=slug)
            .exclude(pk=getattr(self.instance, "pk", None))
            .exists()
        )
        if duplicate:
            raise serializers.ValidationError(
                {
                    "slug": "A category with this slug already exists in this makerspace."
                }
            )
        attrs["slug"] = slug
        if "code" in attrs:
            attrs["code"] = self._validated_code(attrs["code"], makerspace_id)
        return attrs

    def _validated_code(self, code, makerspace_id):
        code = code.strip().upper()
        if not code:
            return ""
        if not CATEGORY_CODE_RE.match(code):
            raise serializers.ValidationError({"code": "Use 2–4 capital letters, e.g. MCU."})
        taken = (
            Category.objects.filter(makerspace_id=makerspace_id, code=code)
            .exclude(pk=getattr(self.instance, "pk", None))
            .exists()
        )
        if taken:
            raise serializers.ValidationError(
                {"code": f"Another category in this makerspace already uses {code}."}
            )
        return code
