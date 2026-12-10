"""Boundary-слой: консольный интерфейс, 8 окон (Э1–Э8) по диаграмме состояний."""
from __future__ import annotations

import csv
from abc import ABC, abstractmethod
from datetime import datetime
from enum import Enum
from typing import Callable, Dict, Optional

from .devices import DEVICE_TYPES
from .models import Doctor, Patient
from .services import AccessError, Context


class Screen(ABC):
    code = ""
    title = ""

    def run(self, app: "HealthMonitoringApp") -> Optional[str]:
        app.out(f"\n{'=' * 64}\n {self.code}. {self.title}\n{'=' * 64}")
        self.render(app)
        return self.handle(app)

    @abstractmethod
    def render(self, app): ...

    @abstractmethod
    def handle(self, app) -> Optional[str]: ...


# ---------------------------------------------------------------- Э1
class LoginScreen(Screen):
    code, title = "Э1", "Вход в систему"

    def render(self, app):
        app.out("1 — Войти   2 — Регистрация (Пациент / Врач)   0 — Закрыть")

    def handle(self, app):
        c = app.ask("> ")
        if c == "0":
            return None
        if c == "2":
            return "Э2"
        if c == "1":
            email, pwd = app.ask("Логин (email): "), app.ask("Пароль: ")
            role = {"1": "Пациент", "2": "Врач"}.get(app.ask("Роль (1 — Пациент, 2 — Врач): "))
            if self.submit(app, email, pwd, role):
                return "Э3" if isinstance(app.current_user, Patient) else "Э7"
            app.out("Неверный логин или пароль")
        return "Э1"

    @staticmethod
    def submit(app, email, pwd, role) -> bool:
        return app.login(email, pwd, role)


# ---------------------------------------------------------------- Э2
class RegisterScreen(Screen):
    code, title = "Э2", "Регистрация пользователя (Пациент / Врач)"

    def render(self, app):
        app.out("1 — Зарегистрировать пациента   2 — Зарегистрировать врача   0 — Назад ко входу")

    def handle(self, app):
        c = app.ask("> ")
        try:
            if c == "1":
                name, email, pwd = app.ask("ФИО: "), app.ask("Email: "), app.ask("Пароль: ")
                p = Patient(full_name=name, email=email,
                            age=int(app.ask("Возраст: ") or 0),
                            height_cm=float((app.ask("Рост (см): ") or "0").replace(",", ".")),
                            weight_kg=float((app.ask("Вес (кг): ") or "0").replace(",", ".")),
                            chronic_diseases=app.ask("Хронические болезни: "))
                app.ctx.access.register_patient(p, pwd, app.ask("Email врача (необяз.): "))
                app.login(email, pwd, "Пациент")
                return "Э4"
            if c == "2":
                name, email, pwd = app.ask("ФИО: "), app.ask("Email: "), app.ask("Пароль: ")
                d = Doctor(full_name=name, email=email,
                           specialization=app.ask("Специализация: "),
                           clinic=app.ask("Учреждение: "), license_no=app.ask("Лицензия №: "))
                app.ctx.access.register_doctor(d, pwd)
                app.login(email, pwd, "Врач")
                return "Э7"
        except (AccessError, ValueError) as exc:
            app.out(f"Ошибка: {exc}")
            return "Э2"
        return "Э1"


# ---------------------------------------------------------------- Э3
class DashboardState(Enum):
    CLOSED = "Закрыто"
    CONNECTING = "Подключение"
    PANEL = "Сводная панель"
    DETAILS = "Детализация метрик"
    ALARM = "Индикация тревоги"
    ERROR = "Ошибка связи"


