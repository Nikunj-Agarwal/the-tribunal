"""In-memory sliding-window per-IP rate limiter for Tribunal API endpoints."""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from ipaddress import ip_address
from threading import Lock

from fastapi import Request


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter keyed by client IP address.

    Buckets are ordered by their latest accepted request, so expired ones sit at the
    front and are evicted on every check. Tracked clients never exceed ``max_buckets``.
    """

    def __init__(
        self,
        max_requests: int = 10,
        window_seconds: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
        max_buckets: int = 10_000,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0.")
        if max_buckets < 1:
            raise ValueError("max_buckets must be >= 1.")
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._clock = clock
        self._lock = Lock()
        self._max_buckets = max_buckets
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def _evict_expired(self, cutoff: float) -> None:
        while self._buckets:
            oldest_key = next(iter(self._buckets))
            if self._buckets[oldest_key][-1] > cutoff:
                return
            del self._buckets[oldest_key]

    def check_and_record(self, client_key: str) -> tuple[bool, int]:
        """Allow and record a request, or reject with ``Retry-After`` seconds >= 1."""
        with self._lock:
            now = self._clock()
            cutoff = now - self._window_seconds
            self._evict_expired(cutoff)

            bucket = self._buckets.get(client_key)
            if bucket is None:
                if len(self._buckets) >= self._max_buckets:
                    self._buckets.popitem(last=False)
                bucket = self._buckets[client_key] = deque()

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self._max_requests:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + self._window_seconds) - now))
                return False, retry_after

            bucket.append(now)
            self._buckets.move_to_end(client_key)
            return True, 0


def extract_client_ip(request: Request, *, trusted_proxy_hops: int = 0) -> str:
    """Resolve the client IP, trusting only the right-hand ``X-Forwarded-For`` entries.

    Each proxy appends the peer it saw, so with N trusted proxies the Nth entry from the
    right was written by our own infrastructure. Anything further left is client-supplied
    and spoofable. Missing or malformed entries fall back to the socket peer.
    """
    if trusted_proxy_hops > 0:
        hops = [
            hop.strip()
            for header in request.headers.getlist("x-forwarded-for")
            for hop in header.split(",")
        ]
        if len(hops) >= trusted_proxy_hops:
            try:
                return str(ip_address(hops[-trusted_proxy_hops]))
            except ValueError:
                pass
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"
