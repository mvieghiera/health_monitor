"""Тесты проверок ввода и ключевых сценариев:  python -m unittest tests_validation -v"""
import unittest
from datetime import datetime, timedelta

from health_monitor.demo import seed_demo
from health_monitor.devices import DeviceError, SmartWatch, TelemetryService
from health_monitor.models import Doctor, Patient, ThresholdRule
from health_monitor.services import (AccessError, anomaly_flags, build_context,
                                     patient_status)
from health_monitor.ui import HealthMonitoringApp
from health_monitor.validation import ValidationError


def pat(**kw):
    base = dict(full_name="Иванов Иван", email="ivan@mail.by", age=30, height_cm=170, weight_kg=70)
    return Patient(**{**base, **kw})


class Registration(unittest.TestCase):
    def setUp(self):
        self.ctx = build_context()
        self.reg = self.ctx.access.register_patient

    def bad(self, exc=ValidationError, **kw):
        with self.assertRaises(exc):
            self.reg(pat(**kw), kw.pop("pwd", "secret1"))

    def test_ok_and_email_normalised(self):
        p = self.reg(pat(email="  Ivan@Mail.BY "), "secret1")
        self.assertEqual(p.email, "ivan@mail.by")
        self.assertIsNotNone(self.ctx.access.login("IVAN@mail.by", "secret1", "Пациент"))

    def test_bad_email(self):
        for e in ("", "abc", "a@b", "a@@b.by", "a b@c.by"):
            self.bad(email=e)

    def test_duplicate_email_any_case(self):
        self.reg(pat(), "secret1")
        self.bad(AccessError, email="IVAN@mail.by")

    def test_bad_name(self):
        for n in ("", " ", "1", "123", "<b>x</b>", "x" * 200):
            self.bad(full_name=n, email="n@mail.by")

    def test_ranges(self):
        for k, v in (("age", 0), ("age", 200), ("age", -1), ("height_cm", 10), ("height_cm", 400),
                     ("weight_kg", 0), ("weight_kg", 1000)):
            self.bad(email="r@mail.by", **{k: v})

    def test_password(self):
        with self.assertRaises(ValidationError):
            self.reg(pat(), "123")
        with self.assertRaises(ValidationError):
            self.reg(pat(), "      ")

    def test_unknown_doctor_does_not_create_user(self):
        with self.assertRaises(AccessError):
            self.reg(pat(email="x@mail.by"), "secret1", "nobody@mail.by")
        self.assertIsNone(self.ctx.users.get_by_email("x@mail.by"))

    def test_doctor_required_fields(self):
        with self.assertRaises(ValidationError):
            self.ctx.access.register_doctor(Doctor(full_name="Петров Пётр", email="d@mail.by"), "secret1")

    def test_login_requires_matching_role(self):
        self.reg(pat(), "secret1")
        a = self.ctx.access
        self.assertIsNone(a.login("ivan@mail.by", "secret1", None))
        self.assertIsNone(a.login("ivan@mail.by", "secret1", "Врач"))
        self.assertIsNone(a.login("ivan@mail.by", "wrong", "Пациент"))
        self.assertIsNone(a.login("", "", "Пациент"))


