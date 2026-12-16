"""Flood suppression (repeater.flood_suppression): skip a relayed flood when enough
other strong relays were heard repeating it while this repeater waited out its TX delay.

Fake radio/dispatcher only; copies of the same flood are fed in while the original's
forward is pending, exactly as overheard repeats would arrive.
"""
import asyncio
import logging
from unittest.mock import patch

import pytest
from openhop_core.protocol import Packet
from openhop_core.protocol.constants import (
    PAYLOAD_TYPE_ACK,
    PAYLOAD_TYPE_GRP_TXT,
    PAYLOAD_TYPE_PATH,
    PH_TYPE_SHIFT,
    ROUTE_TYPE_FLOOD,
)

from tests.test_engine import _make_config, _make_dispatcher

WAIT_S = 0.3   # stand-in TX delay: copies arrive inside it


def _flood(path: bytes, payload_type=PAYLOAD_TYPE_GRP_TXT, payload=b"\x10\x20\x30\x40\x50") -> Packet:
    pkt = Packet()
    pkt.header = ROUTE_TYPE_FLOOD | (payload_type << PH_TYPE_SHIFT)
    pkt.payload = bytearray(payload)
    pkt.payload_len = len(payload)
    pkt.path = bytearray(path)
    pkt.path_len = len(path)
    return pkt


def _handler(**fs):
    cfg = _make_config()
    cfg["repeater"]["flood_suppression"] = dict({"enabled": True}, **fs)
    with (
        patch("repeater.engine.StorageCollector"),
        patch("repeater.engine.RepeaterHandler._start_background_tasks"),
    ):
        from repeater.engine import RepeaterHandler
        h = RepeaterHandler(cfg, _make_dispatcher(), 0xAB, local_hash_bytes=bytes([0xAB]))
    h._calculate_tx_delay = lambda packet, snr=0.0: WAIT_S
    return h


async def _run(h, original: Packet, copies, gap=0.05):
    """Hand the original to the repeater, then the overheard copies while it waits."""
    task = asyncio.create_task(h(original, {"snr": 9.0, "rssi": -70}))
    await asyncio.sleep(gap)
    for pkt, snr in copies:
        await h(pkt, {"snr": snr, "rssi": -80})
        await asyncio.sleep(0.01)
    await asyncio.wait_for(task, timeout=5)
    await asyncio.sleep(0.05)          # let a scheduled TX run
    return h.dispatcher.send_packet.call_count


@pytest.mark.asyncio
async def test_two_strong_other_relays_suppress_the_forward(caplog):
    h = _handler()
    caplog.set_level(logging.INFO, logger="RepeaterHandler")
    sent = await _run(h, _flood(b"\x11"), [(_flood(b"\x11\x22"), 8.0), (_flood(b"\x11\x33"), 7.5)])
    assert sent == 0
    lines = [r.getMessage() for r in caplog.records if "Flood suppressed" in r.getMessage()]
    assert len(lines) == 1 and "type=GRP_TXT" in lines[0] and "hops=1" in lines[0]
    assert "hash=" in lines[0] and lines[0].split("hash=")[1].rstrip("]") != ""


@pytest.mark.asyncio
async def test_weak_or_single_copies_still_forward(caplog):
    caplog.set_level(logging.INFO, logger="RepeaterHandler")
    weak = await _run(_handler(), _flood(b"\x11"), [(_flood(b"\x11\x22"), 2.0), (_flood(b"\x11\x33"), 1.0)])
    assert weak == 1
    one = await _run(_handler(), _flood(b"\x11"), [(_flood(b"\x11\x22"), 9.0)])
    assert one == 1
    same_relay_twice = await _run(_handler(), _flood(b"\x11"), [(_flood(b"\x11\x22"), 9.0), (_flood(b"\x11\x22"), 9.0)])
    assert same_relay_twice == 1
    checked = [r.getMessage() for r in caplog.records if "Flood checked, forwarding" in r.getMessage()]
    assert len(checked) == 3 and all("hash=" in m for m in checked)


@pytest.mark.asyncio
async def test_disabled_and_first_hop_are_never_held_back():
    off = _handler(); off.flood_suppression_enabled = False
    assert await _run(off, _flood(b"\x11"), [(_flood(b"\x11\x22"), 9.0), (_flood(b"\x11\x33"), 9.0)]) == 1
    first_hop = _handler()                     # empty path: heard straight from its originator
    assert await _run(first_hop, _flood(b""), [(_flood(b"\x22"), 9.0), (_flood(b"\x33"), 9.0)]) == 1


@pytest.mark.asyncio
async def test_protected_types_forward_without_waiting(caplog):
    caplog.set_level(logging.INFO, logger="RepeaterHandler")
    h = _handler(protect_types=["ack", " PATH "])
    assert h.flood_suppress_protect_types == frozenset({"ACK", "PATH"})
    for ptype in (PAYLOAD_TYPE_ACK, PAYLOAD_TYPE_PATH):
        before = h.dispatcher.send_packet.call_count
        sent = await _run(h, _flood(b"\x11", ptype, payload=bytes([ptype, 1, 2, 3, 4])),
                          [(_flood(b"\x11\x22", ptype, payload=bytes([ptype, 1, 2, 3, 4])), 9.0),
                           (_flood(b"\x11\x33", ptype, payload=bytes([ptype, 1, 2, 3, 4])), 9.0)])
        assert sent - before == 1
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("Flood protected, forwarding" in m for m in msgs) == 2
    assert not any("Flood suppressed" in m for m in msgs)
    assert h.flood_suppress_protected_count == 2
    # an unprotected type on the same repeater is still suppressed
    assert await _run(h, _flood(b"\x11"), [(_flood(b"\x11\x22"), 9.0), (_flood(b"\x11\x33"), 9.0)]) == 2


def test_protect_types_config_forms():
    assert _handler().flood_suppress_protect_types == frozenset()
    assert _handler(protect_types="ack,path").flood_suppress_protect_types == frozenset({"ACK", "PATH"})
    assert _handler(protect_types=7).flood_suppress_protect_types == frozenset()
