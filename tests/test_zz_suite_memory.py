"""Last in the suite on purpose (pytest collects the files in name order): the tests before it must not have kept
their sessions alive. They once did, all of them (FastAPI's cache of dependency functions held each test's
override, tests/conftest.py): 3.5 million objects at the end, garbage-collector pauses of 2 to 3.6 s, and the deep
/health's 2 s probe failing in CI on 21 Dec 2026."""
import gc

from sqlalchemy.ext.asyncio import AsyncSession


def test_the_earlier_tests_sessions_are_gone():
    gc.collect()
    alive = sum(isinstance(o, AsyncSession) for o in gc.get_objects())
    assert alive < 50, f"{alive} sessions of earlier tests are still alive: something keeps them (a cache, a global)"
