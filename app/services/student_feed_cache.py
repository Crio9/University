"""Short-lived parsed candidates for one local API process."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date

from app.services.student_opportunities import StudentOpportunity


@dataclass
class FeedBatch:
    day: date
    candidates: list[StudentOpportunity]
    ai_requested: bool
    classifier: str


batches: OrderedDict[str, FeedBatch] = OrderedDict()


def get_batch(token: str, day: date) -> FeedBatch | None:
    for key in list(batches):
        if batches[key].day < day:
            del batches[key]
    return batches.get(token)


def save_batch(token: str, batch: FeedBatch):
    batches[token] = batch
    if len(batches) > 256:
        batches.popitem(last=False)
