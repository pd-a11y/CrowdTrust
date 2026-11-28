"""Errors returned as the Error schema. The service knows no HTTP: it raises a code, and only the
API layer (api/errors.py) maps the code to a status."""


class ServiceError(Exception):
    def __init__(self, code: str, message: str, reason=None, retry_after=None):
        super().__init__(message)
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
