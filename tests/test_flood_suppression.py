"""
Flood suppression (repeater.flood_suppression) in RepeaterHandler.

While a relayed flood waits out its TX delay, strong copies repeated by other
relays are counted; with enough of them the forward is skipped. Everything
here runs the real __call__ path concurrently, as PacketRouter does (one task
per received packet), with a mocked dispatcher standing in for the radio.
"""

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from openhop_core.protocol.constants import PAYLOAD_TYPE_ACK

from repeater.engine import DropReason
from tests.test_engine import (
    _inject_from_wire,
    _make_config,
    _make_dispatcher,
    _make_direct_packet,
    _make_flood_packet,
)

LOCAL_HASH = 0xAB
WAIT_S = 0.15  # stand-in TX delay: long enough for the copies below to land in it


def _make_handler(flood_suppression=None, **overrides):
    repeater_cfg = dict(overrides.pop("repeater", {}))
    if flood_suppression is not None:
        repeater_cfg["flood_suppression"] = flood_suppression
    cfg = _make_config(repeater=repeater_cfg, **overrides)
    with (
        patch("repeater.engine.StorageCollector"),
        patch("repeater.engine.RepeaterHandler._start_background_tasks"),
    ):
        from repeater.engine import RepeaterHandler

        h = RepeaterHandler(cfg, _make_dispatcher(), LOCAL_HASH)
    h.airtime_mgr.calculate_airtime = MagicMock(return_value=20.0)
    h.airtime_mgr.can_transmit = MagicMock(return_value=(True, 0.0))
    h.airtime_mgr.record_tx = MagicMock()
    h.airtime_mgr.record_rx = MagicMock()
    return h


ON = {"enabled": True, "min_copies": 2, "min_snr_db": 5.0}

PAYLOAD = b"\x51\x52\x53\x54\x55"


def _copy(last_hops: bytes) -> object:
    """The same flood (same payload, same hash) as relayed along `last_hops`."""
    return _inject_from_wire(_make_flood_packet(payload=PAYLOAD, path=last_hops))


async def _run(handler, first, copies, delay=WAIT_S):
    """Feed `first`, then each (packet, snr) copy part-way through its TX delay."""
    with patch.object(handler, "_calculate_tx_delay", return_value=delay):
        task = asyncio.create_task(handler(first, {"snr": 8.0, "rssi": -80}))
        await asyncio.sleep(delay / 5)
        for pkt, snr in copies:
            await handler(pkt, {"snr": snr, "rssi": -85})
        return await task


@pytest.mark.asyncio
class TestFloodSuppressionOff:
    async def test_default_config_is_off(self):
        h = _make_handler()
        assert h.flood_suppression_enabled is False

    async def test_off_forwards_despite_many_copies(self):
        h = _make_handler()  # no flood_suppression key at all
        sent = await _run(
            h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 12.0), (_copy(b"\x11\x33"), 12.0)]
        )
        assert sent is True
        assert h.dispatcher.send_packet.call_count == 1
        assert h.flood_suppress_checked_count == 0
        assert h.flood_suppressed_count == 0
        assert h.flood_dup_count == 2
        assert h._pending_flood_copies == {}

    async def test_explicit_false_same_as_absent(self):
        h = _make_handler({"enabled": False, "min_copies": 1, "min_snr_db": -20})
        await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 12.0)])
        assert h.dispatcher.send_packet.call_count == 1
        assert h.flood_suppressed_count == 0


