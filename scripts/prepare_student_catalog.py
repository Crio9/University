"""Classify source samples with NVIDIA and prepare a portable student catalog."""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from app.services.shortlist_collection import classify_telegram_batches
from app.core.config import settings
from app.db.database import AsyncSessionLocal, engine
from app.services.career_pages import (
    TBANK_INTERNSHIPS, YANDEX_INTERNSHIPS, read_tbank_internships, read_yandex_internships,
)
from app.services.prepared_catalog import CatalogSnapshot, save_prepared_catalog
from app.services.student_classifier import StudentProposal, classify_event_topics
from app.services.student_opportunities import source_candidate, utc
from app.services.student_sources import (
    DONDEVCONF_URL, HH_ROSTOV_URL, read_dondevconf, read_hh_rostov, read_telegram, telegram_record,
)
from app.services.telegram_source import fetch_channel_messages

CHANNELS = (
    "aston_trainee", "rndtechevents", "it61_events", "hackrnd", "ci_jobs", "it_interns", "competech",
    "hackathons", "fasietalks", "russianhackers_channel", "juniorbytes", "dstu_live", "it_61job", "rndtechchat",
)


async def collect(limit, export, export_limit):
    async def read_channel(name):
        if name == "it_61job" and export:
            return (await read_telegram(name, export.read_text(encoding="utf-8-sig")))[:export_limit]
        posts = await fetch_channel_messages(name, limit=limit, page_limit=4, time_budget=25)
        return [telegram_record(post) for post in posts]

    sources = [{"platform": "telegram", "username": channel} for channel in CHANNELS]
    websites = (
        (DONDEVCONF_URL, read_dondevconf), (HH_ROSTOV_URL, read_hh_rostov),
        (YANDEX_INTERNSHIPS, read_yandex_internships), (TBANK_INTERNSHIPS, read_tbank_internships),
    )
    sources += [{"platform": "website", "username": url} for url, _ in websites]
    data = await asyncio.gather(
        *(read_channel(channel) for channel in CHANNELS),
        *(reader() for _, reader in websites), return_exceptions=True,
    )
    reports = []
    records = []
    source_indices = []
    for index, (source, result) in enumerate(zip(sources, data, strict=True)):
        if not isinstance(result, list):
            reports.append({"source": source, "status": "error", "reason": "Источник не удалось прочитать."})
            continue
        reports.append({"source": source, "status": "ok", "received": len(result)})
        records.extend(result)
        source_indices.extend([index] * len(result))
    return reports, records, source_indices


async def build_snapshot(args):
    now = datetime.now(timezone.utc)
    reports, records, source_indices = await collect(args.per_source, args.export, args.export_limit)
    print(f"Fetched {len(records)} messages across {len(reports)} sources", flush=True)
    indexed = [(index, record) for index, record in enumerate(records) if record.source_url != DONDEVCONF_URL]
    indexed.sort(key=lambda pair: utc(pair[1].source_published_at) or now, reverse=True)
    proposals = await classify_telegram_batches(indexed, budget=args.timeout, rpm=args.rpm)
    for index, record in enumerate(records):
        if record.source_url != DONDEVCONF_URL:
            continue
        try:
            topics = await classify_event_topics(record.ingest_metadata["published_topics"])
        except Exception as exc:
            print(f"DonDevConf program classification failed: {type(exc).__name__}", flush=True)
            continue
        if topics:
            proposals[index] = StudentProposal(type="event", kind="open_call", topics=topics, priority=2)
    classified = Counter(source_indices[index] for index in proposals)
    accepted = Counter()
    candidates = []
    for index, proposal in proposals.items():
        if proposal is None:
            continue
        record = records[index]
        # Persist only the card and public link, including for a local chat export.
        if (candidate := source_candidate(record, now, proposal, model_classified=True)) is not None:
            candidates.append(replace(candidate, ai_priority=proposal.priority))
            accepted[source_indices[index]] += 1
    for index, report in enumerate(reports):
        if report["status"] == "ok":
            report.update(classified=classified[index], accepted=accepted[index])
    print(json.dumps(reports, ensure_ascii=False), flush=True)
    if not candidates:
        raise ValueError("No current candidates passed NVIDIA and source checks. Existing catalog preserved.")
    return CatalogSnapshot(prepared_at=now, candidates=candidates, report=reports)


async def run(args):
    if args.load:
        snapshot = CatalogSnapshot.model_validate_json(args.load.read_text(encoding="utf-8"))
    else:
        snapshot = await build_snapshot(args)
    if args.output:
        args.output.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")
    if args.load or args.save:
        try:
            async with AsyncSessionLocal.begin() as db:
                await save_prepared_catalog(db, snapshot)
        finally:
            await engine.dispose()
    print(f"Prepared {len(snapshot.candidates)} candidates", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="Local Telegram Desktop export of @it_61job")
    parser.add_argument("--export-limit", type=int, default=1174)
    parser.add_argument("--per-source", type=int, default=20, choices=range(1, 81), metavar="1..80")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--rpm", type=int, default=35)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--load", type=Path, help="Import a prepared JSON into the configured PostgreSQL database")
    parser.add_argument("--save", action="store_true", help="Write the prepared catalog to PostgreSQL")
    args = parser.parse_args()
    if not (args.output or args.load or args.save):
        parser.error("Choose --output, --load or --save")
    if not args.load and not settings.NVIDIA_API_KEY:
        parser.error("Set NVIDIA_API_KEY to prepare a catalog")
    if min(args.timeout, args.rpm, args.export_limit) <= 0:
        parser.error("Timeout, rate and export limit must be positive")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
