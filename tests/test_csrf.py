"""The form token (app/csrf.py): pages asked at the same time, each answer writing the session's cookie, hold the same."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.csrf import KEY, check_csrf, csrf


def asked(**session):
    return SimpleNamespace(session=session)


def test_two_pages_asked_together_hold_the_same_token_and_write_nothing():
    one, two = asked(sid="s1"), asked(sid="s1")
    assert csrf(one) == csrf(two) and KEY not in one.session
    check_csrf(asked(sid="s1"), csrf(one))


def test_another_session_or_no_token_is_refused():
    for request, token in ((asked(sid="s2"), csrf(asked(sid="s1"))), (asked(sid="s1"), ""), (asked(), ""), (asked(sid="s1"), "é")):
        with pytest.raises(HTTPException):
            check_csrf(request, token)


def test_a_session_open_before_keeps_its_token():
    old = asked(sid="s1", **{KEY: "kept"})
    assert csrf(old) == "kept"
    check_csrf(old, "kept")
    check_csrf(old, csrf(asked(sid="s1")))   # a page read by an answer that did not carry it


def test_without_an_id_the_token_is_kept_in_the_session():
    signed_out = asked()
    token = csrf(signed_out)
    assert signed_out.session[KEY] == token and csrf(signed_out) == token
    check_csrf(signed_out, token)
