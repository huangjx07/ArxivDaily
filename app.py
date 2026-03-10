#!/usr/bin/env python3
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html import unescape
from dataclasses import dataclass
from datetime import date, datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo
from xml.etree import ElementTree


HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Shanghai")
ARXIV_API_URL = "https://export.arxiv.org/api/query"
ARXIV_ABS_URL = "https://arxiv.org/abs/"
ARXIV_LIST_URL_TEMPLATE = "https://arxiv.org/list/{category}/pastweek?show=2000"
ARXIV_CATEGORIES = {
    "cs.SD": "Sound",
    "eess.AS": "Audio and Speech Processing",
}
STATIC_DIR = Path(__file__).parent / "static"

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
ARXIV_NS = {"arxiv": "http://arxiv.org/schemas/atom"}
CACHE_TTL_SECONDS = 900
HEADING_BLOCK_RE = re.compile(r"<h3\b[^>]*>\s*(.*?)\s*</h3>", re.IGNORECASE | re.DOTALL)
DATE_SNIPPET_RE = re.compile(
    r"([A-Z][a-z]{2},?\s+\d{1,2}\s+[A-Z][a-z]{2}\s+\d{4}|[A-Z][a-z]{2}\s+\d{1,2},?\s+\d{4})"
)
ABS_LINK_RE = re.compile(
    r'/abs/([a-z\-]+/\d{7}|[0-9]{4}\.[0-9]{4,5}(?:v\d+)?)',
    re.IGNORECASE,
)
MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}


@dataclass
class CacheEntry:
    expires_at: float
    payload: Any


