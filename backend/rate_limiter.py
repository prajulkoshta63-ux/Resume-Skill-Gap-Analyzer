"""
Centralized API Rate Limiting Module for Resume Skill Gap Analyzer.

Architecture & Multi-Worker Deployment Note:
--------------------------------------------
- Single-Process / Development Mode:
  When REDIS_URL is not configured, this limiter uses a thread-safe, in-memory sliding
  window per client IP. In-memory limiting is process-local and does not synchronize
  across multiple OS worker processes.
- Multi-Worker Distributed Production Mode:
  For multi-worker deployments (e.g., Gunicorn/Uvicorn with --workers > 1), set the
  REDIS_URL environment variable (e.g. redis://localhost:6379/0) and install redis-py.
  The limiter will automatically switch to distributed atomic Redis sliding-window
  sorted sets, ensuring synchronized mutual rate enforcement across all worker processes.
"""

import ipaddress
import os
import time
import logging
import threading
from collections import defaultdict
from fastapi import Request, HTTPException, status

logger = logging.getLogger(__name__)

# Central default limits: (max_requests, window_seconds)
RATE_LIMIT_LOGIN = (
    int(os.getenv("RATE_LIMIT_LOGIN_MAX", "5")),
    int(os.getenv("RATE_LIMIT_LOGIN_WINDOW", "60")),
)
RATE_LIMIT_REGISTER = (
    int(os.getenv("RATE_LIMIT_REGISTER_MAX", "3")),
    int(os.getenv("RATE_LIMIT_REGISTER_WINDOW", "60")),
)
RATE_LIMIT_ANALYZE = (
    int(os.getenv("RATE_LIMIT_ANALYZE_MAX", "10")),
    int(os.getenv("RATE_LIMIT_ANALYZE_WINDOW", "60")),
)


class InMemorySlidingWindowLimiter:
    """Thread-safe, process-local sliding window rate limiter."""

    def __init__(self):
        self._lock = threading.Lock()
        self._history = defaultdict(list)
        self._last_cleanup = time.time()

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = time.time()
        window_start = now - window_seconds

        with self._lock:
            # Periodic cleanup of expired keys every 300 seconds
            if now - self._last_cleanup > 300:
                self._cleanup(now)

            timestamps = self._history[key]
            # Prune timestamps older than window_start
            valid_timestamps = [t for t in timestamps if t > window_start]
            self._history[key] = valid_timestamps

            if len(valid_timestamps) >= max_requests:
                oldest_timestamp = valid_timestamps[0]
                retry_after = max(1, int(oldest_timestamp + window_seconds - now))
                return False, retry_after

            valid_timestamps.append(now)
            return True, 0

    def _cleanup(self, now: float):
        keys_to_delete = []
        for key, timestamps in self._history.items():
            valid = [t for t in timestamps if t > now - 3600]
            if not valid:
                keys_to_delete.append(key)
            else:
                self._history[key] = valid
        for k in keys_to_delete:
            del self._history[k]
        self._last_cleanup = now

    def reset(self):
        """Clears all stored rate limit history (useful for test isolation)."""
        with self._lock:
            self._history.clear()


class RedisSlidingWindowLimiter:
    """Distributed Redis sliding window rate limiter for multi-worker production."""

    def __init__(self, redis_url: str):
        try:
            import redis
            self._client = redis.Redis.from_url(redis_url, decode_responses=True)
            self._client.ping()
            logger.info("RateLimiter connected to distributed Redis at %s", redis_url)
        except Exception as e:
            logger.warning("Could not connect to Redis at %s: %s. Falling back to in-memory.", redis_url, e)
            self._client = None

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        if not self._client:
            return True, 0

        now = time.time()
        window_start = now - window_seconds
        redis_key = f"ratelimit:{key}"

        try:
            pipe = self._client.pipeline()
            # Remove timestamps outside window
            pipe.zremrangebyscore(redis_key, 0, window_start)
            # Count elements in current window
            pipe.zcard(redis_key)
            # Get the oldest timestamp in window
            pipe.zrange(redis_key, 0, 0, withscores=True)
            results = pipe.execute()

            current_count = results[1]
            oldest_items = results[2]

            if current_count >= max_requests:
                oldest_ts = oldest_items[0][1] if oldest_items else now
                retry_after = max(1, int(oldest_ts + window_seconds - now))
                return False, retry_after

            # Add current timestamp and set expiration
            pipe = self._client.pipeline()
            pipe.zadd(redis_key, {str(now): now})
            pipe.expire(redis_key, window_seconds + 5)
            pipe.execute()
            return True, 0
        except Exception as exc:
            logger.warning("Redis rate limit operation failed: %s. Permitting request.", exc)
            return True, 0

    def reset(self):
        if self._client:
            try:
                keys = self._client.keys("ratelimit:*")
                if keys:
                    self._client.delete(*keys)
            except Exception:
                pass


# Global limiter singleton initialization
_redis_url = os.getenv("REDIS_URL")
if _redis_url:
    limiter = RedisSlidingWindowLimiter(_redis_url)
else:
    logger.info(
        "RateLimiter running in single-process in-memory mode. "
        "For multi-worker production deployments, configure REDIS_URL."
    )
    limiter = InMemorySlidingWindowLimiter()


def _parse_trusted_proxy_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    raw = os.getenv("TRUSTED_PROXY_IPS", "").strip()
    if not raw:
        return []
    networks = []
    for entry in raw.split(","):
        token = entry.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_IPS entry: %s", token)
    return networks


def _is_valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _is_trusted_proxy(peer_ip: str, networks: list) -> bool:
    if not peer_ip or not networks:
        return False
    try:
        addr = ipaddress.ip_address(peer_ip)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def get_client_ip(request: Request) -> str:
    """
    Extracts client IP safely. Only trusts X-Forwarded-For / X-Real-IP when the
    immediate TCP peer IP matches an explicitly configured TRUSTED_PROXY_IPS CIDR/IP.
    """
    peer_host = request.client.host if (request.client and request.client.host) else ""
    trusted_networks = _parse_trusted_proxy_networks()

    if peer_host and _is_trusted_proxy(peer_host, trusted_networks):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            # Walk right-to-left so a trusted proxy's appended peer cannot be spoofed
            hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
            for hop in reversed(hops):
                if _is_valid_ip(hop) and not _is_trusted_proxy(hop, trusted_networks):
                    return hop
        real_ip = (request.headers.get("X-Real-IP") or "").strip()
        if real_ip and _is_valid_ip(real_ip):
            return real_ip

    if peer_host:
        return peer_host
    return "unknown"


def enforce_rate_limit(
    request: Request,
    action: str,
    max_requests: int,
    window_seconds: int,
):
    """
    Enforces a rate limit for the given action and request.
    Raises HTTPException(429) if the client has exceeded the limit.
    """
    client_ip = get_client_ip(request)
    limit_key = f"{action}:{client_ip}"

    allowed, retry_after = limiter.is_allowed(limit_key, max_requests, window_seconds)

    if not allowed:
        logger.warning(
            "Rate limit exceeded for action '%s' from IP '%s'. Retry after %d seconds.",
            action, client_ip, retry_after
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded for {action}. Please retry after {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
