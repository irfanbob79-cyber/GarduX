import argparse
import asyncio
import sys
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import text

# Ensure backend/ is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import async_session_factory, init_db


async def _reset_pattern() -> None:
    await init_db()
    async with async_session_factory() as db:
        await db.execute(text("DELETE FROM auth_config WHERE id = 1"))
        await db.execute(text("DELETE FROM auth_attempts"))
        await db.commit()
    print("[GarduX] Pattern lock has been reset. Open the web UI to configure a new pattern.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="gardux.cli", description="GarduX Management CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("reset-pattern", help="Reset Pattern Lock so a new pattern can be configured")
    sub.add_parser("create-secret", help="Generate a new Fernet APP_SECRET key")

    args = parser.parse_args()
    if args.command == "reset-pattern":
        asyncio.run(_reset_pattern())
    elif args.command == "create-secret":
        print(Fernet.generate_key().decode("utf-8"))


if __name__ == "__main__":
    main()
