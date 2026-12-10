"""Control-слой: сервисы анализа, уведомлений, аутентификации и мониторинга."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Iterable, List, Optional

from .devices import DeviceError, TelemetryService, WearableDevice
from .models import (AnomalyEvent, Doctor, HealthSummary, Measurement, Patient,
                     Recommendation, ThresholdRule, User)
from .validation import (ValidationError, check_password, check_range, check_text,
                         clean_email, clean_name)
from .repository import (Database, DeviceRepository, EventRepository,
                         IMeasurementRepository, MeasurementRepository, UserRepository)

log = logging.getLogger("health")


# ---------------------------------------------------------------- аномалии
class IAnomalyService(ABC):
    @abstractmethod
    def assess_risk(self, m: Measurement, rules: Iterable[ThresholdRule]
                    ) -> Optional[AnomalyEvent]: ...


class AnomalyService(IAnomalyService):
    """Простые правила: ЧСС > 100 или SpO2 < 92 и т.д."""
    NAMES = {"heart_rate": ("ЧСС", "HIGH", "LOW"), "spo2": ("SpO2", "HIGH", "LOW"),
             "stress_index": ("СТРЕСС", "HIGH", "LOW")}

    def assess_risk(self, m, rules):
        worst, worst_dev = None, 0.0
        for rule in rules:
            value = getattr(m, rule.vital_type, None)
            if not value or not rule.is_violated(value):
                continue
            dev = rule.deviation(value)
            if dev >= worst_dev:
                name = self.NAMES.get(rule.vital_type, (rule.vital_type.upper(),) * 3)[0]
                kind = "HIGH" if value > rule.max_value else "LOW"
                worst, worst_dev = (f"{name}_{kind}", value), dev
        if not worst:
            return None
        level = "high" if worst_dev >= 0.15 else "medium" if worst_dev >= 0.05 else "low"
        return AnomalyEvent(measurement_id=m.id or 0, detected_at=m.timestamp,
                            anomaly_type=worst[0], critical_value=worst[1], risk_level=level)


# ---------------------------------------------------------------- уведомления
class INotificationService(ABC):
    @abstractmethod
    def notify(self, doctor: Doctor, message: str) -> bool: ...
    @abstractmethod
    def send_push(self, patient: Patient, rec: Recommendation) -> bool: ...


class NotificationService(INotificationService):
    def __init__(self):
        self.outbox: List[str] = []   # имитация push/SMS/email

    def notify(self, doctor, message):
        self.outbox.append(f"[врачу {doctor.full_name}] {message}")
        log.info(self.outbox[-1])
        return True

    def send_push(self, patient, rec):
        self.outbox.append(f"[push {patient.full_name}] {rec.text}")
        log.info(self.outbox[-1])
        return True

    def notify_sensor_error(self, patient: Patient, text: str) -> bool:
        self.outbox.append(f"[push {patient.full_name}] Ошибка синхронизации: {text}")
        return True


class RecommendationService:
    """Персонализированные рекомендации по результатам анализа."""
    ADVICE = {
        "ЧСС_HIGH": "Учащённый пульс. Сделайте дыхательное упражнение, измерьте давление.",
        "SpO2_LOW": "Снижен уровень кислорода. Проветрите помещение, при ухудшении вызовите врача.",
        "СТРЕСС_HIGH": "Высокий уровень стресса. Сделайте паузу и короткую прогулку.",
    }

    def build(self, patient: Patient, event: AnomalyEvent, repeated: bool) -> Recommendation:
        text = self.ADVICE.get(event.anomaly_type, "Выявлено отклонение показателей.")
        if repeated:
            text += " Ситуация повторяется — свяжитесь с прикреплённым врачом."
        return Recommendation(patient_id=patient.id, text=text, anomaly_id=event.id)


# ---------------------------------------------------------------- аналитика
class IAnalyticsService(ABC):
    @abstractmethod
    def collect(self, m: Measurement) -> bool: ...
    @abstractmethod
    def calc_daily_stats(self, p: Patient, d: date) -> HealthSummary: ...


class AnalyticsService(IAnalyticsService):
    def __init__(self, repo: IMeasurementRepository):
        self.repo = repo
        self._cache = {}

    def collect(self, m):
        self._cache.pop((m.patient_id, m.timestamp.date()), None)  # инвалидируем тренд
        return True

    def calc_daily_stats(self, p, d):
        key = (p.id, d)
        today = d == date.today()
        if key in self._cache and not today:
            return self._cache[key]
        start = datetime.combine(d, datetime.min.time())
        ms = self.repo.find_by_patient(p.id, start, start + timedelta(days=1, microseconds=-1))
        s = HealthSummary(day=d.isoformat(), measurements=len(ms))
        if ms:
            hr = [m.heart_rate for m in ms if m.heart_rate]
            ox = [m.spo2 for m in ms if m.spo2]
            st = [m.stress_index for m in ms if m.stress_index]
            s.avg_heart_rate = round(sum(hr) / len(hr), 1) if hr else 0
            s.min_spo2 = min(ox) if ox else 0
            s.steps = max(m.steps for m in ms)
            s.sleep_hours = max(m.sleep_hours for m in ms)
            s.avg_stress = round(sum(st) / len(st), 1) if st else 0
        self._cache[key] = s
        return s

    def period_stats(self, p: Patient, days: int) -> List[HealthSummary]:
        today = date.today()
        return [self.calc_daily_stats(p, today - timedelta(days=i))
                for i in range(days - 1, -1, -1)]


# ---------------------------------------------------------------- доступ
class AccessError(Exception):
    pass


class AccessControlService:
    def __init__(self, users: UserRepository, events: EventRepository):
        self.users, self.events = users, events

    def register_patient(self, patient: Patient, password: str,
                         doctor_email: str = "") -> Patient:
        self._check_common(patient, password)
        patient.age = int(check_range("Возраст", patient.age, "age"))
        patient.height_cm = check_range("Рост (см)", patient.height_cm, "height")
        patient.weight_kg = check_range("Вес (кг)", patient.weight_kg, "weight")
        patient.chronic_diseases = check_text("Хронические болезни", patient.chronic_diseases, 200)
        doc = None
        if (doctor_email or "").strip():       # проверяем ДО создания учётной записи
            doc = self.users.get_by_email(clean_email(doctor_email))
            if not isinstance(doc, Doctor):
                raise AccessError("Врач с таким email не найден")
        self.users.add(patient, password)
        if doc:
            self.users.link(doc.id, patient.id)
        self.events.audit(patient.id, "register_patient")
        return patient

    def register_doctor(self, doctor: Doctor, password: str) -> Doctor:
        self._check_common(doctor, password)
        doctor.specialization = check_text("Специализация", doctor.specialization, 80, True)
        doctor.clinic = check_text("Учреждение и отделение", doctor.clinic, 120, True)
        doctor.license_no = check_text("Номер лицензии", doctor.license_no, 40, True)
        self.users.add(doctor, password)
        self.events.audit(doctor.id, "register_doctor")
        return doctor

    def _check_common(self, user: User, password: str) -> None:
        user.email = clean_email(user.email)
        user.full_name = clean_name(user.full_name)
        check_password(password)
        if self.users.get_by_email(user.email):
            raise AccessError("Пользователь с таким email уже существует")

    def login(self, email: str, password: str, role: str) -> Optional[User]:
        u = self.users.verify(email, password)
        ok = u is not None and bool(role) and u.get_role_title() == role
        self.events.audit(u.id if u else None, "login_ok" if ok else "login_fail")
        return u if ok else None

    def can_view(self, viewer: User, patient: Patient) -> bool:
        if viewer.id == patient.id:
            return True
        return isinstance(viewer, Doctor) and any(
            p.id == patient.id for p in self.users.patients_of(viewer.id))


# ---------------------------------------------------------------- мониторинг
class SyncState(Enum):
    WAITING = "Ожидание синхронизации"
    POLLING = "Опрос датчиков гаджета"
    CHECKING = "Проверка пороговых норм"
    NORMAL = "Формирование сводки нормы"
    ALARM = "Режим тревоги"
    REGISTERING = "Регистрация измерения"
    FAILURE = "Сбой датчика или связи"


class IHealthMonitoringService(ABC):
    @abstractmethod
    def sync_health_data(self, device: WearableDevice,
                         ts: Optional[datetime] = None) -> Optional[Measurement]: ...


class HealthMonitoringService(IHealthMonitoringService):
    """Фасад: реализует диаграммы последовательности и состояний."""

    def __init__(self, users: UserRepository, devices: DeviceRepository,
                 measurements: IMeasurementRepository, events: EventRepository,
                 telemetry: TelemetryService, anomaly: IAnomalyService,
                 notifier: NotificationService, analytics: AnalyticsService,
                 recommender: Optional[RecommendationService] = None):
        self.users, self.devices, self.measurements, self.events = users, devices, measurements, events
        self.telemetry, self.anomaly = telemetry, anomaly
        self.notifier, self.analytics = notifier, analytics
        self.recommender = recommender or RecommendationService()
        self.state = SyncState.WAITING
        self.trace: List[SyncState] = []
        self.last_event: Optional[AnomalyEvent] = None

    def _go(self, s: SyncState) -> None:
        self.state = s
        self.trace.append(s)

    def sync_health_data(self, device, ts=None):
        ts = ts or datetime.now()
        self.trace, self.last_event = [], None
        patient = self.users.get(device.owner_id)
        if not isinstance(patient, Patient):
            raise AccessError("Устройство не привязано к пациенту")
        # --- опрос датчиков
        self._go(SyncState.POLLING)
        try:
            vitals = self.telemetry.collect_telemetry(device, ts)
        except DeviceError as exc:
            self._go(SyncState.FAILURE)
            self.notifier.notify_sensor_error(patient, str(exc))
            self._go(SyncState.WAITING)
            return None
        # --- проверка норм
        self._go(SyncState.CHECKING)
        m = Measurement.create(patient, vitals, ts, device.device_id)
        self.measurements.save(m)
        event = self.anomaly.assess_risk(m, self.events.rules())
        if event is None:
            self._go(SyncState.NORMAL)
            self.analytics.calc_daily_stats(patient, ts.date())
        else:
            self._go(SyncState.ALARM)
            self.events.save_anomaly(event)
            self.last_event = event
            recent = self.events.anomalies_of(patient.id, ts - timedelta(hours=24))
            rec = self.recommender.build(patient, event, repeated=len(recent) >= 3)
            self.events.save_recommendation(rec)
            self.notifier.send_push(patient, rec)
            for doc in self.users.doctors_of(patient.id):
                self.notifier.notify(doc, f"{patient.full_name}: {event.anomaly_type}="
                                          f"{event.critical_value} (риск {event.risk_level})")
        # --- регистрация
        self._go(SyncState.REGISTERING)
        self.analytics.collect(m)
        self._go(SyncState.WAITING)
        return m

    def analyze_patient(self, patient: Patient, doctor: Doctor) -> bool:
        """Врач получает доступ к данным только своих пациентов."""
        return any(p.id == patient.id for p in self.users.patients_of(doctor.id))

    def issue_recommendation(self, doctor: Doctor, patient: Patient, text: str) -> Recommendation:
        if not isinstance(doctor, Doctor):
            raise AccessError("Выдавать рекомендации может только врач")
        text = check_text("Текст рекомендации", text, 500, required=True)
        if not self.analyze_patient(patient, doctor):
            raise AccessError("Пациент не прикреплён к врачу")
        rec = self.events.save_recommendation(
            Recommendation(patient_id=patient.id, doctor_id=doctor.id, text=text))
        self.notifier.send_push(patient, rec)
        self.events.audit(doctor.id, f"recommend patient={patient.id}")
        return rec


# ---------------------------------------------------------------- сводки для интерфейса
def anomaly_flags(ctx: "Context", p: Patient) -> Dict[int, str]:
    """measurement_id -> «АНОМАЛИЯ» (первая) или «ТРЕВОГА» (повтор за 24 ч)."""
    res, prev = {}, None
    for a in ctx.events.anomalies_of(p.id):
        repeat = prev is not None and a.detected_at - prev <= timedelta(hours=24)
        res[a.measurement_id] = "ТРЕВОГА" if repeat else "АНОМАЛИЯ"
        prev = a.detected_at
    return res


def patient_status(ctx: "Context", p: Patient):
    """(число аномалий текстом, статус) для списка пациентов врача."""
    ms = ctx.measurements.find_by_patient(p.id)
    last = ms[-1] if ms else None
    an = ctx.events.anomalies_of(p.id)
    recs = {r.anomaly_id: r for r in ctx.events.recommendations_of(p.id) if r.anomaly_id}
    repeat = len(an) >= 2 and an[-1].detected_at - an[-2].detected_at <= timedelta(hours=24)
    alarm = bool(last and an and an[-1].measurement_id == last.id and repeat)
    active = any(a.id in recs and not recs[a.id].is_completed for a in an)
    if alarm:
        status = "ТРЕВОГА"
    elif active:
        status = "контроль"
    else:
        status = "в норме" if last else "нет данных"
    if len(an) >= 2 and repeat:
        cnt = f"{len(an)} (повтор)"
    elif len(an) == 1:
        r = recs.get(an[0].id)
        cnt = "1 (выполн.)" if r and r.is_completed else "1 (активно)"
    else:
        cnt = str(len(an))
    return cnt, status, last


# ---------------------------------------------------------------- контекст
@dataclass
class Context:
    db: Database
    users: UserRepository
    devices: DeviceRepository
    measurements: MeasurementRepository
    events: EventRepository
    access: AccessControlService
    notifier: NotificationService
    analytics: AnalyticsService
    monitoring: HealthMonitoringService


def build_context(db_path: str = ":memory:") -> Context:
    db = Database(db_path)
    users, devices = UserRepository(db), DeviceRepository(db)
    meas, events = MeasurementRepository(db), EventRepository(db)
    notifier, analytics = NotificationService(), AnalyticsService(meas)
    mon = HealthMonitoringService(users, devices, meas, events, TelemetryService(),
                                  AnomalyService(), notifier, analytics)
    return Context(db, users, devices, meas, events, AccessControlService(users, events),
                   notifier, analytics, mon)
