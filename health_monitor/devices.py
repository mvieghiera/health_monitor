"""Носимые устройства и сервис сбора телеметрии (подсистема сбора данных)."""
from __future__ import annotations

import random
from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional

from .models import RawData, VitalsList


class DeviceError(Exception):
    """Сбой связи (BLE/API) или ошибка датчика."""


class WearableDevice(ABC):
    protocol = "BLE"
    sensors: List[str] = []

    def __init__(self, device_id: str, model: str, owner_id: Optional[int] = None,
                 seed: Optional[int] = None):
        self.device_id = device_id
        self.model = model
        self.owner_id = owner_id
        self.paired = False
        self.connected = True
        self._rng = random.Random(seed)
        self._force_anomaly = False

    @property
    @abstractmethod
    def device_type(self) -> str: ...

    def is_connected(self) -> bool:
        return self.connected

    def inject_anomaly(self) -> None:
        """Для демонстрации: следующее считывание будет аномальным."""
        self._force_anomaly = True

    @abstractmethod
    def read_sensor_data(self, sensor: str) -> RawData: ...


class SmartWatch(WearableDevice):
    sensors = ["heart", "oxygen", "motion", "sleep", "stress"]
    device_type = "Умные часы"

    def read_sensor_data(self, sensor: str) -> RawData:
        r = self._rng
        bad = self._force_anomaly
        return {
            "heart": {"bpm": r.randint(112, 130) if bad else r.randint(60, 85)},
            "oxygen": {"oxygen": r.randint(89, 91) if bad else r.randint(95, 99)},
            "motion": {"steps": r.randint(500, 9000)},
            "sleep": {"sleep_min": r.randint(360, 500)},
            "stress": {"stress": r.randint(20, 85)},
        }[sensor]


class FitnessBand(WearableDevice):
    sensors = ["heart", "motion", "sleep"]
    device_type = "Фитнес-браслет"

    def read_sensor_data(self, sensor: str) -> RawData:
        r = self._rng
        bad = self._force_anomaly
        return {
            "heart": {"pulse": r.randint(110, 125) if bad else r.randint(58, 90)},
            "motion": {"steps": r.randint(500, 12000)},
            "sleep": {"sleep_h": round(r.uniform(5.5, 8.5), 1)},
        }[sensor]


class PulseOximeter(WearableDevice):
    sensors = ["pulse_ox"]
    device_type = "Пульсоксиметр"

    def read_sensor_data(self, sensor: str) -> RawData:
        r = self._rng
        bad = self._force_anomaly
        return {"HR": r.randint(105, 120) if bad else r.randint(60, 90),
                "SpO2": r.randint(88, 91) if bad else r.randint(95, 99)}


DEVICE_TYPES = {"Умные часы": SmartWatch, "Фитнес-браслет": FitnessBand,
                "Пульсоксиметр": PulseOximeter}


class TelemetryService:
    """Приём и первичная обработка данных гаджета."""
    protocol = "BLE"

    ALIASES = {"bpm": "heart_rate", "pulse": "heart_rate", "hr": "heart_rate",
               "heart_rate": "heart_rate", "oxygen": "spo2", "spo2": "spo2",
               "steps": "steps", "sleep_h": "sleep_hours",
               "sleep_hours": "sleep_hours", "stress": "stress_index",
               "stress_index": "stress_index"}

    def collect_telemetry(self, device: WearableDevice, ts: datetime) -> VitalsList:
        if not device.is_connected():
            raise DeviceError(f"Нет связи с устройством {device.device_id}")
        vitals: VitalsList = {}
        for sensor in device.sensors:
            try:
                raw = device.read_sensor_data(sensor)
            except Exception as exc:  # ошибка датчика
                raise DeviceError(f"Ошибка датчика {sensor}: {exc}") from exc
            vitals.update(self.normalize(raw))
        device._force_anomaly = False
        if not vitals:
            raise DeviceError("Пустой пакет телеметрии")
        return vitals

    LIMITS = {"heart_rate": (20, 250), "spo2": (50, 100), "steps": (0, 200_000),
              "sleep_hours": (0, 24), "stress_index": (0, 100)}

    def normalize(self, raw: RawData) -> VitalsList:
        """Приведение к единому формату + проверка целостности и диапазонов."""
        out: VitalsList = {}
        for key, value in raw.items():
            k = str(key).lower()
            if k != "sleep_min" and k not in self.ALIASES:
                continue
            try:
                num = float(value)
            except (TypeError, ValueError):
                raise DeviceError(f"Повреждённые данные датчика: {key}={value!r}") from None
            name, num = (("sleep_hours", round(num / 60, 1)) if k == "sleep_min"
                         else (self.ALIASES[k], num))
            lo, hi = self.LIMITS[name]
            if not lo <= num <= hi:
                raise DeviceError(f"Недостоверное значение {name}={num:g}")
            out[name] = num
        return out
