class AppException(Exception):
    """Base exception for all application-level errors."""

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class NotFoundError(AppException):
    def __init__(self, resource: str, identifier: str):
        super().__init__(f"{resource} '{identifier}' not found", 404)


class UnauthorizedError(AppException):
    def __init__(self, message: str = "Unauthorized"):
        super().__init__(message, 401)


class ForbiddenError(AppException):
    def __init__(self, message: str = "Access forbidden"):
        super().__init__(message, 403)


class PaymentRequiredError(AppException):
    def __init__(self, message: str = "Premium subscription required for this feature"):
        super().__init__(message, 402)


class RiskEscalatedError(AppException):
    """
    Raised when the chat engine detects high-risk content and has already
    triggered the escalation skill. The response is returned normally; this
    exception is used internally to short-circuit normal response flow.
    """

    def __init__(self):
        super().__init__("High-risk content detected. Escalation triggered.", 200)
