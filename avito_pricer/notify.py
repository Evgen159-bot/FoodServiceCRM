"""Уведомления о результатах прогона.

Пока только консоль. Канал для бота (MAX или Telegram) ещё не выбран:
в CRM решено использовать MAX, поэтому отправка в мессенджер добавится
отдельным модулем на этапе автоматизации (сначала только чтение сводки).
"""

from __future__ import annotations

import sys


def send(text: str, channel: str = "console") -> None:
    if channel != "console":
        print(f"[notify] канал {channel!r} пока не подключён, вывожу в консоль", file=sys.stderr)
    print(text)
