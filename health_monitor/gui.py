"""Оконный интерфейс (tkinter), построенный по макетам Э1–Э8 из ОМИС."""
from __future__ import annotations

import os
import random
import re
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

from .devices import DEVICE_TYPES
from .models import Doctor, Patient
from .services import AccessError, Context, anomaly_flags, patient_status
from .ui import export_report

F, FB, FS = ("Segoe UI", 9), ("Segoe UI", 9, "bold"), ("Segoe UI", 8)
GRAY, DARK, ROW_BAD = "#ececec", "#cfcfcf", "#dcdcdc"
DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
SPECIALIZATIONS = ("Врач-кардиолог", "Терапевт", "Эндокринолог", "Невролог")
METRICS = {"Умные часы": "ЧСС, кислород SpO2, шаги, сон, стресс",
           "Фитнес-браслет": "ЧСС, шаги, сон", "Пульсоксиметр": "ЧСС, кислород SpO2"}
DISCOVERABLE = [("DEV-40912", "SmartWatch Series 9", "Умные часы"),
                ("DEV-51377", "FitBand 5", "Фитнес-браслет"),
                ("DEV-10284", "OxyPulse Pro", "Пульсоксиметр")]


# ----------------------------------------------------------------- помощники
def short_name(full: str) -> str:
    parts = full.split()
    return parts[0] + "".join(f" {p[0]}." for p in parts[1:3]) if parts else full


def age_text(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} год"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} года"
    return f"{n} лет"


def stress_label(v: float) -> str:
    return "низкий" if v < 40 else "умеренный" if v < 70 else "высокий"


def fmt_int(n: float) -> str:
    return f"{int(n):,}".replace(",", " ")


def when_text(ts: datetime) -> str:
    today = datetime.now().date()
    if ts.date() == today:
        return f"{ts:%H:%M}"
    if ts.date() == today - timedelta(days=1):
        return "Вчера"
    return f"{ts:%d.%m}"


# ----------------------------------------------------------------- виджеты
class LabeledEntry(ttk.Frame):
    """Поле с подписью над ним, как на макетах."""

    def __init__(self, master, label, value="", readonly=False, show=None, values=None, width=30):
        super().__init__(master)
        self.var = tk.StringVar(value=value)
        ttk.Label(self, text=label, font=FS, foreground="#555").pack(anchor="w")
        if values:
            self.w = ttk.Combobox(self, textvariable=self.var, values=list(values),
                                  state="readonly", width=width)
        else:
            self.w = ttk.Entry(self, textvariable=self.var, show=show, width=width,
                               state="readonly" if readonly else "normal")
        self.w.pack(fill="x", ipady=3)

    def get(self) -> str:
        return self.var.get().strip()

    def set_enabled(self, on: bool) -> None:
        self.w.state(["!disabled"] if on else ["disabled"])


class SearchEntry(ttk.Entry):
    def __init__(self, master, placeholder, on_change, width=26):
        self.var = tk.StringVar(value=placeholder)
        super().__init__(master, textvariable=self.var, width=width, foreground="gray")
        self.ph, self.showing = placeholder, True
        self.bind("<FocusIn>", self._in)
        self.bind("<FocusOut>", self._out)
        self.var.trace_add("write", lambda *_: (not self.showing) and on_change())

    def _in(self, _):
        if self.showing:
            self.showing = False
            self.var.set("")
            self.configure(foreground="black")

    def _out(self, _):
        if not self.var.get():
            self.showing = True
            self.var.set(self.ph)
            self.configure(foreground="gray")

    def query(self) -> str:
        return "" if self.showing else self.var.get().strip().lower()


def make_table(parent, cols, widths, height=8, anchors=None) -> ttk.Treeview:
    t = ttk.Treeview(parent, columns=cols, show="headings", height=height, selectmode="browse")
    for i, (c, w) in enumerate(zip(cols, widths)):
        t.heading(c, text=c, anchor="w")
        t.column(c, width=w, anchor=(anchors[i] if anchors else "w"))
    t.tag_configure("bad", background=ROW_BAD, font=FB)
    return t


def btn(parent, text, cmd, primary=False, width=None):
    return ttk.Button(parent, text=text, command=cmd, width=width,
                      style="Primary.TButton" if primary else "TButton")


# ----------------------------------------------------------------- базовые окна
class BaseScreen(ttk.Frame):
    code = ""
    nav_active = ""

    def __init__(self, app: "GuiApp"):
        super().__init__(app)
        self.app, self.ctx = app, app.ctx
        self._job = None
        self.status = tk.StringVar()
        ttk.Label(self, text=self.get_title(), font=FB, padding=(10, 8)).pack(fill="x")
        ttk.Separator(self).pack(fill="x")
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True)
        items = self.nav_items()
        if items:
            side = ttk.Frame(main, padding=(10, 14), width=190)
            side.pack(side="left", fill="y")
            for label, target in items:
                cmd = target if callable(target) else (lambda t=target: self.app.show(t))
                active = label == self.nav_active
                ttk.Button(side, text=label, command=cmd, width=22,
                           style="NavActive.TButton" if active else "Nav.TButton").pack(
                    pady=3, anchor="w")
            ttk.Separator(main, orient="vertical").pack(side="left", fill="y")
        self.body = ttk.Frame(main, padding=14)
        self.body.pack(side="left", fill="both", expand=True)
        self.build(self.body)

    def get_title(self) -> str:
        return ""

    def nav_items(self):
        return []

    def build(self, body):
        raise NotImplementedError

    def destroy(self):
        if self._job:
            self.after_cancel(self._job)
        super().destroy()


