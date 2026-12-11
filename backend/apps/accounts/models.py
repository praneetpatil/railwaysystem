"""Accounts models mapped to schema ``rail`` (unmanaged): Role, User, UserSession."""

import re
from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Now

from apps.core.enums import Gender, IdProof
from apps.core.fields import PgEnumField


class Role(models.Model):
    """rail.roles: PASSENGER, CLERK, ADMIN, OPS."""

    role_id = models.SmallAutoField(primary_key=True)
    role_code = models.CharField(max_length=20, unique=True)
    description = models.CharField(max_length=100, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "roles"

    def __str__(self) -> str:
        return str(self.role_code)


class UserManager(BaseUserManager["User"]):
    """Creates users with a role code and an auto-derived unique username."""

    def _unique_username(self, email: str) -> str:
        """Derive a unique username from the local part of ``email``."""
        base = re.sub(r"[^a-z0-9_.]", "", email.split("@", 1)[0].lower())[:40] or "user"
        candidate, n = base, 0
        while self.model.objects.filter(username=candidate).exists():
            n += 1
            candidate = f"{base[:44]}{n}"
        return candidate

    def create_user(
        self,
        email: str,
        password: str | None,
        full_name: str,
        mobile: str,
        gender: str,
        role_code: str = "PASSENGER",
        **extra: Any,
    ) -> "User":
        """Create and save a user (email is lower-cased; password is hashed)."""
        email = self.normalize_email(email).lower()
        user = self.model(
            email=email,
            username=extra.pop("username", None) or self._unique_username(email),
            role=Role.objects.get(role_code=role_code),
            full_name=full_name,
            mobile=mobile,
            gender=gender,
            **extra,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra: Any) -> "User":
        """Create an ADMIN user (used by ``createsuperuser``)."""
        return self.create_user(
            email,
            password,
            full_name=extra.pop("full_name", "Administrator"),
            mobile=extra.pop("mobile", "9999999999"),
            gender=extra.pop("gender", "M"),
            role_code="ADMIN",
            **extra,
        )


class User(AbstractBaseUser):
    """Railway user (table ``rail.users``). ``password`` maps to ``password_hash``."""

    id = models.BigAutoField(primary_key=True, db_column="user_id")
    role = models.ForeignKey(Role, models.DO_NOTHING, db_column="role_id", related_name="users")
    username = models.CharField(max_length=50, unique=True)
    email = models.CharField(max_length=120, unique=True)
    mobile = models.CharField(max_length=10)
    password = models.CharField(max_length=255, db_column="password_hash")
    full_name = models.CharField(max_length=100)
    gender = PgEnumField(enum_name="gender_t", choices=Gender.choices, max_length=1)
    date_of_birth = models.DateField(null=True, blank=True)
    id_proof_type = PgEnumField(
        enum_name="id_proof_t", choices=IdProof.choices, null=True, blank=True
    )
    id_proof_no = models.CharField(max_length=30, null=True, blank=True)
    counter_code = models.CharField(max_length=20, null=True, blank=True)
    is_active = models.BooleanField(default=True, db_default=True)
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    updated_at = models.DateTimeField(db_default=Now(), editable=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "mobile", "gender"]
    objects = UserManager()

    class Meta:
        managed = False
        db_table = "users"

    def __str__(self) -> str:
        return str(self.email)

    @property
    def role_code(self) -> str:
        """Role code such as ADMIN."""
        return str(self.role.role_code)

    @property
    def is_admin(self) -> bool:
        """True for the ADMIN role."""
        return self.role_code == "ADMIN"

    @property
    def is_ops(self) -> bool:
        """True for the OPS role."""
        return self.role_code == "OPS"

    @property
    def is_clerk(self) -> bool:
        """True for the CLERK role."""
        return self.role_code == "CLERK"

    @property
    def is_staff(self) -> bool:
        """Admin-site access: ADMIN and OPS roles."""
        return self.role_code in {"ADMIN", "OPS"}

    @property
    def is_superuser(self) -> bool:
        """Only ADMIN is treated as superuser."""
        return self.is_admin

    def has_perm(self, perm: str, obj: Any = None) -> bool:
        """ADMIN has every permission."""
        return bool(self.is_active and self.is_admin)

    def has_module_perms(self, app_label: str) -> bool:
        """ADMIN may see every app."""
        return bool(self.is_active and self.is_admin)


class UserSession(models.Model):
    """rail.user_sessions."""

    session_id = models.UUIDField(primary_key=True)
    user = models.ForeignKey(User, models.DO_NOTHING, db_column="user_id", related_name="sessions")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, null=True, blank=True)
    issued_at = models.DateTimeField(db_default=Now())
    expires_at = models.DateTimeField()
    revoked = models.BooleanField(default=False, db_default=False)

    class Meta:
        managed = False
        db_table = "user_sessions"

    def __str__(self) -> str:
        return str(self.session_id)
