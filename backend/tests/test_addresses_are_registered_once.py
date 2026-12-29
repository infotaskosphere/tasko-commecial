"""Plugging a group of addresses in twice changes nothing that is answered, but every request pays for it."""
import collections

import pytest

pytest.importorskip("mongomock_motor")

from backend.tests.e2e_env import swapped_database  # noqa: E402

# A few exact addresses are also added one by one on purpose, so that nothing else can take them first.
ALLOWED_TWICE = 40


def test_hardly_any_address_is_registered_twice():
    from fastapi import routing

    def walk(routes):
        for r in routes:
            if isinstance(r, routing._IncludedRouter):
                for c in r.effective_candidates():
                    yield from walk([c])
            elif isinstance(r, routing._EffectiveRouteContext) and isinstance(r.original_route, routing.APIRoute):
                yield r.path, r.methods
            elif isinstance(r, routing.APIRoute):
                yield r.path, r.methods

    with swapped_database("once") as env:
        seen = collections.Counter()
        for path, methods in walk(env[0].router.routes):
            seen.update((method, path) for method in methods if method not in ("HEAD", "OPTIONS"))
        twice = sorted(f"{m} {p}" for (m, p), n in seen.items() if n > 1)
        assert len(seen) > 1500
        assert len(twice) <= ALLOWED_TWICE, (len(twice), twice[:20])