class PatientScreen(BaseScreen):
    def nav_items(self):
        return [("Сводная панель", "Э3"), ("Привязка гаджета", "Э4"),
                ("Мой профиль и цели", "Э5"), ("Графики и отчёты", "Э6"),
                ("Выход из системы", self.app.logout)]


class DoctorScreen(BaseScreen):
    def nav_items(self):
        return [("Список пациентов", "Э7"), ("История и назначения", self.app.open_history),
                ("Выход из системы", self.app.logout)]


# ----------------------------------------------------------------- Э1
class LoginScreen(BaseScreen):
    code = "Э1"

    def get_title(self):
        return "Платформа мониторинга здоровья — вход в систему"

    def build(self, body):
        card = ttk.Frame(body, style="Card.TFrame", padding=22)
        card.place(relx=0.5, rely=0.42, anchor="center")
        ttk.Label(card, text="Мониторинг здоровья", font=("Segoe UI", 13, "bold")).pack(pady=(0, 12))
        self.email = LabeledEntry(card, "Логин", width=34)
        self.pwd = LabeledEntry(card, "Пароль", show="•", width=34)
        self.role = LabeledEntry(card, "Роль пользователя при входе", "Пациент",
                                 values=("Пациент", "Врач"), width=34)
        for w in (self.email, self.pwd, self.role):
            w.pack(fill="x", pady=4)
        btn(card, "Войти", self.submit, primary=True).pack(fill="x", pady=(10, 4), ipady=4)
        btn(card, "Регистрация (Пациент / Врач)", lambda: self.app.show("Э2")).pack(fill="x", ipady=2)
        self.err = ttk.Label(body, text="", style="Gray.TLabel")
        self.err.place(relx=0.5, rely=0.86, anchor="center")
        self.app.bind("<Return>", lambda e: self.submit())

    def submit(self):
        if not self.email.get() or not self.pwd.var.get():
            self.err.config(text="Введите логин и пароль")
            return
        if self.app.login(self.email.get(), self.pwd.var.get(), self.role.get()):
            self.app.show("Э3" if isinstance(self.app.current_user, Patient) else "Э7")
        else:
            self.err.config(text="Неверный логин или пароль")

    def destroy(self):
        self.app.unbind("<Return>")
        super().destroy()


