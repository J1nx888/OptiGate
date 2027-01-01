"""common/dns_wire.py: a question as a query packet, and the code and records of its answer. No network."""
from __future__ import annotations

import re
import socket
import struct

import pytest

from dns_wire import TYPE_A, TYPE_TXT, WireAnswer, WireName, WireQuestion

QUERY_ID = 7


def _response(query_id, answers, rcode=0, flags=0x8180):
    """A response to "www.example.com" with these (type, data) answers, each pointing back at the question's name."""
    message = struct.pack("!HHHHHH", query_id, flags | rcode, 1, len(answers), 0, 0)
    message += WireName.encode("www.example.com") + struct.pack("!HH", TYPE_A, 1)
    for rtype, data in answers:
        message += b"\xc0\x0c" + struct.pack("!HHIH", rtype, 1, 0, len(data)) + data
    return message


def test_a_name_is_length_prefixed_labels_and_a_zero_byte():
    assert WireName.encode("www.example.com") == b"\x03www\x07example\x03com\x00"
    assert re.fullmatch(rb".+\x00", WireName.encode("xn--bcher-kva.example"))
    for bad in ("", "a" * 64 + ".example", "bad..example"):
        with pytest.raises(ValueError):
            WireName.encode(bad)


def test_a_question_is_a_query_packet_that_asks_for_recursion():
    question = WireQuestion("a.example", TYPE_TXT, query_id=0x1234)

    assert question.query_id == 0x1234
    assert question.packet == (
        b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + b"\x01a\x07example\x00" + b"\x00\x10\x00\x01"
    )


def test_a_question_without_an_id_gets_a_random_one():
    ids = {WireQuestion("a.example", TYPE_A).query_id for _ in range(20)}

    assert len(ids) > 1


def test_an_answer_gives_its_code_its_addresses_and_its_txt_strings():
    txt = b"\x03v=1" + b"\x0dkind=nxdomain"
    not_an_address = socket.inet_pton(socket.AF_INET6, "2001:db8::1")
    message = _response(
        QUERY_ID,
        [(TYPE_TXT, txt), (TYPE_A, socket.inet_aton("192.0.2.1")), (TYPE_A, not_an_address), (TYPE_TXT, b"")],
    )

    answer = WireQuestion("www.example.com", TYPE_TXT, query_id=QUERY_ID).answer(message)

    assert answer.rcode == 0
    assert answer.addresses() == {"192.0.2.1"}
    assert answer.texts() == [[b"v=1", b"kind=nxdomain"], []]
    assert WireAnswer.parse(_response(QUERY_ID, [], rcode=3), QUERY_ID).rcode == 3


@pytest.mark.parametrize("message", [
    _response(QUERY_ID + 1, []),                 # another query's
    _response(QUERY_ID, [], flags=0x0100),       # a query, not a response
    b"\x00\x07",                                 # no header
])
def test_a_message_that_isnt_a_response_to_the_query_is_none(message):
    assert WireAnswer.parse(message, QUERY_ID) is None


@pytest.mark.parametrize("message", [
    _response(QUERY_ID, [(TYPE_A, socket.inet_aton("192.0.2.1"))])[:-2],   # inside a record
    _response(QUERY_ID, [(TYPE_TXT, b"\x09short")]),                      # inside a character-string
])
def test_a_message_cut_short_raises(message):
    with pytest.raises(IndexError):
        WireAnswer.parse(message, QUERY_ID).texts()
