"""Fetch new emails from Gmail, then classify everything not yet classified.

    python -m mail.sync                    # last 30 days, up to 200 emails
    python -m mail.sync --days 90 --max 500
    python -m mail.sync --classify-only    # skip Gmail, just classify pending emails
"""
from __future__ import annotations

import argparse
import time
from typing import Callable

from . import db
from .classifier import classify, details_of
from .config import CLASSIFY_MODEL
from .preprocess import clean_body, rule_category

Progress = Callable[[int, int, str], None]


def fetch(conn, days: int = 30, max_results: int = 200, progress: Progress | None = None) -> int:
    from .gmail_client import get_message, get_service, list_message_ids

    service = get_service()
    known = db.existing_ids(conn)
    ids = [i for i in list_message_ids(service, f"newer_than:{days}d", max_results) if i not in known]
    for n, msg_id in enumerate(ids, 1):
        e = get_message(service, msg_id)
        e["body_text"] = clean_body(e.pop("body_plain"), e.pop("body_html"))
        db.upsert_email(conn, e)
        if progress:
            progress(n, len(ids), e["subject"])
    return len(ids)


def classify_pending(conn, progress: Progress | None = None) -> dict[str, int]:
    pending = db.unclassified(conn)
    stats = {"rule": 0, "llm": 0, "failed": 0}
    for n, e in enumerate(pending, 1):
        rule = rule_category(e)
        if rule:
            db.save_classification(conn, e["id"], rule, 1.0, e["snippet"][:200], {}, "rule", None)
            stats["rule"] += 1
        else:
            try:
                c = classify(e)
                db.save_classification(conn, e["id"], c.category, c.confidence, c.summary,
                                       details_of(c), "llm", CLASSIFY_MODEL)
                stats["llm"] += 1
            except Exception as exc:  # keep going; the email stays pending for the next run
                stats["failed"] += 1
                print(f"  ! {e['subject'][:60]}: {exc}")
                time.sleep(2)
        if progress:
            progress(n, len(pending), e["subject"])
    return stats


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--max", type=int, default=200)
    p.add_argument("--classify-only", action="store_true")
    args = p.parse_args()

    conn = db.connect()
    show = lambda n, total, subj: print(f"  [{n}/{total}] {subj[:70]}")
    if not args.classify_only:
        print("Fetching from Gmail...")
        print(f"  {fetch(conn, args.days, args.max, show)} new emails")
    print("Classifying...")
    print(f"  {classify_pending(conn, show)}")
    print(f"Totals: {db.category_counts(conn)}")


if __name__ == "__main__":
    main()
