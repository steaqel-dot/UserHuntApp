from typing import Any


class AppError(Exception):
    """Rendered as {"error": {"code", "message", "details"}} by the API."""

    def __init__(self, code: str, message: str = '', status: int = 400, details: Any = None):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status = status
        self.details = details
