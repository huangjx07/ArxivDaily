#!/usr/bin/env python3
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app


DATA_DIR = ROOT / "static" / "data"
BY_DATE_DIR = DATA_DIR / "by-date"
SCAN_DAYS = 14
RECENT_DAYS = 5


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BY_DATE_DIR.mkdir(parents=True, exist_ok=True)


def counts_for_papers(papers: list[dict]) -> dict[str, int]:
    counts = {key: 0 for key in app.ARXIV_CATEGORIES}
    for paper in papers:
        for category in paper["categories"]:
            counts[category] += 1
    return counts


def write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    ensure_dirs()

    recent = app.fetch_recent_window(RECENT_DAYS)
    available_dates = [group["date"] for group in recent["days"]]

    today = app.today_local()
    for offset in range(SCAN_DAYS):
        target_day = today.fromordinal(today.toordinal() - offset)
        papers, source, debug = app.fetch_arxiv_papers(target_day)
        payload = {
            "date": target_day.isoformat(),
            "timezone": app.APP_TIMEZONE,
            "translation_enabled": False,
            "source": source,
            "categories": app.ARXIV_CATEGORIES,
            "counts": counts_for_papers(papers),
            "papers": papers,
            "debug": debug,
        }
        write_json(BY_DATE_DIR / f"{target_day.isoformat()}.json", payload)
        if papers and target_day.isoformat() not in available_dates:
            available_dates.append(target_day.isoformat())

    manifest = {
        "generated_at": app.datetime.now(app.app_timezone()).isoformat(),
        "timezone": app.APP_TIMEZONE,
        "available_dates": sorted(set(available_dates), reverse=True),
        "categories": app.ARXIV_CATEGORIES,
    }

    write_json(DATA_DIR / "recent.json", recent)
    write_json(DATA_DIR / "manifest.json", manifest)


if __name__ == "__main__":
    main()
