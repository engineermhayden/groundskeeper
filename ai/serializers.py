"""DRF serializers for AI keys (Step 13) and AI features (Step 14)."""
from __future__ import annotations

from rest_framework import serializers

from .models import AIKey, AIResponse

class AIKeySerializer(serializers.ModelSerializer):
    """Read/write serializer for an AI key, the raw secret is write-only."""

    api_key = serializers.CharField(
        write_only=True, trim_whitespace=True, style={"input_type": "password"}
    )
    masked_display = serializers.CharField(read_only=True)
    is_valid = serializers.BooleanField(read_only=True)
    user_email = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = AIKey
        fields = [
            "id",
            "provider",
            "scope",
            "label",
            "api_key",
            "masked_display",
            "key_hint",
            "validation_state",
            "last_validated_at",
            "validation_error",
            "is_active",
            "is_valid",
            "user",
            "user_email",
            "is_mine",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "key_hint",
            "validation_state",
            "last_validated_at",
            "validation_error",
            "user",
            "created_at",
            "updated_at",
        ]

    def get_user_email(self, obj) -> str:
        return obj.user.email if obj.user_id else ""

    def get_is_mine(self, obj) -> bool:
        request = self.context.get("request")
        return bool(request and obj.user_id and obj.user_id == request.user.id)

    def validate_api_key(self, value: str) -> str:
        value = (value or "").strip()
        if len(value) < 8:
            raise serializers.ValidationError("That API key looks too short.")
        return value

    def create(self, validated_data):
        raw_key = validated_data.pop("api_key")
        instance = AIKey(**validated_data)
        instance.set_key(raw_key)
        instance.save()
        return instance

    def update(self, instance, validated_data):
        raw_key = validated_data.pop("api_key", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if raw_key:
            instance.set_key(raw_key)
        instance.save()
        return instance


# ---------------------------------------------------------------------------
# Step 14, AI responses / history + generation requests
# ---------------------------------------------------------------------------
class AIResponseSerializer(serializers.ModelSerializer):
    """Read serializer for an AI interaction, powers the AI History bubbles."""

    user_email = serializers.SerializerMethodField()
    feature_label = serializers.CharField(source="get_feature_display", read_only=True)

    class Meta:
        model = AIResponse
        fields = [
            "id",
            "feature",
            "feature_label",
            "status",
            "prompt",
            "response_text",
            "response_json",
            "error",
            "model_name",
            "key_source",
            "prompt_tokens",
            "response_tokens",
            "total_tokens",
            "latency_ms",
            "had_image",
            "subject_type",
            "subject_id",
            "user",
            "user_email",
            "created_at",
        ]
        read_only_fields = fields

    def get_user_email(self, obj) -> str:
        return obj.user.email if obj.user_id else ""


class AssistRequestSerializer(serializers.Serializer):
    """Generic assistant / work-order assistant prompt."""

    prompt = serializers.CharField(trim_whitespace=True)
    feature = serializers.ChoiceField(
        choices=AIResponse.Feature.choices,
        default=AIResponse.Feature.ASSISTANT,
        required=False,
    )
    context = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False
    )
    subject_type = serializers.CharField(required=False, allow_blank=True)
    subject_id = serializers.IntegerField(required=False, allow_null=True)


class OCRRequestSerializer(serializers.Serializer):
    """Receipt / invoice OCR auto-extract request (image upload or base64)."""

    file = serializers.FileField(required=False)
    image_base64 = serializers.CharField(required=False, allow_blank=True)
    mime_type = serializers.CharField(required=False, allow_blank=True)
    media_id = serializers.IntegerField(required=False, allow_null=True)
    document_type = serializers.ChoiceField(
        choices=["receipt", "invoice"], default="receipt", required=False
    )

    def validate(self, attrs):
        if not (attrs.get("file") or attrs.get("image_base64") or attrs.get("media_id")):
            raise serializers.ValidationError(
                "Provide an image file, base64 image, or a media_id to extract."
            )
        return attrs


class MoveOutSummaryRequestSerializer(serializers.Serializer):
    """Move-out summarizer request, pass a move-out id and/or raw text."""

    move_out_id = serializers.IntegerField(required=False, allow_null=True)
    text = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if not (attrs.get("move_out_id") or (attrs.get("text") or "").strip()):
            raise serializers.ValidationError(
                "Provide a move_out_id or some text to summarize."
            )
        return attrs