# ----------------------------------------------------------------- Э2
class RegisterScreen(BaseScreen):
    code = "Э2"

    def get_title(self):
        return "Регистрация нового пользователя — создание учётной записи"

    def build(self, body):
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        self.name = LabeledEntry(body, "ФИО пользователя")
        self.role = LabeledEntry(body, "Тип регистрируемой учётной записи (Роль)", "Пациент",
                                 values=("Пациент", "Врач (специалист)"))
        self.email = LabeledEntry(body, "Логин (Email)")
        self.pwd = LabeledEntry(body, "Пароль", show="•")
        self.name.grid(row=0, column=0, sticky="we", padx=(0, 8), pady=4)
        self.role.grid(row=0, column=1, sticky="we", padx=(8, 0), pady=4)
        self.email.grid(row=1, column=0, sticky="we", padx=(0, 8), pady=4)
        self.pwd.grid(row=1, column=1, sticky="we", padx=(8, 0), pady=4)
        self.role.w.bind("<<ComboboxSelected>>", lambda e: self.apply_role())

        pf = ttk.Frame(body, style="Card.TFrame", padding=10)
        pf.grid(row=2, column=0, sticky="nsew", padx=(0, 8), pady=8)
        ttk.Label(pf, text="Анкета пациента (при роли «Пациент»)", font=FB).pack(anchor="w")
        self.anthro = LabeledEntry(pf, "Возраст, Рост (см) и Вес (кг)", "28 лет · 180 см · 78 кг")
        self.chronic = LabeledEntry(pf, "Хронические болезни")
        self.gadget = LabeledEntry(pf, "Тип носимого гаджета", "Умные часы (BLE)",
                                   values=[f"{t} (BLE)" for t in DEVICE_TYPES])
        self.doc_email = LabeledEntry(pf, "Email лечащего врача (необязательно)")
        self.pat_fields = [self.anthro, self.chronic, self.gadget, self.doc_email]
        for w in self.pat_fields:
            w.pack(fill="x", pady=3)

        df = ttk.Frame(body, style="Card.TFrame", padding=10)
        df.grid(row=2, column=1, sticky="nsew", padx=(8, 0), pady=8)
        ttk.Label(df, text="Анкета врача (при роли «Врач»)", font=FB).pack(anchor="w")
        self.spec = LabeledEntry(df, "Медицинская специализация", SPECIALIZATIONS[0],
                                 values=SPECIALIZATIONS)
        self.clinic = LabeledEntry(df, "Медицинское учреждение и отделение")
        self.lic = LabeledEntry(df, "Номер врачебной лицензии / табельный №")
        self.doc_fields = [self.spec, self.clinic, self.lic]
        for w in self.doc_fields:
            w.pack(fill="x", pady=3)

        bt = ttk.Frame(body)
        bt.grid(row=3, column=0, columnspan=2, sticky="w", pady=6)
        self.b_pat = btn(bt, "Зарегистрировать пациента", self.reg_patient, True, 26)
        self.b_doc = btn(bt, "Зарегистрировать врача", self.reg_doctor, True, 26)
        self.b_pat.pack(side="left", padx=(0, 10), ipady=3)
        self.b_doc.pack(side="left", padx=(0, 10), ipady=3)
        btn(bt, "Назад ко входу", lambda: self.app.show("Э1"), width=18).pack(side="left", ipady=3)
        self.apply_role()

    def apply_role(self):
        is_pat = self.role.get().startswith("Пациент")
        for w in self.pat_fields:
            w.set_enabled(is_pat)
        for w in self.doc_fields:
            w.set_enabled(not is_pat)
        self.b_pat.state(["!disabled"] if is_pat else ["disabled"])
        self.b_doc.state(["disabled"] if is_pat else ["!disabled"])

    def reg_patient(self):
        try:
            nums = re.findall(r"\d+(?:[.,]\d+)?", self.anthro.get())
            if len(nums) != 3:
                raise ValueError("Укажите возраст, рост и вес, например: 28 лет · 180 см · 78 кг")
            age, h, w = int(float(nums[0].replace(",", "."))), *[float(x.replace(",", ".")) for x in nums[1:3]]
            p = Patient(full_name=self.name.get(), email=self.email.get(), age=age,
                        height_cm=h, weight_kg=w, chronic_diseases=self.chronic.get())
            self.ctx.access.register_patient(p, self.pwd.var.get(), self.doc_email.get())
        except (AccessError, ValueError) as exc:
            messagebox.showerror("Ошибка регистрации", str(exc))
            return
        self.app.login(p.email, self.pwd.var.get(), "Пациент")
        self.app.pending_device_type = self.gadget.get().replace(" (BLE)", "")
        self.app.show("Э4")

    def reg_doctor(self):
        try:
            d = Doctor(full_name=self.name.get(), email=self.email.get(),
                       specialization=self.spec.get(), clinic=self.clinic.get(),
                       license_no=self.lic.get())
            self.ctx.access.register_doctor(d, self.pwd.var.get())
        except (AccessError, ValueError) as exc:
            messagebox.showerror("Ошибка регистрации", str(exc))
            return
        self.app.login(d.email, self.pwd.var.get(), "Врач")
        self.app.show("Э7")


