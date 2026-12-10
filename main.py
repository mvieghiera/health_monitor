"""Точка входа.
  python main.py --demo            оконное приложение с демо-данными
  python main.py                   оконное приложение, чистая БД
  python main.py --console [--demo]  консольная версия
"""
import sys

from health_monitor.demo import seed_demo
from health_monitor.services import build_context


def main() -> None:
    ctx = build_context("health.db")
    if "--demo" in sys.argv:
        seed_demo(ctx)
        print("Демо-данные: пациент sokolov.a@mail.by / pass1234, врач orlov@clinic.by / doc1234")
    if "--console" in sys.argv:
        from health_monitor.ui import HealthMonitoringApp
        HealthMonitoringApp(ctx).run()
    else:
        from health_monitor.gui import GuiApp
        GuiApp(ctx).mainloop()


if __name__ == "__main__":
    main()
