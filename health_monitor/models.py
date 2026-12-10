"""Сущности предметной области (ER-диаграмма и диаграмма классов)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional

RawData = Dict[str, float]      # «сырые» данные датчика
VitalsList = Dict[str, float]   # нормализованные показатели


@dataclass(kw_only=True)
class User(ABC):
    id: Optional[int] = None
    full_name: str
    email: str

    @abstractmethod
    def get_role_title(self) -> str: ...


@dataclass(kw_only=True)
class Patient(User):
    age: int = 0
    height_cm: float = 0
    weight_kg: float = 0
    chronic_diseases: str = ""
    steps_goal: int = 10000
    sleep_goal: float = 8.0
    wellbeing: str = ""

    def get_role_title(self) -> str:
        return "Пациент"


@dataclass(kw_only=True)
class Doctor(User):
    specialization: str = ""
    clinic: str = ""
    license_no: str = ""

    def get_role_title(self) -> str:
        return "Врач"


@dataclass(kw_only=True)
class Administrator(User):
    def get_role_title(self) -> str:
        return "Администратор платформы"


KNOWN_VITALS = ("heart_rate", "spo2", "stress_index", "steps", "sleep_hours")


@dataclass
class ThresholdRule:
    """Пороговое правило: допустимый диапазон показателя."""
    vital_type: str
    min_value: float = float("-inf")
    max_value: float = float("inf")

    def __post_init__(self):
        if self.vital_type not in KNOWN_VITALS:
            raise ValueError(f"Неизвестный показатель: {self.vital_type}")
        if self.min_value > self.max_value:
            raise ValueError("Нижняя граница больше верхней")

    def is_violated(self, value: float) -> bool:
        return value < self.min_value or value > self.max_value

    def deviation(self, value: float) -> float:
        """Относительное отклонение от границы (0, если нет нарушения)."""
        if value > self.max_value:
            return (value - self.max_value) / abs(self.max_value) if self.max_value else 1.0
        if value < self.min_value:
            return (self.min_value - value) / abs(self.min_value) if self.min_value else 1.0
        return 0.0


@dataclass
class MonitoringPlan:
    plan_name: str
    active: bool = True
    rules: list = field(default_factory=list)

    def check_compliance(self, m: "Measurement") -> bool:
        return all(not r.is_violated(getattr(m, r.vital_type))
                   for r in self.rules if getattr(m, r.vital_type, None) is not None)


@dataclass
class Measurement:
    patient_id: int
    device_id: str
    timestamp: datetime
    heart_rate: int = 0
    spo2: int = 0
    steps: int = 0
    sleep_hours: float = 0.0
    stress_index: int = 0
    id: Optional[int] = None

    @classmethod
    def create(cls, patient: Patient, vitals: VitalsList, ts: datetime,
               device_id: str = "") -> "Measurement":
        return cls(patient_id=patient.id, device_id=device_id, timestamp=ts,
                   heart_rate=int(vitals.get("heart_rate", 0)),
                   spo2=int(vitals.get("spo2", 0)),
                   steps=int(vitals.get("steps", 0)),
                   sleep_hours=float(vitals.get("sleep_hours", 0)),
                   stress_index=int(vitals.get("stress_index", 0)))


@dataclass
class AnomalyEvent:
    measurement_id: int
    detected_at: datetime
    anomaly_type: str
    critical_value: float
    risk_level: str            # low / medium / high
    id: Optional[int] = None


@dataclass
class Recommendation:
    patient_id: int
    text: str
    doctor_id: Optional[int] = None
    anomaly_id: Optional[int] = None
    created_at: datetime = field(default_factory=datetime.now)
    is_completed: bool = False
    id: Optional[int] = None

    def mark_completed(self) -> None:
        self.is_completed = True


@dataclass
class HealthSummary:
    day: str
    measurements: int = 0
    avg_heart_rate: float = 0.0
    min_spo2: int = 0
    steps: int = 0
    sleep_hours: float = 0.0
    avg_stress: float = 0.0