@pytest.mark.asyncio
class TestFloodSuppressionOn:
    async def test_two_strong_other_relays_suppress(self):
        h = _make_handler(ON)
        sent = await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 9.0), (_copy(b"\x11\x33"), 6.0)])
        assert sent is False
        assert h.dispatcher.send_packet.call_count == 0
        assert h.flood_suppress_checked_count == 1
        assert h.flood_suppressed_count == 1
        assert h._pending_flood_copies == {}

        record = h.recent_packets[-1]
        assert record["drop_reason"] == DropReason.FLOOD_SUPPRESSED
        assert record["transmitted"] is False
        assert record["tx_delay_ms"] == pytest.approx(WAIT_S * 1000.0)
        # The suppressed packet itself is not a duplicate; the two copies are.
        assert h.flood_dup_count == 2
        assert record.get("is_duplicate") in (False, None)

    async def test_drop_reason_reaches_router_metadata(self):
        h = _make_handler(ON)
        meta = {"snr": 8.0, "rssi": -80}
        with patch.object(h, "_calculate_tx_delay", return_value=WAIT_S):
            task = asyncio.create_task(h(_copy(b"\x11"), meta))
            await asyncio.sleep(WAIT_S / 5)
            await h(_copy(b"\x11\x22"), {"snr": 9.0})
            await h(_copy(b"\x11\x33"), {"snr": 9.0})
            await task
        assert meta["_repeater_drop_reason"] == DropReason.FLOOD_SUPPRESSED
        assert str(meta["_repeater_drop_reason"]) == "Flood suppressed"

    async def test_one_copy_is_not_enough(self):
        h = _make_handler(ON)
        sent = await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 12.0)])
        assert sent is True
        assert h.dispatcher.send_packet.call_count == 1
        assert h.flood_suppress_checked_count == 1
        assert h.flood_suppressed_count == 0

    async def test_weak_copies_do_not_count(self):
        h = _make_handler(ON)
        sent = await _run(
            h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 4.9), (_copy(b"\x11\x33"), -3.0)]
        )
        assert sent is True
        assert h.flood_suppressed_count == 0

    async def test_same_relay_twice_counts_once(self):
        h = _make_handler(ON)
        sent = await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 9.0), (_copy(b"\x44\x22"), 9.0)])
        assert sent is True
        assert h.flood_suppressed_count == 0

    async def test_relay_we_first_heard_does_not_count(self):
        # The first copy came from relay 0x11; hearing 0x11 again adds nothing.
        h = _make_handler(ON)
        sent = await _run(h, _copy(b"\x11"), [(_copy(b"\x11"), 12.0), (_copy(b"\x11\x22"), 12.0)])
        assert sent is True
        assert h.flood_suppressed_count == 0

    async def test_min_copies_one(self):
        h = _make_handler({**ON, "min_copies": 1})
        sent = await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 6.0)])
        assert sent is False
        assert h.flood_suppressed_count == 1

    async def test_first_hop_from_originator_is_protected(self):
        # Empty path: heard straight from the sender (e.g. a handheld).
        h = _make_handler(ON)
        sent = await _run(h, _copy(b""), [(_copy(b"\x22"), 12.0), (_copy(b"\x33"), 12.0)])
        assert sent is True
        assert h.flood_suppress_checked_count == 0
        assert h.flood_suppressed_count == 0

    async def test_first_hop_protection_can_be_disabled(self):
        h = _make_handler({**ON, "protect_first_hop": False})
        sent = await _run(h, _copy(b""), [(_copy(b"\x22"), 12.0), (_copy(b"\x33"), 12.0)])
        assert sent is False
        assert h.flood_suppressed_count == 1

    async def test_direct_routes_never_suppressed(self):
        h = _make_handler({**ON, "min_copies": 1, "min_snr_db": -50})
        pkt = _inject_from_wire(_make_direct_packet(payload=PAYLOAD))
        with patch.object(h, "_calculate_tx_delay", return_value=0.0):
            sent = await h(pkt, {"snr": 8.0, "rssi": -80})
        assert sent is True
        assert h.flood_suppress_checked_count == 0

    async def test_local_transmission_never_suppressed(self):
        h = _make_handler({**ON, "min_copies": 1, "min_snr_db": -50})
        pkt = _make_flood_packet(payload=PAYLOAD, path=b"\x11")
        with patch.object(h, "_calculate_tx_delay", return_value=0.0):
            sent = await h(pkt, {"snr": 8.0, "rssi": -80}, local_transmission=True)
        assert sent is True
        assert h.flood_suppress_checked_count == 0

    async def test_copies_after_send_do_not_matter(self):
        # Copies heard once our repeat has gone out are plain duplicates.
        h = _make_handler(ON)
        with patch.object(h, "_calculate_tx_delay", return_value=0.0):
            sent = await h(_copy(b"\x11"), {"snr": 8.0})
            await h(_copy(b"\x11\x22"), {"snr": 12.0})
            await h(_copy(b"\x11\x33"), {"snr": 12.0})
        assert sent is True
        assert h.dispatcher.send_packet.call_count == 1
        assert h.flood_suppressed_count == 0
        assert h.flood_dup_count == 2

    async def test_tx_delay_recorded_and_send_not_delayed_twice(self):
        h = _make_handler(ON)
        loop = asyncio.get_running_loop()
        start = loop.time()
        await _run(h, _copy(b"\x11"), [])
        elapsed = loop.time() - start
        assert h.dispatcher.send_packet.call_count == 1
        assert elapsed < WAIT_S * 1.8  # waited once, not delay + delay
        assert h.recent_packets[-1]["tx_delay_ms"] == pytest.approx(WAIT_S * 1000.0)

    async def test_independent_floods_tracked_separately(self):
        h = _make_handler(ON)
        other = b"\x61\x62\x63"
        with patch.object(h, "_calculate_tx_delay", return_value=WAIT_S):
            t1 = asyncio.create_task(h(_copy(b"\x11"), {"snr": 8.0}))
            t2 = asyncio.create_task(
                h(_inject_from_wire(_make_flood_packet(payload=other, path=b"\x11")), {"snr": 8.0})
            )
            await asyncio.sleep(WAIT_S / 5)
            await h(_copy(b"\x11\x22"), {"snr": 9.0})
            await h(_copy(b"\x11\x33"), {"snr": 9.0})
            r1, r2 = await t1, await t2
        assert r1 is False  # its copies were heard
        assert r2 is True  # nobody repeated this one
        assert h.flood_suppress_checked_count == 2
        assert h.flood_suppressed_count == 1
        assert h._pending_flood_copies == {}

    async def test_stats_expose_counters(self):
        h = _make_handler(ON)
        await _run(h, _copy(b"\x11"), [(_copy(b"\x11\x22"), 9.0), (_copy(b"\x11\x33"), 9.0)])
        h.get_cached_noise_floor = MagicMock(return_value=None)
        h.get_crc_error_count = MagicMock(return_value=0)
        stats = h.get_stats()
        assert stats["flood_suppress_checked_count"] == 1
        assert stats["flood_suppressed_count"] == 1


