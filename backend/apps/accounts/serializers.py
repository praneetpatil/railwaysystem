"""Auth serializers."""

from typing import Any

from django.contrib.auth.password_validation import validate_password
from drf_spectacular.utils import OpenApiExample, extend_schema_serializer
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import Token

from apps.accounts.models import User
from apps.accounts.services import mask_id_proof, validate_id_proof
from apps.accounts.validators import MOBILE_RE
from apps.core.enums import Gender, IdProof


def _check_mobile(value: str) -> str:
    if not MOBILE_RE.match(value):
        raise serializers.ValidationError("Mobile must be 10 digits starting with 6-9.")
    return value


class UserSerializer(serializers.ModelSerializer[User]):
    """Public profile of a user (id proof is already stored masked)."""

    role = serializers.CharField(source="role_code", read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "username",
            "full_name",
            "mobile",
            "gender",
            "date_of_birth",
            "id_proof_type",
            "id_proof_no",
            "role",
            "created_at",
        )
        read_only_fields = fields


@extend_schema_serializer(
    examples=[
        OpenApiExample(
            "Register",
            value={
                "email": "asha@example.com",
                "password": "Secret123",
                "full_name": "Asha Rao",
                "mobile": "9876543210",
                "gender": "F",
                "id_proof_type": "AADHAAR",
                "id_proof_no": "123412341234",
            },
            request_only=True,
        )
    ]
)
class RegisterSerializer(serializers.Serializer[Any]):
    """Input for POST register."""

    email = serializers.EmailField(max_length=120)
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    full_name = serializers.CharField(max_length=100)
    mobile = serializers.CharField(max_length=10, validators=[_check_mobile])  # type: ignore[list-item]
    gender = serializers.ChoiceField(choices=Gender.choices)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    id_proof_type = serializers.ChoiceField(choices=IdProof.choices, required=False)
    id_proof_no = serializers.CharField(max_length=30, required=False)

    def validate_email(self, value: str) -> str:
        """Lower-case and require case-insensitive uniqueness."""
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate_password(self, value: str) -> str:
        """Run Django's password validators (length, common, letter+digit)."""
        validate_password(value)
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """ID proof type and number must come together and match the type's format."""
        id_type, number = attrs.get("id_proof_type"), attrs.get("id_proof_no")
        if bool(id_type) != bool(number):
            raise serializers.ValidationError(
                {"id_proof_no": "Provide both id_proof_type and id_proof_no."}
            )
        if id_type and number:
            try:
                validate_id_proof(id_type, number)
            except ValueError as exc:
                raise serializers.ValidationError({"id_proof_no": str(exc)}) from exc
        return attrs


class LoginSerializer(TokenObtainPairSerializer):
    """Login: adds ``role`` and ``full_name`` claims and returns the user."""

    @classmethod
    def get_token(cls, user: Any) -> Token:
        """Build the refresh token with custom claims."""
        token = super().get_token(user)
        token["role"] = user.role_code
        token["full_name"] = user.full_name
        return token

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Normalise the email and append the user profile."""
        attrs = {**attrs, "email": str(attrs.get("email", "")).strip().lower()}
        data: dict[str, Any] = dict(super().validate(attrs))
        data["user"] = UserSerializer(self.user).data
        return data


class TokenPairSerializer(serializers.Serializer[Any]):
    """OpenAPI shape of access/refresh pair with the user."""

    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserSerializer()


class RefreshInSerializer(serializers.Serializer[Any]):
    """Input holding a refresh token."""

    refresh = serializers.CharField()


class ProfileUpdateSerializer(serializers.ModelSerializer[User]):
    """PATCH me: email and role are not editable."""

    class Meta:
        model = User
        fields = ("full_name", "mobile", "gender", "date_of_birth", "id_proof_type", "id_proof_no")
        extra_kwargs = {"mobile": {"validators": [_check_mobile]}}

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Validate a *new* ID proof number and store it masked."""
        instance = self.instance
        assert instance is not None
        number = attrs.get("id_proof_no")
        if number is None or number == instance.id_proof_no:
            attrs.pop("id_proof_no", None)  # echoing the masked value back is a no-op
            return attrs
        id_type = attrs.get("id_proof_type") or instance.id_proof_type
        if not id_type:
            raise serializers.ValidationError({"id_proof_type": "Required with id_proof_no."})
        try:
            clean = validate_id_proof(id_type, number)
        except ValueError as exc:
            raise serializers.ValidationError({"id_proof_no": str(exc)}) from exc
        attrs["id_proof_type"] = id_type
        attrs["id_proof_no"] = mask_id_proof(clean)
        return attrs


class ChangePasswordSerializer(serializers.Serializer[Any]):
    """Input for POST change-password."""

    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8, max_length=128)
