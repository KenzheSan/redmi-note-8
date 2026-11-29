"""Russian text of the bot.log messages the user should see; everything else stays in bot.log."""

import re

RULES = (
    (re.compile(r"^start PLAY\b"), "▶ Бот запущен — играет"),
    (re.compile(r"^start dry-run\b"), "▶ Бот запущен — пробный запуск, без нажатий"),
    (re.compile(r"^start collect\b"), "▶ Бот запущен — сбор символов карт"),
    (
        re.compile(r"^phone not answering for (\d+)s\b"),
        "⚠ Телефон не отвечает {0} с — бот остановлен",
    ),
    # Only the throttled report with a duration (loop.report_screen_loss), not every frame.
    (
        re.compile(r"^screen=\w+: no verified poker table; duration=(\d+)s"),
        "⚠ Не вижу стол {0} с (лобби или окно поверх стола) — жду без нажатий",
    ),
    (
        re.compile(r"^phone settings NOT restored\b"),
        "⚠ Настройки телефона не вернулись — вернутся при следующем запуске",
    ),
    (
        re.compile(r"^bot error: "),
        "⚠ Ошибка бота — бот остановлен, подробности в bot.log",
    ),
)


def russian(message):
    """The user's Russian line for a bot.log message, or None for a technical line."""
    for pattern, text in RULES:
        match = pattern.match(message)
        if match:
            return text.format(*match.groups())
    return None
