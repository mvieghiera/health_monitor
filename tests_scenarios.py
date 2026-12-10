"""Автоматическая проверка сценариев 1–4 из ОМИС."""
from datetime import datetime
from health_monitor.services import build_context, SyncState
from health_monitor.ui import HealthMonitoringApp
from health_monitor.demo import seed_demo
from health_monitor.devices import SmartWatch
from health_monitor.models import Patient
from health_monitor.extensions import *

ctx = build_context()
seed_demo(ctx)
p = ctx.users.get_by_email("sokolov.a@mail.by"); doc = ctx.users.get_by_email("orlov@clinic.by")
assert len(ctx.measurements.find_by_patient(p.id)) >= 31
anoms = ctx.events.anomalies_of(p.id); assert anoms and anoms[-1].risk_level in ("medium", "high")
print("Аномалия:", anoms[-1]); print("Outbox:", *ctx.notifier.outbox[-2:], sep="\n  ")

# сбой связи
w = ctx.devices.of_patient(p.id)[0]; w.connected = False
assert ctx.monitoring.sync_health_data(w) is None
print("Трасса сбоя:", [s.name for s in ctx.monitoring.trace])
w.connected = True; ctx.monitoring.sync_health_data(w)
print("Трасса успеха:", [s.name for s in ctx.monitoring.trace])

# доступ
assert ctx.monitoring.analyze_patient(p, doc)
ctx.monitoring.issue_recommendation(doc, p, "Исключить нагрузки на 24 часа")

# UI по скрипту: врач -> пациент -> рекомендация; пациент -> панель, отчёт
script = iter(["1", "orlov@clinic.by", "doc1234", "2", "1", "1", "Приём завтра", "0", "0", "0", "0"])
out = []
HealthMonitoringApp(ctx, lambda s: next(script), out.append).run()
print("\n".join(out[:25]))
script = iter(["1", "sokolov.a@mail.by", "pass1234", "1", "1", "4", "1", "н", "0", "0", "0"])
out = []
HealthMonitoringApp(ctx, lambda s: next(script), out.append).run()
print("\n".join(out[:30]))

# расширения
rf = AiPredictionEngine().predict_pathology_risk(ctx.measurements.find_by_patient(p.id))
print(rf); print(PersonalPlanGenerator().generate_workout_plan(p, rf[0]).explain_prediction())
com = Community(1, "Бег", "sport"); com.add_member(p); ch = com.create_challenge("10к шагов", 10000)
print(GamificationService().build_leaderboard(ch, [(p, 11000)]))
print("ALL OK")