class DashboardScreen(Screen):
    code, title = "Э3", "Сводная панель здоровья"

    def __init__(self):
        self.state = DashboardState.CLOSED

    def render(self, app):
        p: Patient = app.current_user
        self.state = DashboardState.CONNECTING
        try:
            devices = app.ctx.devices.of_patient(p.id)
            ms = app.ctx.measurements.find_by_patient(
                p.id, datetime.combine(datetime.now().date(), datetime.min.time()))
            anomalies = app.ctx.events.anomalies_of(p.id)
            recs = [r for r in app.ctx.events.recommendations_of(p.id) if not r.is_completed]
        except Exception as exc:
            self.state = DashboardState.ERROR
            app.out(f"Ошибка связи: {exc}")
            return
        self.state = DashboardState.ALARM if recs else DashboardState.PANEL
        app.out(f"Пациент: {p.full_name}. Гаджеты: "
                f"{', '.join(f'{d.model} ({d.device_id})' for d in devices) or 'нет'}")
        app.out(f"{'Время':<7}{'Пульс':>6}{'SpO2':>6}{'Шаги':>7}{'Сон':>6}{'Стресс':>8}  Статус")
        bad = {a.measurement_id for a in anomalies}
        for m in ms[-8:]:
            app.out(f"{m.timestamp:%H:%M}  {m.heart_rate:>5}{m.spo2:>6}{m.steps:>7}"
                    f"{m.sleep_hours:>6}{m.stress_index:>8}  "
                    f"{'АНОМАЛИЯ' if m.id in bad else 'в норме'}")
        if not ms:
            app.out("Данных за сегодня нет — выполните синхронизацию.")
        for r in recs:
            app.out(f"! Рекомендация{' врача' if r.doctor_id else ''}: {r.text}")
        app.out("\n1 Синхронизировать  2 Привязка гаджета  3 Профиль и цели  "
                "4 Графики и отчёты  5 Отметить рекомендации выполненными  0 Выход")

    def handle(self, app):
        c = app.ask("> ")
        p = app.current_user
        if c == "1":
            for d in app.ctx.devices.of_patient(p.id):
                if d.paired:
                    m = app.ctx.monitoring.sync_health_data(d)
                    app.out("Синхронизация: " + ("успешно" if m else "сбой связи"))
        elif c == "2":
            return "Э4"
        elif c == "3":
            return "Э5"
        elif c == "4":
            self.state = DashboardState.DETAILS
            return "Э6"
        elif c == "5":
            for r in app.ctx.events.recommendations_of(p.id):
                app.ctx.events.complete_recommendation(r.id)
        elif c == "0":
            app.logout()
            self.state = DashboardState.CLOSED
            return "Э1"
        return "Э3"


# ---------------------------------------------------------------- Э4
class DevicePairScreenImpl(Screen):
    code, title = "Э4", "Привязка и сопряжение носимого гаджета"

    def render(self, app):
        app.out("Типы: " + ", ".join(f"{i + 1} — {t}" for i, t in enumerate(DEVICE_TYPES)))
        app.out("Включите Bluetooth на гаджете и введите код привязки. 0 — Отмена")

    @staticmethod
    def back(app):
        return "Э3" if isinstance(app.current_user, Patient) else "Э7"

    def handle(self, app):
        types = list(DEVICE_TYPES)
        choice = app.ask("Тип гаджета (номер, 0 — отмена): ")
        if choice == "0" or not choice.isdigit() or not 1 <= int(choice) <= len(types):
            return self.back(app)
        t = types[int(choice) - 1]
        dev_id = app.ask("ID гаджета (например DEV-40912): ")
        model = app.ask("Модель: ") or t
        dev = DEVICE_TYPES[t](dev_id, model, app.current_user.id)
        dev.paired = app.ask("Подтвердить привязку? (д/н): ").lower().startswith("д")
        if dev.paired:
            try:
                app.ctx.devices.save(dev)
                app.out("Гаджет привязан. Данные начнут поступать автоматически.")
            except ValueError as exc:
                app.out(f"Ошибка: {exc}")
        return "Э3"


