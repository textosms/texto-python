# Changelog

All notable changes to `texto-sdk` are documented here. This project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Context manager support (`with Texto(...) as texto:`) and `close()`; an
  injected `session=` is left open for the caller.
- Argument validation on the client, `send`, `send_batch` and every endpoint
  that takes an id or message field; path identifiers are URL-encoded.

### Fixed

- `max_retries` values that are not a non-negative integer, and zero, negative
  or non-finite timeouts, now raise `ValueError` at construction instead of
  failing inside the first request (a negative `max_retries` sent no request at
  all and reported a connection error).
- Retries now honour `Retry-After` headers that are decimals or HTTP-dates
  instead of only whole seconds, and wait for the header value when it is
  longer than the exponential backoff.
- Lowercase HTTP methods are normalised, so `request("get", ...)` is retried
  like `GET`.
- `parse_webhook_event` fails closed on an empty secret and on payloads that
  are not JSON objects; signatures in uppercase hex or with surrounding
  whitespace now verify.
- `send_batch` rejects a bare string, an empty list, more than 1,000 entries
  and recipients without a `phone` key instead of sending them to the API.

## [1.0.0] - 2026-01-01

### Added

- First public release.
- Client covering messaging, inbox, opt-outs, credits, accounts, users, access,
  API keys, numbers, webhooks and reporting.
- Typed exceptions, timeouts, and automatic retries for idempotent requests.
- HMAC-SHA256 webhook signature verification helpers.
