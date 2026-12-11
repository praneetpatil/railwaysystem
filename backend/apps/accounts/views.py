"""Auth endpoints under /api/v1/auth/."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import status
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import ValidationError as DrfValidationError
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts import services
from apps.accounts.models import User
from apps.accounts.serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    ProfileUpdateSerializer,
    RefreshInSerializer,
    RegisterSerializer,
    TokenPairSerializer,
    UserSerializer,
)
from apps.accounts.throttles import LoginRateThrottle, RegisterThrottle


class PublicAPIView(APIView):
    """Unauthenticated endpoint that still answers auth failures with 401 (not 403)."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]

    def get_authenticate_header(self, request: Request) -> str:
        """Send a Bearer challenge so DRF uses 401 for AuthenticationFailed."""
        return 'Bearer realm="api"'


class RegisterView(PublicAPIView):
    """Create a passenger account and return tokens."""

    throttle_classes = [RegisterThrottle]

    @extend_schema(
        request=RegisterSerializer,
        responses={201: TokenPairSerializer},
        summary="Register a passenger",
    )
    def post(self, request: Request) -> Response:
        """Register, then issue an access/refresh pair."""
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = services.register_user(**ser.validated_data)
        refresh = LoginSerializer.get_token(user)
        services.record_session(user, request._request)
        return Response(
            {
                "user": UserSerializer(user).data,
                "access": str(refresh.access_token),  # type: ignore[attr-defined]
                "refresh": str(refresh),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(PublicAPIView):
    """Email + password login."""

    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        request=LoginSerializer,
        responses={200: TokenPairSerializer},
        examples=[
            OpenApiExample(
                "Login", value={"email": "p1@rail.test", "password": "Pass@123"}, request_only=True
            )
        ],
        summary="Log in",
    )
    def post(self, request: Request) -> Response:
        """Validate credentials, record a session row and return tokens."""
        ser = LoginSerializer(data=request.data, context={"request": request})
        try:
            ser.is_valid(raise_exception=True)
        except TokenError as exc:
            raise InvalidToken(exc.args[0]) from exc
        assert ser.user is not None
        services.record_session(ser.user, request._request)
        return Response(ser.validated_data, status=status.HTTP_200_OK)


@extend_schema(summary="Rotate a refresh token", tags=["auth"])
class RefreshView(TokenRefreshView):
    """Exchange a refresh token for a new access/refresh pair (rotation + blacklist)."""

    authentication_classes = ()
    permission_classes = (AllowAny,)  # type: ignore[assignment]


class LogoutView(PublicAPIView):
    """Blacklist a refresh token."""

    @extend_schema(request=RefreshInSerializer, responses={205: None}, summary="Log out")
    def post(self, request: Request) -> Response:
        """Blacklist the refresh token; 205 on success, 401 if invalid."""
        ser = RefreshInSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            RefreshToken(ser.validated_data["refresh"]).blacklist()
        except TokenError as exc:
            raise InvalidToken(exc.args[0]) from exc
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(RetrieveUpdateAPIView[User]):
    """Current user's profile (email and role are read-only)."""

    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self) -> User:
        """The authenticated user."""
        return self.request.user  # type: ignore[return-value]

    def get_serializer_class(self) -> Any:
        """Read with UserSerializer, write with ProfileUpdateSerializer."""
        return ProfileUpdateSerializer if self.request.method == "PATCH" else UserSerializer

    @extend_schema(responses=UserSerializer, summary="Get my profile")
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Return the profile."""
        return super().get(request, *args, **kwargs)

    @extend_schema(
        request=ProfileUpdateSerializer, responses=UserSerializer, summary="Update my profile"
    )
    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Partially update the profile and return it."""
        ser = ProfileUpdateSerializer(self.get_object(), data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(UserSerializer(self.get_object()).data)


class ChangePasswordView(APIView):
    """Change password (revokes existing refresh tokens)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=ChangePasswordSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        """Verify the old password, validate and set the new one."""
        ser = ChangePasswordSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.change_password(
                request.user,  # type: ignore[arg-type]
                ser.validated_data["old_password"],
                ser.validated_data["new_password"],
            )
        except DjangoValidationError as exc:
            raise DrfValidationError({"new_password": list(exc.messages)}) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)
