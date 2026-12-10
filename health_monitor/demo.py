"""Демо-данные, соответствующие макетам ТЗ (Соколов, Морозов, Волкова, Никитин, Белова)."""
from datetime import datetime, timedelta

from .devices import FitnessBand, PulseOximeter, SmartWatch
from .models import Doctor, Patient, Recommendation


def _history(ctx, dev, now, hours, step, anomalies=()):
    """Синхронизации от now-hours до now с шагом step ч; anomalies — смещения (ч назад)."""
    t = hours
    while t >= 0:
        if t in anomalies:
            dev.inject_anomaly()
        ctx.monitoring.sync_health_data(dev, now - timedelta(hours=t))
        t -= step


def seed_demo(ctx) -> None:
    if ctx.users.get_by_email("orlov@clinic.by"):
        return
    now = datetime.now()
    doc = ctx.access.register_doctor(Doctor(
        full_name="Орлов Виктор Михайлович", email="orlov@clinic.by", specialization="Кардиолог",
        clinic="Клиника №2, отделение кардиологии", license_no="MED-409182"), "doc1234")

    p = ctx.access.register_patient(Patient(
        full_name="Соколов Алексей Игоревич", email="sokolov.a@mail.by", age=28, height_cm=180,
        weight_kg=78, chronic_diseases="Синусовая аритмия, гипертония I ст.",
        wellbeing="Умеренная усталость, учащённое сердцебиение"), "pass1234", doctor_email=doc.email)
    ctx.users.update_patient(p)
    watch = SmartWatch("DEV-40912", "SmartWatch S9", p.id, seed=42)
    watch.paired = True
    ctx.devices.save(watch)
    oxi = PulseOximeter("DEV-10284", "OxyPulse Pro", p.id)
    ctx.devices.save(oxi)                       # отключён (paired = False)
    for i in range(30, 1, -1):                  # история за 5 суток
        ctx.monitoring.sync_health_data(watch, now - timedelta(hours=4 * i))
    # сегодня: нормы, затем аномалия и её повтор (как на макете Э3)
    for minutes in (-170, -110):
        ctx.monitoring.sync_health_data(watch, now + timedelta(minutes=minutes))
    watch.inject_anomaly()
    ctx.monitoring.sync_health_data(watch, now - timedelta(minutes=30))
    watch.inject_anomaly()
    ctx.monitoring.sync_health_data(watch, now)
    ctx.events.save_recommendation(Recommendation(
        patient_id=p.id, doctor_id=doc.id, text="Исключить нагрузки на 24 ч, контролировать АД"))

    others = [("Морозов Пётр Сергеевич", "morozov@mail.by", 45, FitnessBand, "DEV-20001", "FitBand 5", ()),
              ("Волкова Елена Викторовна", "volkova@mail.by", 61, FitnessBand, "DEV-20002", "FitBand 5", (30,)),
              ("Никитин Дмитрий Владимирович", "nikitin@mail.by", 52, SmartWatch, "DEV-20003", "SmartWatch S9", (18,)),
              ("Белова Мария Андреевна", "belova@mail.by", 34, SmartWatch, "DEV-20004", "SmartWatch S9", ())]
    for i, (name, mail, age, cls, did, model, anomalies) in enumerate(others):
        pt = ctx.access.register_patient(Patient(full_name=name, email=mail, age=age, height_cm=170,
                                                 weight_kg=75), "pass1234", doctor_email=doc.email)
        dev = cls(did, model, pt.id, seed=100 + i)
        dev.paired = True
        ctx.devices.save(dev)
        _history(ctx, dev, now, 48, 6, anomalies)
    volkova = ctx.users.get_by_email("volkova@mail.by")      # у неё рекомендация выполнена
    for r in ctx.events.recommendations_of(volkova.id):
        ctx.events.complete_recommendation(r.id)
