"""Entry point: `python -m bot`."""

from __future__ import annotations

import asyncio
import logging
import os
import ssl
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from .db import DB
from .handlers import router
from .opendota import OpenDota
from .service import Service, load_roster
from .stratz import Stratz


def load_dotenv(path: str = ".env") -> None:
    """Tiny .env reader so there's no extra dependency."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class EnvProxySession(AiohttpSession):
    """Honour HTTPS_PROXY / SSL_CERT_FILE (aiohttp ignores them by default).

    Only used when HTTPS_PROXY is set, e.g. behind a corporate or sandbox proxy.
    """

    def __init__(self) -> None:
        super().__init__()
        cafile = os.getenv("SSL_CERT_FILE")
        if cafile:
            self._connector_init["ssl"] = ssl.create_default_context(cafile=cafile)

    async def create_session(self):
        from aiohttp import ClientSession

        if self._session is None or self._session.closed:
            self._session = ClientSession(connector=self._connector_type(**self._connector_init), trust_env=True)
        return self._session


COMMANDS = [
    BotCommand(command="last", description="Last game, or /last nick 5 for more"),
    BotCommand(command="ourlast", description="Squad's last game. /ourlast nick andrew 5"),
    BotCommand(command="match", description="Rate a match by ID"),
    BotCommand(command="week", description="Leaderboard, 7 days"),
    BotCommand(command="month", description="Leaderboard, 30 days"),
    BotCommand(command="us", description="Your story together. /us nick mic"),
    BotCommand(command="scoring", description="How scores work"),
    BotCommand(command="help", description="Help"),
]


async def main() -> None:
    load_dotenv()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("BOT_TOKEN is not set (see .env.example)")

    db = DB(os.getenv("DB_PATH", "bot.sqlite3"))
    await db.open()
    stratz_key = os.getenv("STRATZ_API_KEY")
    backup = Stratz(stratz_key) if stratz_key else None
    logging.info("STRATZ backup: %s", "on" if backup else "off (no STRATZ_API_KEY)")
    od = OpenDota(db, api_key=os.getenv("OPENDOTA_API_KEY") or None, backup=backup)
    roster = load_roster(os.getenv("FRIENDS_FILE", "friends.json"))
    logging.info("friend list: %s", ", ".join(f.name for f in roster))
    svc = Service(db, od, roster)

    session = EnvProxySession() if os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") else None
    bot = Bot(token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = Dispatcher(svc=svc)
    dp.include_router(router)

    await bot.set_my_commands(COMMANDS)
    asyncio.create_task(od.heroes())  # warm the hero-name cache
    try:
        await dp.start_polling(bot)
    finally:
        await od.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
