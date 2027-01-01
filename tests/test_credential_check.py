"""common/credential_check.py: whether the credentials in use now have
worked, whoever else's were tried before."""
from __future__ import annotations

import sqlite3

import pytest

import db
from credential_check import CredentialCheck

SETTING = "ex_key_check"
KEY, OTHER = "a-long-key", "another-long-key"


class _Refused(Exception):
    pass


class _Full(Exception):
    pass


CHECK = CredentialCheck(SETTING, counts=lambda exc: isinstance(exc, _Refused))


def _send(conn, *credentials, failure=None):
    try:
        with CHECK.request(conn, *credentials):
            if failure is not None:
                raise failure
    except type(failure) if failure else ():
        pass


def _worked(conn, *credentials):
    last = CHECK.last(conn, *credentials)
    return None if last is None else last["worked"]


def test_the_last_request_decides(conn):
    assert CHECK.last(conn, KEY) is None
    _send(conn, KEY, failure=_Refused())
    assert _worked(conn, KEY) is False
    _send(conn, KEY)
    assert _worked(conn, KEY) is True


def test_a_failure_that_says_nothing_about_the_credentials_changes_nothing(conn):
    _send(conn, KEY)
    _send(conn, KEY, failure=_Full())
    assert _worked(conn, KEY) is True


def test_an_answer_counts_only_for_the_credentials_it_was_about(conn):
    _send(conn, KEY, "secret")
    assert _worked(conn, KEY, "secret") is True
    assert _worked(conn, KEY, "other secret") is None and _worked(conn, OTHER, "secret") is None


def test_putting_the_earlier_credentials_back_puts_their_check_back(conn):
    _send(conn, KEY)
    before = CHECK.stored(conn)
    _send(conn, OTHER, failure=_Refused())
    CHECK.restore(conn, before)
    assert _worked(conn, KEY) is True
    CHECK.restore(conn, None)
    assert db.get_setting(conn, SETTING) is None


def test_the_credentials_are_not_stored(conn):
    _send(conn, KEY)
    assert KEY not in db.get_setting(conn, SETTING)


@pytest.mark.parametrize("damaged", ["", "not json", "[]", "{}", '{"of": 1}'])
def test_a_damaged_setting_reads_as_never_used(conn, damaged):
    db.set_setting(conn, SETTING, damaged)
    assert CHECK.last(conn, KEY) is None


def test_a_database_error_does_not_break_the_request(conn, monkeypatch, caplog):
    def locked(*_):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "set_setting", locked)
    _send(conn, KEY)
    assert SETTING in caplog.text
