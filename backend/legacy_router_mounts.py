"""Legacy router compatibility mounts kept outside backend.server.

This module contains the unchanged compatibility mount behavior extracted from
backend.server so the server remains a thin composition layer.
"""
from fastapi import APIRouter


def already_plugged_in(app, router, prefix):
    """Whether this router already answers under this prefix, on its own or inside another group. A second copy is
    never reached (the first one answers), but every request would still have to be checked against it."""
    def inside(routes, before):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is None:
                continue
            here = before + (getattr(getattr(route, "include_context", None), "prefix", "") or "")
            if (inner is router and here == prefix) or inside(inner.routes, here):
                return True
        return False

    return inside(app.routes, "")


def include_once(app, routers, prefix):
    for router in routers:
        if not already_plugged_in(app, router, prefix):
            app.include_router(router, prefix=prefix)


def include_the_rest(app, api_router):
    """Mount what api_router gained since the early copy made in holiday_trademark_misc. That copy keeps answering its
    addresses; mounting the whole router again would list every one of them a second time."""
    answering = {id(route) for route in getattr(app.state, "early_api_routes", [])}
    later = APIRouter()
    later.routes.extend(
        route for route in api_router.routes
        if id(route) not in answering
        and not (getattr(route, "original_router", None) is not None
                 and already_plugged_in(app, route.original_router, route.include_context.prefix)))
    app.include_router(later)


def register_legacy_router_mounts(app, api_routers, root_routers):
    # ─────────────────────────────────────────────────────────────────────────────
    # LEGACY ROUTER COMPATIBILITY MOUNTS
    # Phase 2 extracted the application runtime from server.py, but a number of
    # pre-existing feature routers were only imported here and were no longer
    # attached to the live FastAPI app. Their frontend modules therefore returned
    # 404 even though the endpoint implementations still existed.
    #
    # Keep these mounts explicit and production-safe. The original prefixes and
    # router business logic are preserved exactly. include_in_schema=False avoids
    # duplicating already-present OpenAPI entries where a subsystem has also been
    # reached through the legacy api_router.
    # ─────────────────────────────────────────────────────────────────────────────

    # (backend/invoice_backup_compat.py was removed: its three /api/invoices/*
    # routes were always shadowed by the invoicing router and never served.)

    # Routers that historically lived under the /api parent router.
    for _legacy_router in api_routers:
        if already_plugged_in(app, _legacy_router, "/api"):
            continue
        app.include_router(
            _legacy_router,
            prefix="/api",
            include_in_schema=False,
        )

    # Routers that already carry their own /api/... prefix.
    for _legacy_root_router in root_routers:
        if already_plugged_in(app, _legacy_root_router, ""):
            continue
        app.include_router(
            _legacy_root_router,
            include_in_schema=False,
        )