# ---------------------------------------------------------------- Э5
class ProfileScreen(Screen):
    code, title = "Э5", "Профиль пациента, самочувствие и цели активности"

    def render(self, app):
        p: Patient = app.current_user
        app.out(f"{p.full_name}, {p.age} лет, {p.height_cm:g} см, {p.weight_kg:g} кг")
        app.out(f"Хронические заболевания: {p.chronic_diseases or '—'}")
        app.out(f"Самочувствие: {p.wellbeing or '—'}")
        app.out(f"Цели: {p.steps_goal} шагов/день, сон не менее {p.sleep_goal} ч")
        for d in app.ctx.devices.of_patient(p.id):
            app.out(f"  {d.device_id}  {d.model}  {d.device_type}")
        app.out("1 Сохранить цели  2 Привязать гаджет  0 Назад на панель")

    def handle(self, app):
        c, p = app.ask("> "), app.current_user
        if c == "1":
            old = (p.steps_goal, p.sleep_goal, p.wellbeing)
            try:
                p.steps_goal = int(app.ask("Шагов в день: ") or p.steps_goal)
                p.sleep_goal = float((app.ask("Часов сна: ") or str(p.sleep_goal)).replace(",", "."))
                p.wellbeing = app.ask("Самочувствие сегодня: ") or p.wellbeing
                app.ctx.users.update_patient(p)
            except ValueError as exc:
                p.steps_goal, p.sleep_goal, p.wellbeing = old
                app.out(f"Ошибка: {exc}")
            return "Э5"
        return "Э4" if c == "2" else "Э3"


# ---------------------------------------------------------------- Э6
class ReportsScreen(Screen):
    code, title = "Э6", "Детальные графики и отчёт за неделю / месяц"

    def render(self, app):
        app.out("1 — Неделя   2 — Месяц   0 — Назад на панель")

    def handle(self, app):
        c = app.ask("> ")
        if c not in ("1", "2"):
            return "Э3"
        stats = app.ctx.analytics.period_stats(app.current_user, 7 if c == "1" else 30)
        stats = [s for s in stats if s.measurements]
        app.out(f"{'Дата':<12}{'ЧСС':>6}{'SpO2':>6}{'Шаги':>7}{'Сон':>6}{'Стресс':>8}")
        for s in stats:
            bar = "█" * int(s.avg_heart_rate // 10)
            app.out(f"{s.day:<12}{s.avg_heart_rate:>6}{s.min_spo2:>6}{s.steps:>7}"
                    f"{s.sleep_hours:>6}{s.avg_stress:>8}  {bar}")
        if stats:
            avg = sum(s.avg_heart_rate for s in stats) / len(stats)
            goal = app.current_user.steps_goal
            ok = sum(s.steps >= goal for s in stats) / len(stats) * 100
            app.out(f"Итого: ср. ЧСС {avg:.0f} уд/мин, цель по шагам выполнена на {ok:.0f}%")
        if app.ask("Экспорт? (д/н): ").lower().startswith("д"):
            app.out("Файл сохранён: " + export_report(stats, "report"))
        return "Э6"


def export_report(stats, base: str, ext: str = ".xlsx") -> str:
    header = ["Дата", "Ср. ЧСС", "Мин. SpO2", "Шаги", "Сон, ч", "Стресс"]
    rows = [[s.day, s.avg_heart_rate, s.min_spo2, s.steps, s.sleep_hours, s.avg_stress]
            for s in stats]
    try:
        if ext.lower() == ".csv":
            raise ImportError          # пользователь выбрал CSV
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active
        ws.append(header)
        for r in rows:
            ws.append(r)
        wb.save(base + ".xlsx")
        return base + ".xlsx"
    except ImportError:  # без openpyxl — CSV
        with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";"); w.writerow(header); w.writerows(rows)
        return base + ".csv"


