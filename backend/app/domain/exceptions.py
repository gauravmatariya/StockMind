"""Domain exceptions mapped cleanly to StockMind error codes."""

from __future__ import annotations


class StockMindDomainError(ValueError):
    """Base domain validation error carrying a canonical StockMind error code."""

    code: str = "VALIDATION_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        if code is not None:
            self.code = code
        super().__init__(message)


class CurrencyMismatchError(StockMindDomainError):
    """Raised when incompatible currencies are mixed in a workspace or planning run."""

    code = "CURRENCY_MISMATCH"


class UnitMismatchError(StockMindDomainError):
    """Raised when incompatible measurement units are mixed without valid conversion."""

    code = "UNIT_MISMATCH"
