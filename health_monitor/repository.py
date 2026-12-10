"""Подсистема хранения данных: SQLite + репозитории."""
from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional

from .devices import DEVICE_TYPES, WearableDevice
from .models import (AnomalyEvent, Administrator, Doctor, Measurement, Patient,
                     Recommendation, ThresholdRule, User)
from .validation import ValidationError, check_device_id, check_range, check_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
  email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
  role TEXT NOT NULL, age INTEGER, height REAL, weight REAL, chronic TEXT,
  steps_goal INTEGER DEFAULT 10000, sleep_goal REAL DEFAULT 8,
  wellbeing TEXT DEFAULT '', specialization TEXT, clinic TEXT, license_no TEXT);
CREATE TABLE IF NOT EXISTS devices(
  id TEXT PRIMARY KEY, model TEXT, type TEXT, owner_id INTEGER, paired INTEGER DEFAULT 0,
  FOREIGN KEY(owner_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS doctor_patient(
  doctor_id INTEGER, patient_id INTEGER, PRIMARY KEY(doctor_id, patient_id));
CREATE TABLE IF NOT EXISTS measurements(
  id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, device_id TEXT,
  ts TEXT, heart_rate INTEGER, spo2 INTEGER, steps INTEGER,
  sleep_hours REAL, stress_index INTEGER);
CREATE INDEX IF NOT EXISTS ix_meas ON measurements(patient_id, ts);
CREATE TABLE IF NOT EXISTS anomalies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, measurement_id INTEGER, detected_at TEXT,
  type TEXT, value REAL, risk_level TEXT);
CREATE TABLE IF NOT EXISTS recommendations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, doctor_id INTEGER,
  anomaly_id INTEGER, text TEXT, created_at TEXT, is_completed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS thresholds(
  vital TEXT PRIMARY KEY, min_value REAL, max_value REAL);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, ts TEXT);