class TTLCache:
    def __init__(self) -> None:
        self._data: Dict[str, CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._data.get(key)
            if not entry:
                return None
            if entry.expires_at < time.time():
                self._data.pop(key, None)
                return None
            return entry.payload

    def set(self, key: str, payload: Any, ttl: int = CACHE_TTL_SECONDS) -> None:
        with self._lock:
            self._data[key] = CacheEntry(expires_at=time.time() + ttl, payload=payload)


papers_cache = TTLCache()
translation_cache = TTLCache()


def app_timezone() -> ZoneInfo:
    return ZoneInfo(APP_TIMEZONE)


def local_date_string() -> str:
    return datetime.now(app_timezone()).date().isoformat()


def today_local() -> date:
    return datetime.now(app_timezone()).date()


def parse_day(value: Optional[str]) -> date:
    if not value:
        return today_local()
    return date.fromisoformat(value)


def normalize_text(value: Optional[str]) -> str:
    return " ".join((value or "").split())


def canonical_arxiv_id(value: str) -> str:
    normalized = normalize_text(value)
    if normalized.startswith("http://") or normalized.startswith("https://"):
        normalized = normalized.rsplit("/", 1)[-1]
    return re.sub(r"v\d+$", "", normalized)


def fetch_url(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "arxiv-daily-audio-reader/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse_heading_day(text: str) -> Optional[date]:
    plain = unescape(re.sub(r"<[^>]+>", " ", text))
    plain = normalize_text(plain)
    match = DATE_SNIPPET_RE.search(plain)
    if not match:
        return None
    snippet = match.group(1).replace(",", "")
    for pattern in ("%a %d %b %Y", "%b %d %Y"):
        try:
            return datetime.strptime(snippet, pattern).date()
        except ValueError:
            continue
    return None


def extract_ids_from_pastweek_html(
    html: str, target_day: date
) -> Tuple[List[str], List[str], List[str]]:
    ids: List[str] = []
    heading_samples: List[str] = []
    available_days: List[str] = []
    headings = list(HEADING_BLOCK_RE.finditer(html))
    if not headings:
        return ids, heading_samples, available_days

    for index, heading in enumerate(headings):
        heading_text = normalize_text(unescape(re.sub(r"<[^>]+>", " ", heading.group(1))))
        if len(heading_samples) < 6:
            heading_samples.append(heading_text)
        heading_day = parse_heading_day(heading.group(1))
        if heading_day is not None:
            available_days.append(heading_day.isoformat())
        start = heading.end()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(html)
        if heading_day != target_day:
            continue

        block = html[start:end]
        seen: Set[str] = set()
        for match in ABS_LINK_RE.finditer(block):
            arxiv_id = match.group(1)
            if arxiv_id not in seen:
                ids.append(arxiv_id)
                seen.add(arxiv_id)
        break

    return ids, heading_samples, available_days


def fetch_recent_ids_for_category(category: str, target_day: date) -> Tuple[List[str], str]:
    cache_key = f"recent-ids:{category}:{target_day.isoformat()}"
    cached = papers_cache.get(cache_key)
    if cached is not None:
        return cached

    list_url = ARXIV_LIST_URL_TEMPLATE.format(category=category)
    html = fetch_url(list_url, timeout=30).decode("utf-8", errors="ignore")
    ids, heading_samples, available_days = extract_ids_from_pastweek_html(html, target_day)
    result = (ids, list_url, heading_samples, available_days)
    papers_cache.set(cache_key, result)
    return result


def chunked(values: List[str], size: int) -> List[List[str]]:
    return [values[index:index + size] for index in range(0, len(values), size)]


def fetch_paper_details_by_ids(id_list: List[str]) -> Dict[str, Dict[str, Any]]:
    details: Dict[str, Dict[str, Any]] = {}
    if not id_list:
        return details

    for batch in chunked(id_list, 50):
        query = urllib.parse.urlencode({"id_list": ",".join(batch)})
        raw_xml = fetch_url(f"{ARXIV_API_URL}?{query}", timeout=30)
        root = ElementTree.fromstring(raw_xml)

        for entry in root.findall("atom:entry", ATOM_NS):
            paper_id = normalize_text(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
            if not paper_id:
                continue

            arxiv_id = canonical_arxiv_id(paper_id)
            authors = [
                normalize_text(author.findtext("atom:name", default="", namespaces=ATOM_NS))
                for author in entry.findall("atom:author", ATOM_NS)
            ]
            title = normalize_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
            summary = normalize_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
            updated_text = normalize_text(
                entry.findtext("atom:updated", default="", namespaces=ATOM_NS)
            )
            updated_at = updated_text or None
            primary_category_node = entry.find("arxiv:primary_category", ARXIV_NS)
            primary_category = ""
            if primary_category_node is not None:
                primary_category = primary_category_node.attrib.get("term", "")

            categories = [
                category.attrib.get("term", "")
                for category in entry.findall("atom:category", ATOM_NS)
                if category.attrib.get("term") in ARXIV_CATEGORIES
            ]

            details[arxiv_id] = {
                "id": arxiv_id,
                "url": f"{ARXIV_ABS_URL}{arxiv_id}",
                "title": title,
                "summary": summary,
                "authors": [author for author in authors if author],
                "updated_at": updated_at,
                "categories": sorted(set(categories)),
                "primary_category": primary_category,
            }

    return details


def fetch_arxiv_papers(for_day: date) -> Tuple[List[Dict[str, Any]], str, Dict[str, Any]]:
    cache_key = f"papers:{for_day.isoformat()}"
    cached = papers_cache.get(cache_key)
    if cached is not None:
        return cached

    current_day = today_local()
    if abs((current_day - for_day).days) <= 7:
        ids_by_category: Dict[str, List[str]] = {}
        category_debug: Dict[str, Any] = {}
        all_ids: List[str] = []
        seen_ids: Set[str] = set()

        for category in ARXIV_CATEGORIES:
            category_ids, list_url, heading_samples, available_days = fetch_recent_ids_for_category(
                category, for_day
            )
            ids_by_category[category] = category_ids
            category_debug[category] = {
                "list_url": list_url,
                "matched_count": len(category_ids),
                "sample_ids": category_ids[:5],
                "heading_samples": heading_samples,
                "available_days": available_days,
            }
            for arxiv_id in category_ids:
                if arxiv_id not in seen_ids:
                    all_ids.append(arxiv_id)
                    seen_ids.add(arxiv_id)

        details_by_id = fetch_paper_details_by_ids(all_ids)
        papers: List[Dict[str, Any]] = []
        for arxiv_id in all_ids:
            detail = details_by_id.get(arxiv_id)
            if not detail:
                continue

            categories = sorted(
                category
                for category, ids in ids_by_category.items()
                if arxiv_id in ids
            )
            detail["categories"] = categories or detail["categories"]
            detail["listing_day"] = for_day.isoformat()
            papers.append(detail)

        merged_available_days = sorted(
            {
                item
                for value in category_debug.values()
                for item in value.get("available_days", [])
            },
            reverse=True,
        )
        result = (
            papers,
            "recent",
            {
                "mode": "recent",
                "requested_day": for_day.isoformat(),
                "all_unique_ids": len(all_ids),
                "available_days": merged_available_days,
                "categories": category_debug,
            },
        )
        papers_cache.set(cache_key, result)
        return result

    # Fallback for older dates. This is less accurate than the recent listing pages.
    query = urllib.parse.urlencode(
        {
            "search_query": "cat:cs.SD+OR+cat:eess.AS",
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": "500",
        }
    )
    raw_xml = fetch_url(f"{ARXIV_API_URL}?{query}", timeout=30)
    root = ElementTree.fromstring(raw_xml)
    papers: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()

    for entry in root.findall("atom:entry", ATOM_NS):
        paper_id = normalize_text(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
        if not paper_id or paper_id in seen_ids:
            continue

        published_text = normalize_text(
            entry.findtext("atom:published", default="", namespaces=ATOM_NS)
        )
        if not published_text:
            continue

        published_at = datetime.fromisoformat(published_text.replace("Z", "+00:00"))
        local_day = published_at.astimezone(app_timezone()).date()
        if local_day != for_day:
            continue

        categories = [
            category.attrib.get("term", "")
            for category in entry.findall("atom:category", ATOM_NS)
            if category.attrib.get("term") in ARXIV_CATEGORIES
        ]
        authors = [
            normalize_text(author.findtext("atom:name", default="", namespaces=ATOM_NS))
            for author in entry.findall("atom:author", ATOM_NS)
        ]
        title = normalize_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        summary = normalize_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))

        papers.append(
            {
                "id": paper_id.rsplit("/", 1)[-1],
                "url": paper_id,
                "title": title,
                "summary": summary,
                "authors": [author for author in authors if author],
                "updated_at": normalize_text(
                    entry.findtext("atom:updated", default="", namespaces=ATOM_NS)
                ),
                "listing_day": local_day.isoformat(),
                "categories": sorted(set(categories)),
                "primary_category": "",
            }
        )
        seen_ids.add(paper_id)

    result = (
        papers,
        "search-fallback",
        {
            "mode": "search-fallback",
            "requested_day": for_day.isoformat(),
            "matched_count": len(papers),
        },
    )
    papers_cache.set(cache_key, result)
    return result


def fetch_recent_window(days: int = 5) -> Dict[str, Any]:
    current_day = today_local()
    window: List[Dict[str, Any]] = []
    checked_days = 0
    offset = 0

    while len(window) < days and checked_days < 14:
        target_day = current_day.fromordinal(current_day.toordinal() - offset)
        papers, source, debug = fetch_arxiv_papers(target_day)
        checked_days += 1
        offset += 1
        if not papers:
            continue

        counts = {key: 0 for key in ARXIV_CATEGORIES}
        for paper in papers:
            for category in paper["categories"]:
                counts[category] += 1

        window.append(
            {
                "date": target_day.isoformat(),
                "source": source,
                "counts": counts,
                "paper_count": len(papers),
                "papers": papers,
                "debug": debug,
            }
        )

    return {
        "mode": "recent-window",
        "timezone": APP_TIMEZONE,
        "translation_enabled": bool(OPENAI_API_KEY),
        "days": window,
    }


def extract_response_text(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]

    chunks: List[str] = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            text_value = content.get("text")
            if isinstance(text_value, str):
                chunks.append(text_value)
    return "\n".join(chunks).strip()


def translate_summaries(items: List[Dict[str, str]]) -> Dict[str, str]:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured.")

    pending: List[Dict[str, str]] = []
    translated: Dict[str, str] = {}
    for item in items:
        cache_key = f"zh:{item['id']}:{item['text']}"
        cached = translation_cache.get(cache_key)
        if cached is not None:
            translated[item["id"]] = cached
            continue
        pending.append(item)

    if not pending:
        return translated

    body = {
        "model": OPENAI_MODEL,
        "input": [
            {
                "role": "system",
                "content": [
                    {
                        "type": "input_text",
                        "text": (
                            "You translate arXiv abstracts into Simplified Chinese. "
                            "Return valid JSON only with the shape "
                            '{"translations":[{"id":"...", "translation":"..."}]}. '
                            "Preserve technical terms, model names, equations, and citations where useful. "
                            "Make the Chinese concise and accurate."
                        ),
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps({"items": pending}, ensure_ascii=False),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_object",
            }
        },
    }
    request = urllib.request.Request(
        f"{OPENAI_BASE_URL}/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read().decode("utf-8"))

    text = extract_response_text(payload)
    parsed = json.loads(text)
    for item in parsed.get("translations", []):
        item_id = item.get("id")
        translation = normalize_text(item.get("translation", ""))
        if not item_id or not translation:
            continue
        translated[item_id] = translation

    for item in pending:
        value = translated.get(item["id"])
        if value:
            translation_cache.set(f"zh:{item['id']}:{item['text']}", value, ttl=86400)

    return translated


class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/papers":
            self.handle_papers(parsed)
            return
        if parsed.path == "/api/recent":
            self.handle_recent(parsed)
            return
        if parsed.path == "/api/debug":
            self.handle_debug(parsed)
            return
        if parsed.path == "/api/health":
            self.send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "today": local_date_string(),
                    "timezone": APP_TIMEZONE,
                    "translation_enabled": bool(OPENAI_API_KEY),
                },
            )
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/translate":
            self.handle_translate()
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def handle_papers(self, parsed: urllib.parse.ParseResult) -> None:
        params = urllib.parse.parse_qs(parsed.query)
        try:
            requested_day = parse_day(params.get("date", [None])[0])
            papers, source, debug = fetch_arxiv_papers(requested_day)
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid date. Use YYYY-MM-DD."})
            return
        except urllib.error.URLError as exc:
            self.send_json(
                HTTPStatus.BAD_GATEWAY,
                {"error": f"Failed to fetch arXiv data: {exc.reason}"},
            )
            return
        except Exception as exc:
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        counts = {key: 0 for key in ARXIV_CATEGORIES}
        for paper in papers:
            for category in paper["categories"]:
                counts[category] += 1

        self.send_json(
            HTTPStatus.OK,
            {
                "date": requested_day.isoformat(),
                "timezone": APP_TIMEZONE,
                "translation_enabled": bool(OPENAI_API_KEY),
                "source": source,
                "categories": ARXIV_CATEGORIES,
                "counts": counts,
                "papers": papers,
                "debug": debug,
            },
        )

    def handle_recent(self, parsed: urllib.parse.ParseResult) -> None:
        params = urllib.parse.parse_qs(parsed.query)
        try:
            days = int(params.get("days", ["5"])[0])
            days = max(1, min(days, 10))
            payload = fetch_recent_window(days)
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid days parameter."})
            return
        except urllib.error.URLError as exc:
            self.send_json(
                HTTPStatus.BAD_GATEWAY,
                {"error": f"Failed to fetch arXiv data: {exc.reason}"},
            )
            return
        except Exception as exc:
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        self.send_json(HTTPStatus.OK, payload)

    def handle_debug(self, parsed: urllib.parse.ParseResult) -> None:
        params = urllib.parse.parse_qs(parsed.query)
        try:
            requested_day = parse_day(params.get("date", [None])[0])
            papers, source, debug = fetch_arxiv_papers(requested_day)
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid date. Use YYYY-MM-DD."})
            return
        except urllib.error.URLError as exc:
            self.send_json(
                HTTPStatus.BAD_GATEWAY,
                {"error": f"Failed to fetch arXiv data: {exc.reason}"},
            )
            return
        except Exception as exc:
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        self.send_json(
            HTTPStatus.OK,
            {
                "date": requested_day.isoformat(),
                "source": source,
                "paper_count": len(papers),
                "debug": debug,
            },
        )

    def handle_translate(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_length)
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
            return

        items = payload.get("items")
        if not isinstance(items, list) or not items:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Request body must include items."})
            return

        normalized_items: List[Dict[str, str]] = []
        for item in items:
            item_id = normalize_text(str(item.get("id", "")))
            text = normalize_text(str(item.get("text", "")))
            if item_id and text:
                normalized_items.append({"id": item_id, "text": text})

        if not normalized_items:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No valid items to translate."})
            return

        try:
            translations = translate_summaries(normalized_items)
        except RuntimeError as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            self.send_json(
                HTTPStatus.BAD_GATEWAY,
                {
                    "error": "Translation request failed.",
                    "detail": detail[:1000],
                },
            )
            return
        except Exception as exc:
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        self.send_json(HTTPStatus.OK, {"translations": translations})

    def send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Serving on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
