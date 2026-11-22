"""Recognize concrete event links shared across sources."""
import re
from urllib.parse import urlsplit


def event_key(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if parsed.scheme not in ("https", "http") or parsed.username is not None:
            return None
    except ValueError:
        return None
    if host == "timepad.ru" or host.endswith(".timepad.ru"):
        match = re.fullmatch(r"/event/(\d+)/?", parsed.path)
        if host == "afisha.timepad.ru":
            match = re.fullmatch(r"/[^/]+/events/[^/]+-(\d+)/?", parsed.path)
        if match:
            return "timepad:" + match[1]
    if host in ("leader-id.ru", "www.leader-id.ru"):
        match = re.fullmatch(r"/events/(\d+)/?", parsed.path)
        if match:
            return "leader-id:" + match[1]
    return None


def announcement_key(raw) -> str | None:
    direct = event_key(raw.source_url)
    if direct:
        return direct
    links = (raw.ingest_metadata or {}).get("links") or []
    keys = {key for link in links if isinstance(link, str) and (key := event_key(link))}
    return next(iter(keys)) if len(keys) == 1 else None
