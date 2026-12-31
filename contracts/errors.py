"""Shared domain errors for Argus."""

from __future__ import annotations


class ArgusError(Exception):
    """Base error for all Argus failures."""

    code: str = "ARGUS_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.message = message


class ContractValidationError(ArgusError):
    code = "CONTRACT_VALIDATION_ERROR"


class AuthError(ArgusError):
    code = "AUTH_ERROR"


class RateLimitError(ArgusError):
    code = "RATE_LIMIT_ERROR"

    def __init__(self, message: str, *, retry_after_seconds: float = 1.0) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class PayloadTooLargeError(ArgusError):
    code = "PAYLOAD_TOO_LARGE"


class PathTraversalError(ArgusError):
    code = "PATH_TRAVERSAL_ERROR"


class BusError(ArgusError):
    code = "BUS_ERROR"


class ProviderError(ArgusError):
    code = "PROVIDER_ERROR"


class BudgetExceededError(ArgusError):
    code = "BUDGET_EXCEEDED"


class EmbeddingMismatchError(ArgusError):
    code = "EMBEDDING_MISMATCH"


class TamperDetectedError(ArgusError):
    code = "TAMPER_DETECTED"

    def __init__(self, message: str, *, broken_index: int) -> None:
        super().__init__(message)
        self.broken_index = broken_index


class ScannerError(ArgusError):
    code = "SCANNER_ERROR"
