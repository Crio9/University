"""JSON client for NVIDIA chat completions."""

import asyncio
import json

import httpx

from app.core.config import settings


class NVIDIAAIProvider:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client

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
        return json.loads(data["choices"][0]["message"]["content"])

    async def _request(self, client, payload):
        for attempt in range(settings.NVIDIA_MAX_RETRIES + 1):
            try:
                response = await client.post(
                    f"{settings.NVIDIA_BASE_URL.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.NVIDIA_API_KEY}"},
                    json=payload,
                    timeout=settings.NVIDIA_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                return response.json()
            except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                transient = isinstance(
                    exc, httpx.RequestError
                ) or exc.response.status_code in {429, 500, 502, 503, 504}
                if not transient or attempt == settings.NVIDIA_MAX_RETRIES:
                    raise
                await asyncio.sleep(0.1 * 2**attempt)
