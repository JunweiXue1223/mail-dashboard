"""Command line: Gmail sign-in and sync. Run from backend/:

    .venv/bin/python -m app.cli gmail-auth            # one-time browser sign-in (read-only)
    .venv/bin/python -m app.cli gmail-sync            # incremental after the first run
    .venv/bin/python -m app.cli gmail-sync --full --days 30
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from app.core.config import get_settings


async def _auth() -> None:
    from googleapiclient.discovery import build

    from app.services.gmail import GoogleGmailSource, load_credentials

    settings = get_settings()
    creds = await asyncio.to_thread(load_credentials, settings, interactive=True)
    source = GoogleGmailSource(build("gmail", "v1", credentials=creds, cache_discovery=False))
    print(f"Connected to {await source.email_address()} (read-only).")
    print(f"Token saved to {settings.gmail_token_path}")


async def _sync(full: bool, days: int | None, process: bool) -> None:
    from app.db.session import get_sessionmaker
    from app.services.gmail import open_gmail
    from app.services.gmail_sync import sync_gmail
    from app.services.ingest import get_or_create_user
    from app.services.pipeline import default_deps

    settings = get_settings()
    source = await open_gmail(settings)
    async with get_sessionmaker()() as session:
        user = await get_or_create_user(session, settings.default_user_email)
        r = await sync_gmail(
            session, user, source, default_deps(), settings,
            full=full, days=days, process=process,
        )
    print(
        f"{r.mode} sync: {r.listed} listed, {r.new} new, {r.already_had} already stored, "
        f"{r.skipped} skipped; processed {r.processed}, failed {r.failed}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("gmail-auth", help="sign in to Gmail (read-only) in the browser")
    sync = sub.add_parser("gmail-sync", help="fetch new Gmail messages and process them")
    sync.add_argument("--full", action="store_true", help="ignore the cursor; list a window")
    sync.add_argument("--days", type=int, help="window size for --full / first sync")
    sync.add_argument("--no-process", action="store_true", help="store only, skip the AI")
    args = parser.parse_args(argv)

    from app.services.gmail import GmailNotConnected

    try:
        if args.command == "gmail-auth":
            asyncio.run(_auth())
        else:
            asyncio.run(_sync(args.full, args.days, not args.no_process))
    except GmailNotConnected as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
