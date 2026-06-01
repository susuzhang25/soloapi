"""Request rate limiting service using Redis."""

from __future__ import annotations

import time
from dataclasses import dataclass

from gateway.services.redis_client import safe_get, safe_incr, safe_set


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    reset_at: int
    retry_after: int = 0


class RateLimiterService:
    """Token bucket rate limiter with Redis backend."""

    @classmethod
    def check_rate_limit(
        cls,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Check if a request is allowed under the rate limit.
        
        Args:
            key: Unique identifier (e.g., "user:123", "api_key:abc")
            limit: Maximum requests allowed in the window
            window_seconds: Time window in seconds
            
        Returns:
            RateLimitResult with allowed status and metadata
        """
        redis_key = f"gateway:ratelimit:{key}"
        now = int(time.time())
        window_start = now - window_seconds
        
        # Get current count
        current_str = safe_get(redis_key)
        if current_str is None:
            # First request in this window
            safe_set(redis_key, "1", ex=window_seconds)
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit - 1,
                reset_at=now + window_seconds,
            )
        
        try:
            current = int(current_str)
        except (TypeError, ValueError):
            current = 0
        
        if current >= limit:
            # Rate limit exceeded
            ttl = safe_get(f"{redis_key}:ttl")
            reset_at = now + window_seconds
            if ttl:
                try:
                    reset_at = int(ttl)
                except (TypeError, ValueError):
                    pass
            
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_at=reset_at,
                retry_after=reset_at - now,
            )
        
        # Increment counter
        new_count = safe_incr(redis_key, 1)
        if new_count is None:
            # Redis error, allow request (fail open)
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit - 1,
                reset_at=now + window_seconds,
            )
        
        # Store reset time on first increment
        if new_count == 1:
            safe_set(f"{redis_key}:ttl", str(now + window_seconds), ex=window_seconds)
        
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=max(0, limit - new_count),
            reset_at=now + window_seconds,
        )

    @classmethod
    def check_user_rate_limit(cls, user_id: str, limit: int = 100, window_seconds: int = 60) -> RateLimitResult:
        """Check rate limit for a user."""
        return cls.check_rate_limit(f"user:{user_id}", limit, window_seconds)

    @classmethod
    def check_api_key_rate_limit(cls, api_key_id: str, limit: int = 100, window_seconds: int = 60) -> RateLimitResult:
        """Check rate limit for an API key."""
        return cls.check_rate_limit(f"api_key:{api_key_id}", limit, window_seconds)

    @classmethod
    def check_ip_rate_limit(cls, ip: str, limit: int = 1000, window_seconds: int = 60) -> RateLimitResult:
        """Check rate limit for an IP address."""
        return cls.check_rate_limit(f"ip:{ip}", limit, window_seconds)
