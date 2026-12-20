"""Error codes from SPEC §7."""

from enum import StrEnum


class ErrorCode(StrEnum):
    UNAUTHENTICATED = "UNAUTHENTICATED"  # Missing or unknown identity
    FORBIDDEN = "FORBIDDEN"  # The caller's role can't use this tool
    NOT_FOUND = "NOT_FOUND"  # Doesn't exist, or belongs to another nonprofit
    VALIDATION_ERROR = "VALIDATION_ERROR"  # Bad input
    INVALID_TRANSITION = "INVALID_TRANSITION"  # Not allowed from the current state
    ALREADY_APPROVED = "ALREADY_APPROVED"  # Repeat approval
    ALREADY_PAID = "ALREADY_PAID"  # Repeat payment
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"  # Available is less than the amount
    INTERNAL_ERROR = "INTERNAL_ERROR"  # Unexpected failure; no state changed; details on stderr only


class BridgeError(Exception):
    """A business error returned to the client as {"code": ..., "message": ...}."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code.value, "message": self.message}
