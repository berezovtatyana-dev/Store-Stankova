from django.db import models

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(
        self,
        email: str,
        password: str | None,
        role: str | None = None,
        first_name: str = "",
        last_name: str = "",
        phone: str = "",
        is_active: bool = True,
        is_staff: bool = False,
        is_superuser: bool = False,
    ):
        if not email:
            raise ValueError("Email обязателен")
        email = self.normalize_email(email)
        user = self.model(
            email=email,
            role=role if role is not None else self.model.Role.CLIENT,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            is_active=is_active,
            is_staff=is_staff,
            is_superuser=is_superuser,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(
        self,
        email: str,
        password: str | None = None,
        role: str | None = None,
        first_name: str = "",
        last_name: str = "",
        phone: str = "",
        is_active: bool = True,
    ):
        return self._create_user(
            email=email,
            password=password,
            role=role,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            is_active=is_active,
            is_staff=False,
            is_superuser=False,
        )

    def create_superuser(
        self,
        email: str,
        password: str | None = None,
        role: str | None = None,
        first_name: str = "",
        last_name: str = "",
        phone: str = "",
        is_active: bool = True,
    ):
        return self._create_user(
            email=email,
            password=password,
            role=role,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            is_active=is_active,
            is_staff=True,
            is_superuser=True,
        )

class User(AbstractBaseUser, PermissionsMixin):
   
    class Role(models.TextChoices):
        CLIENT = "client", "Клиент"
        MANAGER = "manager", "Менеджер"
        KITCHEN = "kitchen", "Кухня"
        ADMIN = "admin", "Администратор"

    email = models.EmailField(
        "Email",
        unique=True,
        error_messages={"unique": "Пользователь с таким email уже существует"},
    )
    role = models.CharField(
        "Роль",
        max_length=10,
        choices=Role.choices,
        default=Role.CLIENT,
        db_index=True,
    )
    first_name = models.CharField("Имя", max_length=100, blank=True)
    last_name = models.CharField("Фамилия", max_length=100, blank=True)
    phone = models.CharField("Телефон", max_length=20, blank=True)

    is_active = models.BooleanField("Активен", default=True)
    is_staff = models.BooleanField("Доступ в админку", default=False)

    created_at = models.DateTimeField("Создан", default=timezone.now, editable=False)
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = "Пользователь"
        verbose_name_plural = "Пользователи"
        ordering = ("email",)
        indexes = [
            models.Index(fields=["role", "is_active"]),
        ]

    def __str__(self) -> str:
        return self.email
