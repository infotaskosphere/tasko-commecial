"""Let server code call the app's own API as one person, without creating a sign-in token.

Used by WorkBox: a note on the person's own WhatsApp is turned into the same API call the web app would make, so
licences and permissions are checked as usual. Only code running inside this process can set the actor (it lives in a
context variable of one internal call); nothing a request sends can. get_current_user still refuses a deactivated
person, and no token exists that could be copied or would outlive the call.
"""
import contextvars

_actor: contextvars.ContextVar[str] = contextvars.ContextVar("onenexa_internal_actor", default="")


def acting_user() -> str:
    return _actor.get()


def act_as(user_id: str) -> None:
    """Call only inside a fresh context (asyncio.create_task(..., context=contextvars.Context()))."""
    _actor.set(str(user_id))
