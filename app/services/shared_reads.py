"""One event loop per worker. Only public data may be shared."""
import asyncio
from collections import OrderedDict, deque
from functools import lru_cache
from time import monotonic


class Worker:
    def __init__(self, ai_limit):
        self.pending = {}
        self.windows = OrderedDict()
        self.results = OrderedDict()
        self.telegram = asyncio.Semaphore(2)
        self.ai = asyncio.Semaphore(ai_limit)
        self.telegram_until = 0.0
        self.cooldown = 0.0

    def expire_cache(self):
        now = monotonic()
        for key in [key for key, entry in self.results.items() if entry[0] <= now]:
            del self.results[key]

    def allow(self, key, limit):
        """One minute sliding window, bounded even if users rotate accounts."""
        now = asyncio.get_running_loop().time()
        times = self.windows.setdefault(key, deque())
        self.windows.move_to_end(key)
        if len(self.windows) > 4096:
            self.windows.popitem(last=False)
        while times and times[0] <= now - 60:
            times.popleft()
        if len(times) >= limit:
            return False
        times.append(now)
        return True

    async def once(self, key, read):
        task = self.pending.get(key)
        if task is None:
            task = asyncio.create_task(read())
            self.pending[key] = task

            def done(finished):
                self.pending.pop(key, None)
                if not finished.cancelled():
                    finished.exception()
            task.add_done_callback(done)
        return await asyncio.shield(task)


@lru_cache(maxsize=1)
def _worker(loop):
    from app.core.config import settings
    return Worker(settings.AI_PROCESSING_CONCURRENCY)


def current():
    return _worker(asyncio.get_running_loop())
