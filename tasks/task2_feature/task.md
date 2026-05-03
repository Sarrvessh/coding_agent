# Task: Add Rate Limiting to Middleware

Add rate limiting to the `Middleware` class in `src/middleware.py`.

## Requirements

- Requests from the same IP address should be limited to **10 requests per minute**.
- Use an **in-memory sliding window counter** (no Redis, no external dependencies).
- When the rate limit is exceeded, return a `Response` with status `429` and body
  `"Too Many Requests"`.
- The rate limiter must be initialized in `__init__` and used in `process`.
- The public paths (`/login`, `/health`) are still subject to rate limiting.

## Implementation Notes

A sliding window counter tracks timestamps of recent requests per IP.
On each request:
1. Add the current timestamp to the IP's deque.
2. Evict timestamps older than 60 seconds from the front.
3. If the deque length > 10, reject with 429.

## Tests to Add

Add these tests to `tests/test_auth.py` (or a new `tests/test_rate_limit.py`):

1. Test that 10 requests from the same IP are allowed.
2. Test that the 11th request from the same IP is rejected with status 429.
3. Test that requests from different IPs are tracked independently.
4. Test that old requests (> 60s ago) are evicted and don't count toward the limit.

The existing 5 tests must continue to pass.
