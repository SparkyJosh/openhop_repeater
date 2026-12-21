# Flood suppression: field test notes

Optional, **off by default**. When enabled, the repeater listens during its normal transmit delay. If it hears
enough *other* strong repeaters relay the same flood packet, it skips its own retransmission, because the area
around it has already been covered. Nothing changes for direct (routed) packets.

This is a field experiment on one repeater, not a finished feature. The same idea is being discussed upstream in
MeshCore (meshcore-dev/MeshCore PR #3019, redundancy-aware flood suppression); these notes add measurements from a
real network.

## Settings (`repeater.flood_suppression` in config.yaml)

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Master switch. |
| `min_copies` | `2` | Skip only after hearing at least this many other repeaters relay the packet. |
| `min_snr_db` | `5.0` | A heard relay only counts if it arrived at this SNR or better ("strong" relays). |
| `protect_first_hop` | `true` | Always forward packets heard directly from their sender (0 hops). |
| `protect_types` | `[]` | Payload types that are always forwarded, e.g. `[GRP_TXT, ADVERT, ACK, PATH, GRP_DATA]`. |
| `addressed_only` | `false` | Only consider skipping addressed packets (TXT_MSG, REQ, RESPONSE, ANON_REQ, PATH). |
| `protect_local_dst_hours` | `0` | Never skip an addressed packet whose destination was heard **directly** (0-hop flood) within this many hours. `0` = off. |

Log lines: `Flood checked`, `Flood suppressed`, and `Flood protected, forwarding: [type=… why=type|not-addressed|local-dst …]`,
each with the packet hash so skipped packets can be matched against other receivers.

## The test

- One rooftop repeater in a large, flat valley, where most floods are heard by many repeaters (64% of the floods it
  checked had already travelled 7+ hops).
- **A/B by day:** the setting switches automatically every day (ON one day, OFF the next), so both modes see the
  same mix of weekdays, weather, and traffic.
- **A second receiver** sits near the repeater and hears the mesh almost only *through* this repeater. It stands in
  for a handheld companion that depends on this one repeater, which is the main concern with flood suppression.
  Its log is matched to the repeater's log by packet hash.
- Hardware changed during the test (a faulty radio HAT, then a move to a Station G3 KISS modem and a new roof
  antenna). Days with a known transmit fault or a weak indoor antenna are excluded from the on-air results and
  listed as such. Settings for phase 1: `min_copies 2`, `min_snr_db 5.0`, `protect_first_hop true`.

## Phase 1 results (2026-12-04 to 2026-12-21)

| | OFF days | ON days | Change |
|---|---|---|---|
| Floods received per hour | 1,677 | 1,670 | same |
| Floods retransmitted per hour | 382 (22.8%) | 279 (16.7%) | **-27%** |
| Transmit airtime | 120 s/h | 90 s/h | **-25%** (about 30 s per hour) |

- Every ON period was below every OFF period (6 ON / 5 OFF periods, rank test p ≈ 0.004).
- About 30% of checked floods were skipped, at the same rate for every packet type and hop count.
- No added latency: the check runs inside the normal transmit delay (median 1.2 s, 90% under 2.7 s).
- On full ON days about 2,000-2,300 floods a day were skipped. By type: GRP_TXT 1561, REQ 745, TXT_MSG 662,
  PATH 394, ADVERT 340, ANON_REQ 303, ACK 147, RESPONSE 130, GRP_DATA 61 (two ON days).

**The cost, measured:** the dependent receiver got **0.1-0.8%** of the floods the repeater skipped. In other words,
when this repeater skips a flood, a radio that can only hear this repeater does not get it, even though 2+ other
strong repeaters carried it. Those other repeaters are heard on the roof, not by the radio that depends on it.
On OFF days the same receiver got 100% of what the repeater forwarded. So phase 1 saves real airtime, but it costs a
dependent local radio about a quarter of the day's floods, including channel messages.

## Phase 2: "protect the locals" (2026-12-22 to 2027-01-04)

Phase 2 keeps the airtime saving where it is cheap and removes it where a local radio may depend on this repeater:

- **Always forward** channel and network-housekeeping packets: `GRP_TXT, GRP_DATA, ADVERT, ACK, PATH`
  (`protect_types`), and only consider skipping **addressed** packets (`addressed_only: true`).
- **Never skip** an addressed packet whose destination has been heard **directly** by this repeater in the last
  24 h (`protect_local_dst_hours: 24`). A radio this repeater can hear directly may need it to receive messages.
- Everything else as phase 1 (2 strong relays at 5 dB or better; first hop protected).

Simulated on the phase-1 ON days, this keeps about **40% of the skips** (about 12 s of transmit time per hour
instead of 30), and the channel-traffic loss for a dependent radio becomes **zero by design**.

**What phase 2 should show:**
1. **Delivery:** does the dependent receiver still get everything on ON days (channel messages, adverts, ACKs, and
   messages addressed to radios near the repeater)? Expected: the same as OFF days.
2. **Airtime:** how much saving is left once local radios are protected? Expected: about 40% of phase 1's.
3. **The "local radio" rule:** how many addressed floods are forwarded because their destination is local
   (`why=local-dst`), and does the 1-2 byte destination ID cause mistakes? A collision makes it forward more, never less.
4. **Whether it is worth it:** if the remaining saving is small, region scopes (which stop floods leaving an area
   at all) are likely the better tool for flat, dense meshes, and suppression should stay off.

The same daily ON/OFF switch continues to 2027-01-04. A summary of the results will be added here afterwards.
Raw logs are not published: they contain other people's node IDs and locations.