"""

DEFAULT_RULES = [("heart_rate", 40, 100), ("spo2", 92, 100), ("stress_index", 0, 90)]


class Database:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        if not self.conn.execute("SELECT 1 FROM thresholds").fetchone():
            self.conn.executemany("INSERT INTO thresholds VALUES(?,?,?)", DEFAULT_RULES)
        self.conn.commit()


def hash_password(password: str, salt: Optional[bytes] = None):
    salt = salt or os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
    return h.hex(), salt.hex()


class UserRepository:
    def __init__(self, db: Database):
        self.c = db.conn

    @staticmethod
    def _to_user(r: sqlite3.Row) -> User:
        if r["role"] == "patient":
            return Patient(id=r["id"], full_name=r["full_name"], email=r["email"],
                           age=r["age"] or 0, height_cm=r["height"] or 0,
                           weight_kg=r["weight"] or 0, chronic_diseases=r["chronic"] or "",
                           steps_goal=r["steps_goal"], sleep_goal=r["sleep_goal"],
                           wellbeing=r["wellbeing"] or "")
        if r["role"] == "doctor":
            return Doctor(id=r["id"], full_name=r["full_name"], email=r["email"],
                          specialization=r["specialization"] or "",
                          clinic=r["clinic"] or "", license_no=r["license_no"] or "")
        return Administrator(id=r["id"], full_name=r["full_name"], email=r["email"])

    def add(self, user: User, password: str) -> User:
        ph, salt = hash_password(password)
        role = {"Пациент": "patient", "Врач": "doctor"}.get(user.get_role_title(), "admin")
        extra = {}
        if isinstance(user, Patient):
            extra = dict(age=user.age, height=user.height_cm, weight=user.weight_kg,
                         chronic=user.chronic_diseases)
        elif isinstance(user, Doctor):
            extra = dict(specialization=user.specialization, clinic=user.clinic,
                         license_no=user.license_no)
        cols = ["full_name", "email", "password_hash", "salt", "role", *extra]
        vals = [user.full_name, user.email, ph, salt, role, *extra.values()]
        cur = self.c.execute(
            f"INSERT INTO users({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
        self.c.commit()
        user.id = cur.lastrowid
        return user

    def get(self, uid: int) -> Optional[User]:
        r = self.c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        return self._to_user(r) if r else None

    def get_by_email(self, email: str) -> Optional[User]:
        r = self.c.execute("SELECT * FROM users WHERE email=?",
                           ((email or "").strip().lower(),)).fetchone()
        return self._to_user(r) if r else None

    def verify(self, email: str, password: str) -> Optional[User]:
        r = self.c.execute("SELECT * FROM users WHERE email=?",
                           ((email or "").strip().lower(),)).fetchone()
        if not r:
            return None
        h, _ = hash_password(password, bytes.fromhex(r["salt"]))
        return self._to_user(r) if hmac.compare_digest(h, r["password_hash"]) else None

    def link(self, doctor_id: int, patient_id: int) -> None:
        self.c.execute("INSERT OR IGNORE INTO doctor_patient VALUES(?,?)",
                       (doctor_id, patient_id))
        self.c.commit()

    def patients_of(self, doctor_id: int) -> List[Patient]:
        rows = self.c.execute(
            "SELECT u.* FROM users u JOIN doctor_patient d ON d.patient_id=u.id "
            "WHERE d.doctor_id=? ORDER BY u.full_name", (doctor_id,)).fetchall()
        return [self._to_user(r) for r in rows]

    def doctors_of(self, patient_id: int) -> List[Doctor]:
        rows = self.c.execute(
            "SELECT u.* FROM users u JOIN doctor_patient d ON d.doctor_id=u.id "
            "WHERE d.patient_id=?", (patient_id,)).fetchall()
        return [self._to_user(r) for r in rows]

    def update_patient(self, p: Patient) -> None:
        p.steps_goal = int(check_range("Цель по шагам", p.steps_goal, "steps_goal"))
        p.sleep_goal = check_range("Цель по сну (ч)", p.sleep_goal, "sleep_goal")
        p.chronic_diseases = check_text("Хронические заболевания", p.chronic_diseases, 200)
        p.wellbeing = check_text("Самочувствие", p.wellbeing, 200)
        self.c.execute("UPDATE users SET steps_goal=?, sleep_goal=?, wellbeing=?, "
                       "chronic=? WHERE id=?",
                       (p.steps_goal, p.sleep_goal, p.wellbeing, p.chronic_diseases, p.id))
        self.c.commit()

    def all_users(self) -> List[User]:
        return [self._to_user(r) for r in self.c.execute("SELECT * FROM users")]


class DeviceRepository:
    def __init__(self, db: Database):
        self.c = db.conn

    def save(self, d: WearableDevice) -> None:
        d.device_id = check_device_id(d.device_id)
        check_text("Модель устройства", d.model, 60, required=True)
        old = self.c.execute("SELECT owner_id FROM devices WHERE id=?", (d.device_id,)).fetchone()
        if old and old["owner_id"] != d.owner_id:
            raise ValidationError("Гаджет с таким ID уже привязан к другому пользователю")
        self.c.execute("INSERT OR REPLACE INTO devices VALUES(?,?,?,?,?)",
                       (d.device_id, d.model, d.device_type, d.owner_id, int(d.paired)))
        self.c.commit()

    def _build(self, r) -> WearableDevice:
        cls = DEVICE_TYPES.get(r["type"], list(DEVICE_TYPES.values())[0])
        d = cls(r["id"], r["model"], r["owner_id"])
        d.paired = bool(r["paired"])
        return d

    def of_patient(self, patient_id: int) -> List[WearableDevice]:
        return [self._build(r) for r in self.c.execute(
            "SELECT * FROM devices WHERE owner_id=?", (patient_id,))]

    def get(self, device_id: str) -> Optional[WearableDevice]:
        r = self.c.execute("SELECT * FROM devices WHERE id=?",
                           ((device_id or "").strip().upper(),)).fetchone()
        return self._build(r) if r else None


class IMeasurementRepository(ABC):
    @abstractmethod
    def find_by_patient(self, patient_id: int, since: Optional[datetime] = None,
                        until: Optional[datetime] = None) -> List[Measurement]: ...

    @abstractmethod
    def save(self, m: Measurement) -> Measurement: ...


class MeasurementRepository(IMeasurementRepository):
    def __init__(self, db: Database):
        self.c = db.conn

    def find_by_patient(self, patient_id, since=None, until=None):
        q, a = "SELECT * FROM measurements WHERE patient_id=?", [patient_id]
        if since:
            q += " AND ts>=?"; a.append(since.isoformat())
        if until:
            q += " AND ts<=?"; a.append(until.isoformat())
        rows = self.c.execute(q + " ORDER BY ts", a).fetchall()
        return [Measurement(id=r["id"], patient_id=r["patient_id"], device_id=r["device_id"],
                            timestamp=datetime.fromisoformat(r["ts"]),
                            heart_rate=r["heart_rate"], spo2=r["spo2"], steps=r["steps"],
                            sleep_hours=r["sleep_hours"], stress_index=r["stress_index"])
                for r in rows]

    def save(self, m: Measurement) -> Measurement:
        cur = self.c.execute(
            "INSERT INTO measurements(patient_id,device_id,ts,heart_rate,spo2,steps,"
            "sleep_hours,stress_index) VALUES(?,?,?,?,?,?,?,?)",
            (m.patient_id, m.device_id, m.timestamp.isoformat(), m.heart_rate, m.spo2,
             m.steps, m.sleep_hours, m.stress_index))
        self.c.commit()
        m.id = cur.lastrowid
        return m


class EventRepository:
    """Аномалии, рекомендации, пороговые правила, журнал аудита."""

    def __init__(self, db: Database):
        self.c = db.conn

    # --- аномалии
    def save_anomaly(self, a: AnomalyEvent) -> AnomalyEvent:
        cur = self.c.execute(
            "INSERT INTO anomalies(measurement_id,detected_at,type,value,risk_level) "
            "VALUES(?,?,?,?,?)", (a.measurement_id, a.detected_at.isoformat(),
                                  a.anomaly_type, a.critical_value, a.risk_level))
        self.c.commit()
        a.id = cur.lastrowid
        return a

    def anomalies_of(self, patient_id: int, since: Optional[datetime] = None):
        q = ("SELECT a.*, m.ts FROM anomalies a JOIN measurements m ON m.id=a.measurement_id "
             "WHERE m.patient_id=?")
        args = [patient_id]
        if since:
            q += " AND a.detected_at>=?"; args.append(since.isoformat())
        return [AnomalyEvent(id=r["id"], measurement_id=r["measurement_id"],
                             detected_at=datetime.fromisoformat(r["detected_at"]),
                             anomaly_type=r["type"], critical_value=r["value"],
                             risk_level=r["risk_level"])
                for r in self.c.execute(q + " ORDER BY a.detected_at", args)]

    # --- рекомендации
    def save_recommendation(self, r: Recommendation) -> Recommendation:
        r.text = check_text("Текст рекомендации", r.text, 500, required=True)
        cur = self.c.execute(
            "INSERT INTO recommendations(patient_id,doctor_id,anomaly_id,text,created_at,"
            "is_completed) VALUES(?,?,?,?,?,?)",
            (r.patient_id, r.doctor_id, r.anomaly_id, r.text, r.created_at.isoformat(),
             int(r.is_completed)))
        self.c.commit()
        r.id = cur.lastrowid
        return r

    def recommendations_of(self, patient_id: int) -> List[Recommendation]:
        return [Recommendation(id=r["id"], patient_id=r["patient_id"], doctor_id=r["doctor_id"],
                               anomaly_id=r["anomaly_id"], text=r["text"],
                               created_at=datetime.fromisoformat(r["created_at"]),
                               is_completed=bool(r["is_completed"]))
                for r in self.c.execute(
                    "SELECT * FROM recommendations WHERE patient_id=? ORDER BY created_at",
                    (patient_id,))]

    def complete_recommendation(self, rec_id: int) -> None:
        self.c.execute("UPDATE recommendations SET is_completed=1 WHERE id=?", (rec_id,))
        self.c.commit()

    # --- пороги
    def rules(self) -> List[ThresholdRule]:
        return [ThresholdRule(r["vital"], r["min_value"], r["max_value"])
                for r in self.c.execute("SELECT * FROM thresholds")]

    def set_rule(self, rule: ThresholdRule) -> None:
        if rule.vital_type not in ("heart_rate", "spo2", "stress_index"):
            raise ValidationError("Для этого показателя пороги не задаются")
        self.c.execute("INSERT OR REPLACE INTO thresholds VALUES(?,?,?)",
                       (rule.vital_type, rule.min_value, rule.max_value))
        self.c.commit()

    # --- аудит
    def audit(self, user_id: Optional[int], action: str) -> None:
        self.c.execute("INSERT INTO audit_log(user_id,action,ts) VALUES(?,?,?)",
                       (user_id, action, datetime.now().isoformat()))
        self.c.commit()
