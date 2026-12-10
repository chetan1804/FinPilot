"""Domain errors. The API layer maps them to HTTP responses; nothing else knows about HTTP."""

from __future__ import annotations


class FinPilotError(Exception):
    code: str = "error"
    status: int = 400

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class NotFoundError(FinPilotError):
    code = "not_found"
    status = 404


class ConflictError(FinPilotError):
    code = "conflict"
    status = 409


class AuthError(FinPilotError):
    code = "unauthorized"
    status = 401


class ForbiddenError(FinPilotError):
    code = "forbidden"
    status = 403


class ValidationFailedError(FinPilotError):
    code = "validation_failed"
    status = 422


class RateLimitedError(FinPilotError):
    code = "rate_limited"
    status = 429