class TestFloodSuppressionConfig:
    def test_bad_values_fall_back(self):
        h = _make_handler({"enabled": True, "min_copies": "x", "min_snr_db": None})
        assert h.flood_suppression_enabled is True
        assert h.flood_suppress_min_copies == 2
        assert h.flood_suppress_min_snr_db == 5.0
        assert h.flood_suppress_protect_first_hop is True

    def test_min_copies_floor_is_one(self):
        h = _make_handler({"enabled": True, "min_copies": 0})
        assert h.flood_suppress_min_copies == 1

    def test_non_dict_section_is_off(self):
        h = _make_handler(True)
        assert h.flood_suppression_enabled is False

    def test_reload_toggles_live(self):
        h = _make_handler()
        assert h.flood_suppression_enabled is False
        h.config["repeater"]["flood_suppression"] = {"enabled": True, "min_copies": 3}
        h.reload_runtime_config()
        assert h.flood_suppression_enabled is True
        assert h.flood_suppress_min_copies == 3
        h.config["repeater"]["flood_suppression"] = {"enabled": False}
        h.reload_runtime_config()
        assert h.flood_suppression_enabled is False


@pytest.mark.asyncio
async def test_flood_ack_with_no_copies_forwards():
    # Flood-routed ACKs are ordinary floods here: with no copies heard they go out.
    h = _make_handler(ON)
    ack = _inject_from_wire(
        _make_flood_packet(payload=b"\x01\x02\x03\x04", path=b"\x11", payload_type=PAYLOAD_TYPE_ACK)
    )
    with patch.object(h, "_calculate_tx_delay", return_value=0.0):
        assert await h(ack, {"snr": 8.0}) is True
    assert h.flood_suppress_checked_count == 1
