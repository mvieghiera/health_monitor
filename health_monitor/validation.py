"""Проверки входных данных (используются сервисами, репозиториями и интерфейсами)."""
from __future__ import annotations

import re


class ValidationError(ValueError):
    """Некорректные данные, введённые пользователем."""


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\-\.' ]{1,99}$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-]{2,19}$")

LIMITS = {"age": (1, 120), "height": (50, 250), "weight": (20, 300),
          "steps_goal": (1000, 100_000), "sleep_goal": (3, 14)}


def clean_email(value: str) -> str:
    v = (value or "").strip().lower()
    if len(v) > 100 or not EMAIL_RE.match(v):
        raise ValidationError("Некорректный email (пример: name@mail.by)")
    return v


def clean_name(value: str) -> str:
    v = " ".join((value or "").split())
    if not NAME_RE.match(v):
        raise ValidationError("ФИО: только буквы, пробел, дефис и точка, от 2 до 100 символов")
    return v


def check_password(value: str) -> str:
    v = value or ""
    if not 6 <= len(v) <= 64 or not v.strip():
        raise ValidationError("Пароль должен содержать от 6 до 64 символов")
    return v


def check_range(label: str, value, key: str):
    lo, hi = LIMITS[key]
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label}: введите число") from None
    if not lo <= v <= hi:
        raise ValidationError(f"{label}: допустимо от {lo} до {hi}")
    return v


def check_text(label: str, value: str, max_len: int, required: bool = False) -> str:
    v = (value or "").strip()
    if required and not v:
        raise ValidationError(f"Поле «{label}» обязательно для заполнения")
    if len(v) > max_len:
        raise ValidationError(f"Поле «{label}»: не более {max_len} символов")
    return v


def check_device_id(value: str) -> str:
    v = (value or "").strip().upper()
    if not DEVICE_ID_RE.match(v):
        raise ValidationError("ID гаджета: 3–20 символов (латиница, цифры, дефис), например DEV-40912")
    return v
