# Система мониторинга здоровья с использованием носимых гаджетов

Python 3.10+, SQLite (стандартная библиотека). Внешние зависимости не обязательны.

    python main.py --demo             # оконное приложение (tkinter) с демо-данными
    python main.py                    # оконное приложение, чистая БД health.db
    python main.py --console --demo   # консольная версия
    python tests_scenarios.py  # проверка сценариев

Демо-учётки: пациент `sokolov.a@mail.by` / `pass1234`, врач `orlov@clinic.by` / `doc1234`.

## Структура (BCE, слои)
| Файл | Слой | Содержимое |
|---|---|---|
| models.py | Entity | User/Patient/Doctor, Measurement, AnomalyEvent, Recommendation, ThresholdRule, MonitoringPlan |
| devices.py | Подсистема сбора данных | WearableDevice (SmartWatch, FitnessBand, PulseOximeter), TelemetryService |
| repository.py | Подсистема хранения | SQLite, репозитории, IMeasurementRepository |
| services.py | Control | AnomalyService, NotificationService, AnalyticsService, AccessControlService, HealthMonitoringService (диаграммы последовательности и состояний) |
| gui.py | Boundary | Оконный интерфейс tkinter, окна Э1–Э8 по макетам |
| ui.py | Boundary | Консольная версия окон Э1–Э8 |
| extensions.py | Развитие | 1) ЭМК, тонометр, глюкометр, записи на приём; 2) сообщества, челленджи, бейджи; 3) ИИ-прогноз, планы |

## Проверки ввода (validation.py)
| Поле | Правило |
|---|---|
| Email | формат name@domain.tld, регистр не важен, уникален |
| ФИО | буквы, пробел, дефис, точка; 2–100 символов |
| Пароль | 6–64 символа |
| Возраст / рост / вес | 1–120 / 50–250 см / 20–300 кг |
| Анкета врача | специализация, учреждение, лицензия обязательны |
| Email врача при регистрации пациента | врач должен существовать (иначе пациент не создаётся) |
| ID гаджета | 3–20 символов (латиница, цифры, дефис), уникален, чужой занять нельзя |
| Цели | 1 000–100 000 шагов, сон 3–14 ч |
| Рекомендация | непустая, до 500 символов, только врач своему пациенту |
| Показания датчика | ЧСС 20–250, SpO2 50–100, стресс 0–100 и т.д.; иначе «сбой датчика» |
| Вход | роль обязательна и должна совпадать с учётной записью |
| Период отчёта | формат ДД.ММ.ГГГГ, не более 366 дней |

Тесты: `python tests_scenarios.py`, `python -m unittest tests_validation -v`.
Если `health.db` уже существует, удалите его, чтобы получить актуальные демо-данные.
