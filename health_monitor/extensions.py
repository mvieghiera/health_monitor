"""Три направления развития системы (диаграммы классов направлений 1–3)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional

from .devices import RawData, WearableDevice
from .models import Doctor, Measurement, Patient, Recommendation


# ===================== Направление 1: интеграция с медсервисами ==============
class Tonometer(WearableDevice):
    device_type = "Тонометр"
    sensors = ["bp"]
    cuff_size = "M"

    def read_sensor_data(self, sensor: str) -> RawData:
        return {"hr": self._rng.randint(60, 90)}

    def measure_blood_pressure(self) -> str:
        return f"{self._rng.randint(110, 140)}/{self._rng.randint(70, 90)}"


class Glucometer(WearableDevice):
    device_type = "Глюкометр"
    sensors = ["glucose"]
    strip_code = ""

    def read_sensor_data(self, sensor: str) -> RawData:
        return {"hr": self._rng.randint(60, 90)}

    def measure_glucose_level(self) -> float:
        return round(self._rng.uniform(4.0, 7.5), 1)


@dataclass
class ElectronicMedicalRecord:
    emr_number: str
    clinic_name: str
    last_sync: Optional[datetime] = None


class EmrIntegrationGateway:
    def __init__(self, api_url: str = "https://emr.example/api", token: str = ""):
        self.api_url, self.auth_token = api_url, token
        self.sent: List[dict] = []

    def send_summary_report(self, emr: ElectronicMedicalRecord,
                            ms: List[Measurement]) -> bool:
        self.sent.append({"emr": emr.emr_number, "count": len(ms)})
        emr.last_sync = datetime.now()
        return True


@dataclass
class Appointment:
    patient_id: int
    doctor_id: int
    visit_date: datetime
    room: str = "101"
    status: str = "booked"
    id: int = 0


class AppointmentScheduler:
    def __init__(self):
        self._items: List[Appointment] = []

    def book_appointment(self, p: Patient, doc: Doctor, d: datetime) -> Appointment:
        if d <= datetime.now():
            raise ValueError("Дата приёма должна быть в будущем")
        if any(x.doctor_id == doc.id and x.visit_date == d and x.status == "booked"
               for x in self._items):
            raise ValueError("Это время у врача уже занято")
        a = Appointment(p.id, doc.id, d, id=len(self._items) + 1)
        self._items.append(a)
        return a

    def cancel_appointment(self, app_id: int) -> bool:
        for a in self._items:
            if a.id == app_id:
                a.status = "cancelled"
                return True
        return False


# ===================== Направление 2: социальные функции =====================
@dataclass
class Badge:
    code: str
    title: str
    points_reward: int = 10


@dataclass
class Challenge:
    challenge_id: int
    title: str
    metric_type: str       # steps / sleep_hours
    target_value: int
    end_date: date

    def is_completed(self, current_value: float) -> bool:
        return current_value >= self.target_value


@dataclass
class Community:
    community_id: int
    title: str
    interest_category: str
    members: List[Patient] = field(default_factory=list)
    challenges: List[Challenge] = field(default_factory=list)

    def add_member(self, p: Patient) -> None:
        if p not in self.members:
            self.members.append(p)

    def create_challenge(self, title: str, goal: int, metric="steps",
                         end: Optional[date] = None) -> Challenge:
        if goal <= 0 or not title.strip():
            raise ValueError("Название обязательно, цель должна быть положительной")
        if metric not in ("steps", "sleep_hours"):
            raise ValueError("Неизвестная метрика соревнования")
        c = Challenge(len(self.challenges) + 1, title.strip(), metric, goal, end or date.today())
        self.challenges.append(c)
        return c


class GamificationService:
    points_per_step = 0.01
    BADGES = {"steps10k": Badge("steps10k", "10 000 шагов", 50),
              "sleep8": Badge("sleep8", "Здоровый сон", 30)}

    def __init__(self):
        self.awarded = {}   # patient_id -> [Badge]

    def check_achievements(self, p: Patient, m: Measurement) -> List[Badge]:
        got = []
        if m.steps >= 10000:
            got.append(self.BADGES["steps10k"])
        if m.sleep_hours >= 8:
            got.append(self.BADGES["sleep8"])
        for b in got:
            self.award_badge(p, b)
        return got

    def award_badge(self, p: Patient, b: Badge) -> None:
        lst = self.awarded.setdefault(p.id, [])
        if b not in lst:
            lst.append(b)

    def build_leaderboard(self, ch: Challenge, results: List[tuple]) -> List[Patient]:
        """results: [(Patient, значение метрики)] -> участники по убыванию результата."""
        ranked = sorted(results, key=lambda kv: kv[1], reverse=True)
        return [p for p, _ in ranked]


# ===================== Направление 3: ИИ-аналитика ==========================
@dataclass
class RiskForecast:
    disease_name: str
    probability: float
    risk_horizon_days: int = 90
    detected_emotion: str = ""


@dataclass
class AiRecommendation(Recommendation):
    confidence_score: float = 0.0
    workout_plan: str = ""
    diet_plan: str = ""

    def explain_prediction(self) -> str:
        return f"Уверенность модели {self.confidence_score:.0%}: {self.text}"


class AiPredictionEngine:
    """Лёгкая эвристическая «модель» (заглушка под реальную ML-модель)."""
    model_version = "0.1-heuristic"

    def predict_pathology_risk(self, history: List[Measurement]) -> List[RiskForecast]:
        if not history:
            return []
        hr = sum(m.heart_rate for m in history) / len(history)
        stress = sum(m.stress_index for m in history) / len(history)
        steps = max(m.steps for m in history)
        sig = lambda x: 1 / (1 + math.exp(-x))
        return [RiskForecast("Гипертония", round(sig((hr - 85) / 8), 2)),
                RiskForecast("Диабет 2 типа", round(sig((6000 - steps) / 3000), 2)),
                RiskForecast("Депрессивное состояние", round(sig((stress - 70) / 10), 2))]

    def recognize_emotion_by_hrv(self, rr_intervals: List[float]) -> str:
        if len(rr_intervals) < 2:
            return "неопределено"
        diffs = [(a - b) ** 2 for a, b in zip(rr_intervals[1:], rr_intervals)]
        rmssd = math.sqrt(sum(diffs) / len(diffs))
        return "спокойствие" if rmssd > 40 else "умеренное напряжение" if rmssd > 20 \
            else "стресс"


class PersonalPlanGenerator:
    adaptation_rate = 0.1

    def generate_workout_plan(self, p: Patient, rf: RiskForecast) -> AiRecommendation:
        intens = "лёгкая ходьба 30 мин" if rf.probability > 0.6 else "кардио 40 мин"
        return AiRecommendation(patient_id=p.id, text=f"План тренировок при риске «{rf.disease_name}»",
                                confidence_score=1 - abs(0.5 - rf.probability),
                                workout_plan=f"5 раз в неделю: {intens}")

    def generate_diet_plan(self, p: Patient, rf: RiskForecast) -> AiRecommendation:
        return AiRecommendation(patient_id=p.id, text=f"Диета при риске «{rf.disease_name}»",
                                confidence_score=1 - abs(0.5 - rf.probability),
                                diet_plan="Меньше соли и сахара, больше овощей и клетчатки")
