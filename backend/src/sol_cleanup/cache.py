import json
import time
from typing import Any

from redis.asyncio import Redis


class Cache:
    """JSON cache backed by Redis when REDIS_URL is set, otherwise in-process memory."""

    def __init__(self, redis_url: str, ttl_seconds: int):
        self.ttl = ttl_seconds
        self._redis = Redis.from_url(redis_url) if redis_url else None
        self._memory: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> Any | None:
        if self._redis is not None:
            raw = await self._redis.get(key)
        else:
            entry = self._memory.get(key)
            raw = entry[1] if entry and entry[0] > time.monotonic() else None
        return json.loads(raw) if raw is not None else None

    async def set(self, key: str, value: Any) -> None:
        raw = json.dumps(value)
        if self._redis is not None:
            await self._redis.set(key, raw, ex=self.ttl)
        else:
            self._memory[key] = (time.monotonic() + self.ttl, raw)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