# ----------------------------------------------------------------- Э3
class DashboardScreen(PatientScreen):
    code, nav_active = "Э3", "Сводная панель"
    AUTO_MS = 30_000

    def get_title(self):
        return f"Личный кабинет пациента — {short_name(self.app.current_user.full_name)}"

    def build(self, body):
        self.p: Patient = self.app.current_user
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.info = tk.StringVar()
        ttk.Label(top, textvariable=self.info).pack(side="left")
        self.search = SearchEntry(top, "Поиск...", self.refresh, width=20)
        self.search.pack(side="right")
        btn(top, "⟳ Синхронизировать", self.sync).pack(side="right", padx=8)
        cols = ("Время", "Пульс", "SpO2", "Шаги", "Сон / Стресс", "Статус")
        self.table = make_table(body, cols, (70, 80, 70, 80, 170, 110), height=8)
        self.table.pack(fill="x", pady=10)
        self.rec = tk.Text(body, height=5, wrap="word", state="disabled", relief="solid",
                           borderwidth=1, padx=10, pady=10, font=F)
        self.rec.pack(fill="x", pady=4)
        bt = ttk.Frame(body)
        bt.pack(fill="x", pady=10)
        btn(bt, "Мой профиль и цели", lambda: self.app.show("Э5"), True, 28).pack(side="left", ipady=4)
        btn(bt, "Детальные графики", lambda: self.app.show("Э6"), width=40).pack(
            side="left", padx=12, ipady=4)
        ttk.Label(body, textvariable=self.status, style="Gray.TLabel").pack(anchor="w")
        self.refresh()
        self._job = self.after(self.AUTO_MS, self.auto)

    def refresh(self):
        c, p = self.ctx, self.p
        act = [d for d in c.devices.of_patient(p.id) if d.paired]
        self.info.set((f"Гаджет: {act[0].model} (активен)" if act else "Гаджет: не привязан")
                      + "     Период: сегодня")
        self.table.delete(*self.table.get_children())
        start = datetime.combine(datetime.now().date(), datetime.min.time())
        flags, q = anomaly_flags(c, p), self.search.query()
        for m in c.measurements.find_by_patient(p.id, start):
            st = flags.get(m.id, "в норме")
            row = (f"{m.timestamp:%H:%M}", f"{m.heart_rate} уд/м", f"{m.spo2} %", fmt_int(m.steps),
                   f"{m.sleep_hours} ч / {stress_label(m.stress_index)}", st)
            if q and q not in " ".join(row).lower():
                continue
            self.table.insert("", "end", values=row, tags=(("bad",) if st != "в норме" else ()))
        lines = []
        recs = [r for r in c.events.recommendations_of(p.id) if not r.is_completed]
        sysr = [r for r in recs if not r.doctor_id]
        docr = [r for r in recs if r.doctor_id]
        if sysr:
            lines.append(f"Push-рекомендация: {sysr[-1].text}")
        if docr:
            d = c.users.get(docr[-1].doctor_id)
            lines.append(f"Врач {short_name(d.full_name) if d else ''}: «{docr[-1].text}»")
        self.rec.config(state="normal")
        self.rec.delete("1.0", "end")
        self.rec.insert("end", "\n".join(lines) or "Активных рекомендаций нет.")
        self.rec.config(state="disabled")

    def sync(self, quiet: bool = False):
        devices = [d for d in self.ctx.devices.of_patient(self.p.id) if d.paired]
        if not devices:
            if not quiet:
                messagebox.showinfo("Синхронизация", "Нет привязанных гаджетов.")
            return
        for d in devices:
            try:
                m = self.ctx.monitoring.sync_health_data(d)
            except AccessError as exc:
                self.status.set(str(exc))
                continue
            ev = self.ctx.monitoring.last_event
            if m is None:
                self.status.set(f"Сбой связи с устройством {d.device_id}")
            elif ev:
                self.status.set(f"Обнаружена аномалия: {ev.anomaly_type}")
                messagebox.showwarning("Тревога", f"Аномалия: {ev.anomaly_type} = "
                                                  f"{ev.critical_value:g}\nСм. рекомендацию на панели.")
            else:
                self.status.set(f"Синхронизировано в {datetime.now():%H:%M:%S}")
        self.refresh()

    def auto(self):
        self.sync(quiet=True)
        self._job = self.after(self.AUTO_MS, self.auto)


# ----------------------------------------------------------------- Э4
class DevicePairScreen(PatientScreen):
    code, nav_active = "Э4", "Привязка гаджета"

    def get_title(self):
        return "Личный кабинет пациента — сопряжение гаджета"

    def build(self, body):
        self.found = [d for d in DISCOVERABLE if not self.ctx.devices.get(d[0])]
        if not self.found:
            self.found = [(f"DEV-{random.randint(10000, 99999)}", "SmartWatch Series 9", "Умные часы")]
        pend = self.app.pending_device_type
        first = next((d for d in self.found if d[2] == pend), self.found[0])
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        self.owner = LabeledEntry(body, "ФИО владельца", self.app.current_user.full_name, readonly=True)
        self.model = LabeledEntry(body, "Модель устройства", first[1], readonly=True)
        self.metrics = LabeledEntry(body, "Передаваемые метрики", METRICS[first[2]], readonly=True)
        self.proto = LabeledEntry(body, "Протокол синхронизации",
                                  "Bluetooth Low Energy (BLE / REST API)", readonly=True)
        self.detected = LabeledEntry(body, "Обнаруженный гаджет", f"ID: {first[0]}",
                                     values=[f"ID: {d[0]}" for d in self.found])
        self.dtype = LabeledEntry(body, "Тип гаджета", first[2], readonly=True)
        for r, w in enumerate((self.owner, self.model, self.metrics, self.proto)):
            w.grid(row=r, column=0, sticky="we", padx=(0, 12), pady=4)
        self.detected.grid(row=0, column=1, sticky="we", pady=4)
        self.dtype.grid(row=1, column=1, sticky="we", pady=4)
        hint = ttk.Frame(body, style="Card.TFrame", padding=14)
        hint.grid(row=2, column=1, rowspan=2, sticky="nsew", pady=4)
        ttk.Label(hint, text="Включите Bluetooth\nна гаджете для\nсопряжения", justify="center").pack(
            expand=True)
        box = ttk.Frame(body, style="Card.TFrame", padding=10)
        box.grid(row=4, column=0, columnspan=2, sticky="we", pady=12)
        ttk.Label(box, wraplength=640, justify="left",
                  text="Инструкция: активируйте режим сопряжения на гаджете и подтвердите код "
                       "привязки для начала автоматической передачи показателей.").pack(anchor="w")
        bt = ttk.Frame(body)
        bt.grid(row=5, column=0, columnspan=2, sticky="w")
        btn(bt, "Подтвердить привязку", self.confirm, True, 24).pack(side="left", ipady=4)
        btn(bt, "Отмена (на панель)", lambda: self.app.show("Э3"), width=20).pack(
            side="left", padx=12, ipady=4)
        self.detected.w.bind("<<ComboboxSelected>>", lambda e: self.on_pick())

    def on_pick(self):
        dev_id = self.detected.get().replace("ID: ", "")
        d = next(x for x in self.found if x[0] == dev_id)
        self.model.var.set(d[1])
        self.dtype.var.set(d[2])
        self.metrics.var.set(METRICS[d[2]])

    def confirm(self):
        dev_id = self.detected.get().replace("ID: ", "")
        if self.ctx.devices.get(dev_id):
            messagebox.showerror("Привязка", "Гаджет уже привязан")
            return
        t = self.dtype.get()
        dev = DEVICE_TYPES[t](dev_id, self.model.get(), self.app.current_user.id)
        dev.paired = True
        try:
            self.ctx.devices.save(dev)
        except ValueError as exc:
            messagebox.showerror("Привязка", str(exc))
            return
        self.app.pending_device_type = None
        messagebox.showinfo("Привязка", "Гаджет привязан. Система начала приём данных.")
        self.app.show("Э3")


