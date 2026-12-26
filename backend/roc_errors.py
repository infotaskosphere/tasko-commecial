"""ROC Sphere: when something breaks while papers are being prepared, say what it was instead of only "try again"."""
import logging

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("roc")
# mistakes in the data: their message is about a value on the screen. Others may name servers, so only the kind is shown.
ABOUT_THE_DATA = (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, AttributeError, ArithmeticError)


def reason(error: Exception) -> str:
    if isinstance(error, KeyError):
        return f"a detail is missing: {str(error)[:120]}"
    if isinstance(error, ABOUT_THE_DATA):
        return f"{type(error).__name__}: {str(error)[:200]}"
    return f"{type(error).__name__} on the server"


class ExplainedRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def explained(request):
            try:
                return await handler(request)
            except (StarletteHTTPException, RequestValidationError):
                raise
            except Exception as error:
                logger.exception("ROC request failed: %s", request.url.path)
                raise HTTPException(500, f"Something went wrong in the app. Reason: {reason(error)}")

        return explained