# ---------------------------------------------------------------- Э7
class PatientListScreen(Screen):
    code, title = "Э7", "Врачебный мониторинг: список пациентов"

    def render(self, app):
        d = app.current_user
        app.out(f"Рабочий кабинет врача: {d.full_name} ({d.specialization})")
        self.patients = app.ctx.users.patients_of(d.id)
        app.out(f"{'№':<3}{'ФИО':<28}{'Возр.':>6}{'ЧСС':>5}{'SpO2':>6}{'Аном.':>6}  Статус")
        crit = 0
        for i, p in enumerate(self.patients, 1):
            ms = app.ctx.measurements.find_by_patient(p.id)
            last = ms[-1] if ms else None
            an = len(app.ctx.events.anomalies_of(p.id))
            status = "ТРЕВОГА" if last and an and any(
                a.measurement_id == last.id for a in app.ctx.events.anomalies_of(p.id)) \
                else "в норме" if last else "нет данных"
            crit += status == "ТРЕВОГА"
            app.out(f"{i:<3}{p.full_name:<28}{p.age:>6}{(last.heart_rate if last else '-'):>5}"
                    f"{(last.spo2 if last else '-'):>6}{an:>6}  {status}")
        app.out(f"Всего прикреплённых пациентов: {len(self.patients)} — требуют контроля: {crit}")
        app.out("Номер пациента — открыть историю и назначить; 0 — выход из системы")

    def handle(self, app):
        c = app.ask("> ")
        if c.isdigit() and 1 <= int(c) <= len(self.patients):
            app.selected_patient = self.patients[int(c) - 1]
            return "Э8"
        if c == "0":
            app.logout()
            return "Э1"
        return "Э7"


# ---------------------------------------------------------------- Э8
class PatientHistoryScreen(Screen):
    code, title = "Э8", "История пациента, критические события и назначения"

    def render(self, app):
        p, d = app.selected_patient, app.current_user
        if not app.ctx.monitoring.analyze_patient(p, d):
            app.out("Нет доступа к пациенту")
            return
        app.out(f"Пациент: {p.full_name} ({p.age} л., {p.chronic_diseases or '—'})")
        ms = {m.id: m for m in app.ctx.measurements.find_by_patient(p.id)}
        for a in app.ctx.events.anomalies_of(p.id):
            m = ms.get(a.measurement_id)
            app.out(f"{a.detected_at:%d.%m %H:%M}  {a.anomaly_type}={a.critical_value:g}  "
                    f"риск {a.risk_level}  (ЧСС {m.heart_rate if m else '-'}, "
                    f"SpO2 {m.spo2 if m else '-'})")
        for r in app.ctx.events.recommendations_of(p.id):
            who = "врач" if r.doctor_id else "система"
            app.out(f"{r.created_at:%d.%m %H:%M}  [{who}] {r.text}  "
                    f"{'выполнено' if r.is_completed else 'активно'}")
        app.out("1 — Выдать рекомендацию   0 — К списку пациентов")

    def handle(self, app):
        if app.ask("> ") == "1":
            text = app.ask("Текст рекомендации: ")
            try:
                app.ctx.monitoring.issue_recommendation(
                    app.current_user, app.selected_patient, text)
                app.out("Рекомендация выдана")
            except (AccessError, ValueError) as exc:
                app.out(f"Ошибка: {exc}")
        return "Э7"


# ---------------------------------------------------------------- приложение
class HealthMonitoringApp:
    def __init__(self, ctx: Context, inp: Callable[[str], str] = input,
                 out: Callable[[str], None] = print):
        self.ctx, self._inp, self.out = ctx, inp, out
        self.current_user = None
        self.selected_patient: Optional[Patient] = None
        self.current_screen: Optional[Screen] = None
        self.screens: Dict[str, Screen] = {s.code: s for s in (
            LoginScreen(), RegisterScreen(), DashboardScreen(), DevicePairScreenImpl(),
            ProfileScreen(), ReportsScreen(), PatientListScreen(), PatientHistoryScreen())}

    def ask(self, prompt: str) -> str:
        return self._inp(prompt).strip()

    def login(self, email, password, role) -> bool:
        u = self.ctx.access.login(email, password, role)
        self.current_user = u
        return u is not None

    def logout(self) -> None:
        if self.current_user:
            self.ctx.events.audit(self.current_user.id, "logout")
        self.current_user = self.selected_patient = None

    def show(self, code: str) -> Optional[str]:
        self.current_screen = self.screens[code]
        return self.current_screen.run(self)

    def run(self, start: str = "Э1") -> None:
        code: Optional[str] = start
        while code:
            try:
                code = self.show(code)
            except (EOFError, KeyboardInterrupt):
                break