# ----------------------------------------------------------------- Э5
class ProfileScreen(PatientScreen):
    code, nav_active = "Э5", "Мой профиль и цели"

    def get_title(self):
        return f"Личный кабинет пациента — профиль и цели: {short_name(self.app.current_user.full_name)}"

    def build(self, body):
        p: Patient = self.app.current_user
        self.p = p
        LabeledEntry(body, "ФИО и антропометрия пациента",
                     f"{p.full_name} ({p.age} лет, рост {p.height_cm:g} см, вес {p.weight_kg:g} кг)",
                     readonly=True).pack(fill="x", pady=3)
        self.chronic = LabeledEntry(body, "Хронические заболевания", p.chronic_diseases)
        self.well = LabeledEntry(body, "Отметка самочувствия сегодня", p.wellbeing)
        self.goals = LabeledEntry(body, "Цели по активности (шаги и продолжительность сна)",
                                  f"{fmt_int(p.steps_goal)} шагов в сутки · не менее {p.sleep_goal:.1f} ч сна")
        for w in (self.chronic, self.well, self.goals):
            w.pack(fill="x", pady=3)
        ttk.Label(body, text="Привязанные гаджеты пользователя", font=FB).pack(anchor="w", pady=(10, 3))
        t = make_table(body, ("ID гаджета", "Модель", "Тип", "Статус"), (130, 170, 150, 140), height=4)
        t.pack(fill="x")
        for d in self.ctx.devices.of_patient(p.id):
            t.insert("", "end", values=(d.device_id, d.model, d.device_type,
                                        "активен (BLE)" if d.paired else "отключён"))
        bt = ttk.Frame(body)
        bt.pack(anchor="w", pady=12)
        btn(bt, "Сохранить цели", self.save, True, 20).pack(side="left", ipady=3)
        btn(bt, "Привязать гаджет", lambda: self.app.show("Э4"), width=20).pack(side="left", padx=10, ipady=3)
        btn(bt, "Назад на панель", lambda: self.app.show("Э3"), width=20).pack(side="left", ipady=3)

    def save(self):
        text = self.goals.get()
        try:
            steps = int(re.sub(r"\D", "", re.split(r"шаг", text)[0]))
            sleep = float(re.findall(r"(\d+(?:[.,]\d+)?)\s*ч", text)[0].replace(",", "."))
        except (ValueError, IndexError):
            messagebox.showerror("Профиль", "Формат целей: «10 000 шагов в сутки · не менее 8.0 ч сна»")
            return
        old = (self.p.steps_goal, self.p.sleep_goal, self.p.chronic_diseases, self.p.wellbeing)
        self.p.steps_goal, self.p.sleep_goal = steps, sleep
        self.p.chronic_diseases, self.p.wellbeing = self.chronic.get(), self.well.get()
        try:
            self.ctx.users.update_patient(self.p)
        except ValueError as exc:
            self.p.steps_goal, self.p.sleep_goal, self.p.chronic_diseases, self.p.wellbeing = old
            messagebox.showerror("Профиль", str(exc))
            return
        messagebox.showinfo("Профиль", "Изменения сохранены")