class DevicesAndData(unittest.TestCase):
    def setUp(self):
        self.ctx = build_context()
        self.p = self.ctx.access.register_patient(pat(), "secret1")

    def test_device_id(self):
        for bad in ("", "A", "DEV 1", "DEV/1", "x" * 40):
            with self.assertRaises(ValidationError):
                self.ctx.devices.save(SmartWatch(bad, "m", self.p.id))

    def test_device_cannot_be_stolen(self):
        self.ctx.devices.save(SmartWatch("DEV-1", "m", self.p.id))
        with self.assertRaises(ValidationError):
            self.ctx.devices.save(SmartWatch("DEV-1", "m", 999))

    def test_telemetry_ranges(self):
        t = TelemetryService()
        for raw in ({"bpm": 900}, {"bpm": "abc"}, {"spo2": -3}, {"spo2": 130}, {"steps": -1}, {"stress": 500}):
            with self.assertRaises(DeviceError):
                t.normalize(raw)
        self.assertEqual(t.normalize({"sleep_min": 480})["sleep_hours"], 8.0)

    def test_bad_sensor_goes_to_failure_state(self):
        w = SmartWatch("DEV-2", "m", self.p.id)
        w.paired = True
        self.ctx.devices.save(w)
        w.connected = False
        self.assertIsNone(self.ctx.monitoring.sync_health_data(w))
        self.assertEqual([s.name for s in self.ctx.monitoring.trace], ["POLLING", "FAILURE", "WAITING"])

    def test_goals_validation_and_rollback_data(self):
        self.p.steps_goal = -5
        with self.assertRaises(ValidationError):
            self.ctx.users.update_patient(self.p)
        self.p.steps_goal, self.p.sleep_goal = 8000, 7.5
        self.ctx.users.update_patient(self.p)
        self.assertEqual(self.ctx.users.get(self.p.id).steps_goal, 8000)

    def test_threshold_rule(self):
        with self.assertRaises(ValueError):
            ThresholdRule("heart_rate", 120, 60)
        with self.assertRaises(ValueError):
            ThresholdRule("foo", 1, 2)


class DoctorRules(unittest.TestCase):
    def setUp(self):
        self.ctx = build_context()
        self.p = self.ctx.access.register_patient(pat(), "secret1")
        self.d = self.ctx.access.register_doctor(Doctor(
            full_name="Петров Пётр", email="doc@mail.by", specialization="Терапевт",
            clinic="К1", license_no="L-1"), "secret1")
        self.m = self.ctx.monitoring

    def test_must_be_attached(self):
        with self.assertRaises(AccessError):
            self.m.issue_recommendation(self.d, self.p, "ok")

    def test_text_rules(self):
        self.ctx.users.link(self.d.id, self.p.id)
        for t in ("", "   ", "x" * 501):
            with self.assertRaises(ValidationError):
                self.m.issue_recommendation(self.d, self.p, t)
        self.assertEqual(self.m.issue_recommendation(self.d, self.p, " Отдых ").text, "Отдых")

    def test_patient_cannot_issue(self):
        with self.assertRaises(AccessError):
            self.m.issue_recommendation(self.p, self.p, "hi")


class DemoScenario(unittest.TestCase):
    def test_demo_matches_mockups(self):
        ctx = build_context()
        seed_demo(ctx)
        doc = ctx.users.get_by_email("orlov@clinic.by")
        st = {p.full_name.split()[0]: patient_status(ctx, p)[:2] for p in ctx.users.patients_of(doc.id)}
        self.assertEqual(st["Соколов"], ("2 (повтор)", "ТРЕВОГА"))
        self.assertEqual(st["Волкова"], ("1 (выполн.)", "в норме"))
        self.assertEqual(st["Никитин"], ("1 (активно)", "контроль"))
        self.assertEqual(st["Морозов"], ("0", "в норме"))
        sok = ctx.users.get_by_email("sokolov.a@mail.by")
        self.assertEqual(sorted(anomaly_flags(ctx, sok).values()), ["АНОМАЛИЯ", "ТРЕВОГА"])
        self.assertEqual(len(ctx.devices.of_patient(sok.id)), 2)

    def test_console_survives_garbage_input(self):
        ctx = build_context()
        seed_demo(ctx)
        script = iter(["x", "1", "", "", "", "1", "orlov@clinic.by", "doc1234", "2", "99", "abc", "1", "0", "0", "0", "0"])
        out = []
        HealthMonitoringApp(ctx, lambda s: next(script), out.append).run()
        self.assertTrue(any("Неверный логин" in o for o in out))


if __name__ == "__main__":
    unittest.main()
