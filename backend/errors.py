"""Errors returned as the Error schema."""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, reason=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.reason = reason
        self.retry_after = retry_after

    def body(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "reason": self.reason,
            "retry_after": self.retry_after,
        }