# ----------------------------------------------------------------- Э6
class ReportsScreen(PatientScreen):
    code, nav_active = "Э6", "Графики и отчёты"

    def get_title(self):
        return "Личный кабинет пациента — детальные графики за неделю / месяц"

    def build(self, body):
        self.p, self.stats = self.app.current_user, []
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.period = tk.StringVar(value="Период: Неделя")
        cb = ttk.Combobox(top, textvariable=self.period, state="readonly", width=16,
                          values=("Период: Неделя", "Период: Месяц"))
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.set_dates())
        self.d1, self.d2 = tk.StringVar(), tk.StringVar()
        ttk.Entry(top, textvariable=self.d1, width=12).pack(side="left", padx=8)
        ttk.Entry(top, textvariable=self.d2, width=12).pack(side="left")
        btn(top, "Построить", self.build_report, True, 14).pack(side="right")
        cols = ("Дата / День", "Ср. ЧСС", "SpO2", "Шаги", "Сон", "Стресс-индекс")
        self.table = make_table(body, cols, (110, 90, 70, 80, 70, 140), height=6)
        self.table.pack(fill="x", pady=8)
        self.canvas = tk.Canvas(body, height=150, bg="white", highlightthickness=1,
                                highlightbackground="#888")
        self.canvas.pack(fill="x")
        self.total = tk.StringVar()
        ttk.Label(body, textvariable=self.total, font=FB).pack(anchor="w", pady=8)
        bt = ttk.Frame(body)
        bt.pack(anchor="w")
        btn(bt, "Экспорт в XLSX", self.export, True, 18).pack(side="left", ipady=3)
        btn(bt, "Назад на панель", lambda: self.app.show("Э3"), width=18).pack(side="left", padx=10, ipady=3)
        self.set_dates()

    def set_dates(self):
        days = 7 if "Неделя" in self.period.get() else 30
        end = datetime.now().date()
        self.d1.set(f"{end - timedelta(days=days - 1):%d.%m.%Y}")
        self.d2.set(f"{end:%d.%m.%Y}")
        self.build_report()

    def build_report(self):
        try:
            a = datetime.strptime(self.d1.get().strip(), "%d.%m.%Y").date()
            b = datetime.strptime(self.d2.get().strip(), "%d.%m.%Y").date()
        except ValueError:
            messagebox.showerror("Период", "Даты вводите в формате ДД.ММ.ГГГГ")
            return
        if b < a or (b - a).days > 366:
            messagebox.showerror("Период", "Некорректный период (не более 366 дней)")
            return
        days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        self.stats = [s for s in (self.ctx.analytics.calc_daily_stats(self.p, d) for d in days)
                      if s.measurements]
        self.table.delete(*self.table.get_children())
        for s in self.stats:
            d = datetime.strptime(s.day, "%Y-%m-%d")
            self.table.insert("", "end", values=(
                f"{d:%d.%m} ({DAYS[d.weekday()]})", f"{s.avg_heart_rate:.0f} уд/м", f"{s.min_spo2} %",
                fmt_int(s.steps), f"{s.sleep_hours} ч",
                f"{s.avg_stress:.0f} ({stress_label(s.avg_stress)})"))
        if self.stats:
            avg = sum(s.avg_heart_rate for s in self.stats) / len(self.stats)
            ok = sum(s.steps >= self.p.steps_goal for s in self.stats) / len(self.stats) * 100
            self.total.set(f"Итого за период: ср. ЧСС {avg:.0f} уд/мин, норма активности выполнена на {ok:.0f}%")
        else:
            self.total.set("Итого за период: данных нет")
        self.draw()

    def draw(self):
        cv = self.canvas
        cv.delete("all")
        cv.update_idletasks()
        w, h, pad = max(cv.winfo_width(), 560), 150, 22
        cv.create_text(w / 2, 10, text="График динамики ЧСС, сна и шагов за выбранный период "
                                       "(красный — ЧСС, зелёный — сон, столбцы — шаги)", font=FS)
        n = len(self.stats)
        if not n:
            return
        slot = (w - 2 * pad) / n
        mx = lambda f: max(max(f(s) for s in self.stats), 1)
        sm, hm, sl = mx(lambda s: s.steps), mx(lambda s: s.avg_heart_rate), mx(lambda s: s.sleep_hours)
        y = lambda v, m: h - pad - (h - 2 * pad) * v / m
        hr, sp = [], []
        for i, s in enumerate(self.stats):
            x = pad + slot * i + slot / 2
            cv.create_rectangle(x - slot * .3, y(s.steps, sm), x + slot * .3, h - pad,
                                fill="#cfe0f5", outline="")
            hr.append((x, y(s.avg_heart_rate, hm)))
            sp.append((x, y(s.sleep_hours, sl)))
            if n <= 10 or i % 3 == 0:
                cv.create_text(x, h - 9, text=s.day[5:], font=FS)
        for pts, col in ((hr, "#d33"), (sp, "#2a9d4b")):
            for a, b in zip(pts, pts[1:]):
                cv.create_line(*a, *b, fill=col, width=2)
            for x, yy in pts:
                cv.create_oval(x - 3, yy - 3, x + 3, yy + 3, fill=col, outline="")

    def export(self):
        if not self.stats:
            messagebox.showinfo("Экспорт", "Нет данных для экспорта")
            return
        path = filedialog.asksaveasfilename(defaultextension=".xlsx",
                                            filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")])
        if path:
            base, ext = os.path.splitext(path)
            try:
                saved = export_report(self.stats, base, ext)
            except OSError as exc:
                messagebox.showerror("Экспорт", f"Не удалось сохранить файл: {exc}")
                return
            messagebox.showinfo("Экспорт", "Файл сохранён:\n" + saved)


# ----------------------------------------------------------------- Э7
class PatientListScreen(DoctorScreen):
    code, nav_active = "Э7", "Список пациентов"
    GROUPS = ("Группа риска: все", "Группа риска: ТРЕВОГА", "Группа риска: контроль",
              "Группа риска: в норме")

    def get_title(self):
        d = self.app.current_user
        return f"Рабочий кабинет врача: {short_name(d.full_name)} ({d.specialization.lower()})"

    def build(self, body):
        self.doc: Doctor = self.app.current_user
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.search = SearchEntry(top, "Поиск по ФИО...", self.fill, width=30)
        self.search.pack(side="left", ipady=2)
        self.group = tk.StringVar(value=self.GROUPS[0])
        cb = ttk.Combobox(top, textvariable=self.group, values=self.GROUPS, state="readonly", width=24)
        cb.pack(side="left", padx=12)
        cb.bind("<<ComboboxSelected>>", lambda e: self.fill())
        cols = ("ФИО пациента", "Возраст", "ЧСС / SpO2", "Аномалии", "Статус")
        self.table = make_table(body, cols, (210, 90, 110, 110, 110), height=10)
        self.table.pack(fill="both", expand=True, pady=10)
        self.table.bind("<Double-1>", lambda e: self.open())
        self.summary = tk.StringVar()
        ttk.Label(body, textvariable=self.summary, style="Gray.TLabel").pack(anchor="w")
        bt = ttk.Frame(body)
        bt.pack(anchor="w", pady=12)
        btn(bt, "Открыть историю и назначить", self.open, True, 30).pack(side="left", ipady=4)
        btn(bt, "Выход из системы", self.app.logout, width=24).pack(side="left", padx=12, ipady=4)
        self.items: Dict[str, Patient] = {}
        self.fill()

    def fill(self):
        self.table.delete(*self.table.get_children())
        self.items.clear()
        allp = self.ctx.users.patients_of(self.doc.id)
        grp, q, crit = self.group.get().replace("Группа риска: ", ""), self.search.query(), 0
        for p in allp:
            cnt, status, last = patient_status(self.ctx, p)
            crit += status in ("ТРЕВОГА", "контроль")
            if grp != "все" and status != grp or q and q not in p.full_name.lower():
                continue
            vit = f"{last.heart_rate} / {last.spo2}%" if last else "—"
            iid = self.table.insert("", "end", tags=(("bad",) if status == "ТРЕВОГА" else ()),
                                    values=(short_name(p.full_name), age_text(p.age), vit, cnt, status))
            self.items[iid] = p
        self.summary.set(f"Всего прикреплённых пациентов: {len(allp)} · требуют врачебного контроля: {crit}")

    def open(self):
        sel = self.table.selection()
        if not sel:
            messagebox.showinfo("Пациенты", "Выберите пациента в списке")
            return
        self.app.selected_patient = self.items[sel[0]]
        self.app.show("Э8")


# ----------------------------------------------------------------- Э8
class PatientHistoryScreen(DoctorScreen):
    code, nav_active = "Э8", "История и назначения"
    FILTERS = ("Фильтр: все события и рекомендации", "Фильтр: только критические события",
               "Фильтр: только врачебные рекомендации", "Фильтр: только невыполненные")

    def get_title(self):
        p = self.app.selected_patient
        return (f"Кабинет врача — пациент: {short_name(p.full_name)} "
                f"({p.age} лет, {p.chronic_diseases.lower() or 'без хронических заболеваний'})")

    def build(self, body):
        self.doc, self.p = self.app.current_user, self.app.selected_patient
        if not self.ctx.monitoring.analyze_patient(self.p, self.doc):
            ttk.Label(body, text="Нет доступа к данному пациенту").pack()
            return
        top = ttk.Frame(body)
        top.pack(fill="x")
        e = ttk.Entry(top, width=26)
        e.insert(0, f"Пациент: {short_name(self.p.full_name)}")
        e.state(["readonly"])
        e.pack(side="left", ipady=2)
        self.flt = tk.StringVar(value=self.FILTERS[0])
        cb = ttk.Combobox(top, textvariable=self.flt, values=self.FILTERS, state="readonly", width=38)
        cb.pack(side="left", padx=12)
        cb.bind("<<ComboboxSelected>>", lambda e: self.fill())
        self.table = make_table(body, ("Время", "Событие / Показатели", "Выданная рекомендация", "Статус"),
                                (80, 260, 290, 90), height=7)
        self.table.pack(fill="both", expand=True, pady=10)
        ttk.Label(body, text="Новый текстовый комментарий / врачебная рекомендация "
                             "(отобразится у пациента):", style="Gray.TLabel").pack(anchor="w")
        self.text = tk.Text(body, height=5, wrap="word", relief="solid", borderwidth=1, font=F)
        self.text.pack(fill="x", pady=4)
        bt = ttk.Frame(body)
        bt.pack(anchor="w", pady=10)
        btn(bt, "Выдать рекомендацию", self.issue, True, 24).pack(side="left", ipady=4)
        btn(bt, "К списку пациентов", lambda: self.app.show("Э7"), width=22).pack(
            side="left", padx=12, ipady=4)
        self.fill()

    def fill(self):
        self.table.delete(*self.table.get_children())
        ms = {m.id: m for m in self.ctx.measurements.find_by_patient(self.p.id)}
        recs = self.ctx.events.recommendations_of(self.p.id)
        by_anomaly = {r.anomaly_id: r for r in recs if r.anomaly_id}
        flags = anomaly_flags(self.ctx, self.p)
        rows = []
        for a in self.ctx.events.anomalies_of(self.p.id):
            m, r = ms.get(a.measurement_id), by_anomaly.get(a.id)
            repeat = " (повтор)" if flags.get(a.measurement_id) == "ТРЕВОГА" else ""
            ev = (f"ЧСС {m.heart_rate}, SpO2 {m.spo2}%{repeat}" if m else a.anomaly_type)
            given = "Требуется врачебный совет" if (not r or not r.doctor_id) and repeat else (
                r.text if r else "—")
            rows.append((a.detected_at, ev, given,
                         "выполнено" if r and r.is_completed else "новое", True))
        for r in recs:
            if not r.anomaly_id:
                rows.append((r.created_at, "Врачебная рекомендация", r.text,
                             "выполнено" if r.is_completed else "новое", False))
        f = self.flt.get()
        for ts, ev, given, st, crit in sorted(rows, key=lambda x: x[0], reverse=True):
            if "критические" in f and not crit or "врачебные" in f and crit \
                    or "невыполненные" in f and st == "выполнено":
                continue
            self.table.insert("", "end", values=(when_text(ts), ev, given, st),
                              tags=(("bad",) if crit and st == "новое" else ()))

    def issue(self):
        text = self.text.get("1.0", "end").strip()
        if not text:
            messagebox.showinfo("Рекомендация", "Введите текст рекомендации")
            return
        try:
            self.ctx.monitoring.issue_recommendation(self.doc, self.p, text)
        except (AccessError, ValueError) as exc:
            messagebox.showerror("Рекомендация", str(exc))
            return
        self.text.delete("1.0", "end")
        self.fill()
        messagebox.showinfo("Рекомендация", "Рекомендация выдана и отобразится у пациента")


# ----------------------------------------------------------------- приложение
SCREENS = {c.code: c for c in (LoginScreen, RegisterScreen, DashboardScreen, DevicePairScreen,
                               ProfileScreen, ReportsScreen, PatientListScreen, PatientHistoryScreen)}


class GuiApp(tk.Tk):
    def __init__(self, ctx: Context):
        super().__init__()
        self.ctx = ctx
        self.current_user = None
        self.selected_patient: Optional[Patient] = None
        self.pending_device_type: Optional[str] = None
        self.frame: Optional[BaseScreen] = None
        self.title("Платформа мониторинга здоровья")
        self.geometry("980x620")
        self.minsize(900, 600)
        self.configure(background="white")
        self.setup_style()
        self.show("Э1")

    def setup_style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", font=F, background="white")
        s.configure("TButton", background=GRAY, bordercolor="#444", relief="solid", padding=(12, 4))
        s.map("TButton", background=[("active", "#dedede")])
        s.configure("Primary.TButton", background=DARK, font=FB)
        s.map("Primary.TButton", background=[("active", "#bdbdbd")])
        s.configure("Nav.TButton", background="white", bordercolor="white", anchor="w", padding=(10, 5))
        s.map("Nav.TButton", background=[("active", "#f0f0f0")])
        s.configure("NavActive.TButton", background=DARK, font=FB, anchor="w", padding=(10, 5))
        s.configure("Card.TFrame", background="white", relief="solid", borderwidth=1)
        s.configure("Gray.TLabel", foreground="#777", background="white")
        s.configure("Treeview", rowheight=26, background="white", fieldbackground="white")
        s.configure("Treeview.Heading", background="#d9d9d9", font=FB, relief="flat", padding=4)

    def show(self, code: str) -> None:
        if self.frame is not None:
            self.frame.destroy()
        self.frame = SCREENS[code](self)
        self.frame.pack(fill="both", expand=True)

    def login(self, email, password, role) -> bool:
        self.current_user = self.ctx.access.login(email, password, role.split()[0])
        return self.current_user is not None

    def logout(self) -> None:
        if self.current_user:
            self.ctx.events.audit(self.current_user.id, "logout")
        self.current_user = self.selected_patient = None
        self.show("Э1")

    def open_history(self) -> None:
        if self.selected_patient is None:
            messagebox.showinfo("История", "Сначала выберите пациента в списке")
            self.show("Э7")
        else:
            self.show("Э8")
