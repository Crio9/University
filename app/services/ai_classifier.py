"""JSON client for NVIDIA chat completions."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from app.services.shared_reads import current

from app.core.config import settings

logger = logging.getLogger("uvicorn.error").getChild("myuni.nvidia")


class NVIDIAResponseError(ValueError):
    """The provider responded, but its completion cannot be used."""


def retry_delay(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return max(0, int(header))
        except ValueError:
            try:
                when = parsedate_to_datetime(header)
                return max(0, (when - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return 2 ** (attempt + 1)


class NVIDIAAIProvider:
    def __init__(self, client: httpx.AsyncClient | None = None, *, run_id: str = "-"):
        self.client = client
        self.run_id = run_id
        self.retry_not_before = 0.0

    async def complete_json(self, system_prompt: str, user_data: dict):
        if not settings.NVIDIA_API_KEY:
            raise RuntimeError("NVIDIA_API_KEY is not configured")
        payload = {
            "model": settings.NVIDIA_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_data, ensure_ascii=False, default=str)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": 3200,
        }
        if settings.NVIDIA_MODEL.startswith("nvidia/nemotron-3.5-"):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if self.client is not None:
            data = await self._request(self.client, payload)
        else:
            async with httpx.AsyncClient(timeout=settings.NVIDIA_TIMEOUT_SECONDS) as client:
                data = await self._request(client, payload)

        choice = None
        try:
            choice = data["choices"][0]
            contents = choice["message"]["content"]
            return json.loads(contents)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            truncated = isinstance(choice, dict) and choice.get("finish_reason") == "length"
            raise NVIDIAResponseError("truncated_json" if truncated else "invalid_json") from exc

    async def _request(self, client, payload):
        clock = asyncio.get_running_loop().time
        for attempt in range(settings.NVIDIA_MAX_RETRIES + 1):
            while self.retry_not_before > clock():
                await asyncio.sleep(max(0, self.retry_not_before - clock()))
            try:
                async with current().ai:
                    while current().cooldown > clock():
                        await asyncio.sleep(max(0, current().cooldown - clock()))
                    response = await client.post(
                        f"{settings.NVIDIA_BASE_URL.rstrip('/')}/chat/completions",
                        headers={"Authorization": f"Bearer {settings.NVIDIA_API_KEY}"},
                        json=payload,
                        timeout=settings.NVIDIA_TIMEOUT_SECONDS,
                    )
                response.raise_for_status()
                try:
                    return response.json()
                except ValueError as exc:
                    raise NVIDIAResponseError("invalid_http_json") from exc
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status == 429:
                    delay = retry_delay(exc.response, attempt)
                    self.retry_not_before = max(self.retry_not_before, clock() + delay)
                    current().cooldown = max(current().cooldown, self.retry_not_before)
                    logger.warning("nvidia_http status=429 run=%s model=%s retry_after_seconds=%d",
                                   self.run_id, settings.NVIDIA_MODEL, delay)
                if status not in {429, 500, 502, 503, 504} or attempt == settings.NVIDIA_MAX_RETRIES:
                    raise
                if status != 429:
                    await asyncio.sleep(retry_delay(exc.response, attempt))
            except httpx.RequestError:
                if attempt == settings.NVIDIA_MAX_RETRIES:
                    raise
                await asyncio.sleep(2 ** attempt)
