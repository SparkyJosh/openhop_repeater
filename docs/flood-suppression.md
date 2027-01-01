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

## Phase 1 results (2026-12-04 to 2026-12-22, complete)

| | OFF days | ON days | Change |
|---|---|---|---|
| Floods received per hour | 1,677 | 1,670 | same |
| Floods retransmitted per hour | 382 (22.8%) | 279 (16.7%) | **-27%** |
| Transmit airtime | 120 s/h | 90 s/h | **-25%** (about 30 s per hour) |

- Every ON period was below every OFF period (6 ON / 5 OFF periods to 12-15, rank test p ≈ 0.004).
- About 28-30% of relayable floods were skipped, at the same rate for every packet type and hop count.
- No added latency: the check runs inside the normal transmit delay (median 1.2 s, 90% under 2.7 s).
- On full ON days about 2,000-2,500 floods a day were skipped. By type (two ON days): GRP_TXT 1561, REQ 745,
  TXT_MSG 662, PATH 394, ADVERT 340, ANON_REQ 303, ACK 147, RESPONSE 130, GRP_DATA 61.
- **Same result on new hardware.** After the move to a Station G3 KISS modem and a new roof antenna, the first full
  ON day (12-21) skipped 2,506 of 8,511 relayable floods (29%), against 28% on the old radio. More floods were
  skipped only because the new antenna hears about 15% more traffic. The skip rate stayed between 25% and 36% for
  every type.

### The cost: what the dependent receiver got

The second receiver logs every packet it decodes with its hash and path, so each flood the repeater heard can be
checked: did the receiver get it, and from whom?

| ON day | Floods the repeater heard | Receiver got the **forwarded** ones | Floods **skipped** | Receiver got the **skipped** ones |
|---|---|---|---|---|
| 12-15 (old radio) | 7,246 | 100% | 1,996 | 0.8% |
| 12-17 (old radio, transmit fault*) | 8,354 | - | 2,301 | 0.1% |
| 12-21 (Station G3, roof antenna) | 8,321 | 99.6% | 2,434 | **0.1% (3 packets)** |

\*12-17: the decisions are valid, but the repeater's transmitter was failing, so the forwarded column is not shown.
On OFF days the receiver got 96-100% of everything the repeater forwarded, in every hour it was logging.

So when this repeater skips a flood, a radio that can only hear this repeater does not get it, even though 2+ other
strong repeaters carried it: those repeaters are heard on the roof, not down where the dependent radio is. On 12-21
that was 2,431 floods the receiver never saw, including 914 channel messages (GRP_TXT), 547 GRP_DATA, 163 adverts,
163 PATH and 14 ACKs. **Phase 1 saves real airtime, but it costs a dependent local radio about 29% of the day's
floods.** That cost is what phase 2 is designed to remove.

Of the 12-21 skips, 72% (1,808) were channel and housekeeping types that phase 2 always forwards. So phase 2 can
keep at most about 28% of phase 1's saving; the earlier simulation (40%) was made when GRP_DATA traffic was lower.

## Phase 2: "protect the locals" (2026-12-22 to 2027-01-04)

Phase 2 keeps the airtime saving where it is cheap and removes it where a local radio may depend on this repeater:

- **Always forward** channel and network-housekeeping packets: `GRP_TXT, GRP_DATA, ADVERT, ACK, PATH`
  (`protect_types`), and only consider skipping **addressed** packets (`addressed_only: true`).
- **Never skip** an addressed packet whose destination has been heard **directly** by this repeater in the last
  24 h (`protect_local_dst_hours: 24`). A radio this repeater can hear directly may need it to receive messages.
- Everything else as phase 1 (2 strong relays at 5 dB or better; first hop protected).

Measured on the 12-21 ON day, at most **28% of the skips** would remain (an earlier simulation said 40%), and the
channel-traffic loss for a dependent radio becomes **zero by design**. Installed 2026-12-22; the first phase-2 ON
day is 2026-12-23 (UTC).

**What phase 2 should show:**
1. **Delivery:** does the dependent receiver still get everything on ON days (channel messages, adverts, ACKs, and
   messages addressed to radios near the repeater)? Expected: the same as OFF days.
2. **Airtime:** how much saving is left once local radios are protected? Expected: at most about 28% of phase 1's.
3. **The "local radio" rule:** how many addressed floods are forwarded because their destination is local
   (`why=local-dst`), and does the 1-2 byte destination ID cause mistakes? A collision makes it forward more, never less.
4. **Whether it is worth it:** if the remaining saving is small, region scopes (which stop floods leaving an area
   at all) are likely the better tool for flat, dense meshes, and suppression should stay off.

The same daily ON/OFF switch continues to 2027-01-04.

### Phase 2 results so far (5 ON days, updated 2027-01-01)

**The test is still running** (to 2027-01-04). These are interim numbers through the 12-31 (UTC) day; the final
results, airtime in seconds per hour and the local-radio rule check follow after the last day.

Same method as phase 1: every flood the repeater heard first-hand is matched by packet hash against the second
(dependent) receiver's log.

| Day (UTC) | Mode | Floods heard | Forwarded (receiver got) | **Skipped** | Receiver got the skipped ones | **Receiver missed** |
|---|---|---|---|---|---|---|
| 12-21 | phase 1 ON | 8,321 | 5,871 (99.6%) | 2,434 (29.3%) | 0.1% | **29.2%** |
| 12-22 | OFF | 7,237 | 7,218 (99.5%) | 0 | - | 0 |
| 12-23 | **phase 2 ON** | 8,082 | 7,369 (99.4%) | 698 (8.6%) | 0.4% | **8.6%** |
| 12-24 | OFF | 5,242 | 5,226 (99.7%) | 0 | - | 0 |
| 12-25 | **phase 2 ON*** | 5,412 | 4,812 (99.5%) | 592 (10.9%) | 3.5% | **10.6%** |
| 12-26 | OFF | 6,632 | 6,612 (99.5%) | 0 | - | 0 |
| 12-27 | **phase 2 ON** | 7,016 | 6,293 (99.5%) | 706 (10.1%) | 3.5% | **9.7%** |
| 12-28 | OFF | 7,635 | 7,623 (99.6%) | 0 | - | 0 |
| 12-29 | **phase 2 ON** | 7,277 | 6,383 (99.7%) | 882 (12.1%) | 2.2% | **11.9%** |
| 12-30 | OFF | 7,638 | 7,627 (99.6%) | 0 | - | 0 |
| 12-31 | **phase 2 ON** | 6,840 | 6,039 (99.6%) | 790 (11.5%) | 16.1%† | **9.7%** |

\*12-25: the repeater's radio (a KISS modem) froze for 8.4 h, so only 15.3 h are on air. 12-22 and 12-24 also lost
part of the day to the same fault. The match only counts floods the repeater actually heard, so off-air hours drop
out of both modes instead of counting as misses. 12-27, 12-29 and 12-31 lost 5-15 minutes each (a short modem freeze and
a power-supply move); since 12-29 a smart plug lets the modem be power-cycled automatically, so a freeze now costs
minutes instead of hours.

†12-31: from 12-29 one of the receiver's two radios started hearing one more distant repeater, weakly.
Almost all of the skipped floods it got another way came through that repeater, so the higher figure is a change
at the receiver, not a change in how the repeater behaved.

What was skipped (floods the repeater heard first-hand, receiver window):

| Type | 12-23 | 12-25 | 12-27 | 12-29 | 12-31 |
|---|---|---|---|---|---|
| TXT_MSG (private message) | 338 | 253 | 266 | 360 | 357 |
| REQ | 236 | 220 | 289 | 284 | 296 |
| ANON_REQ | 59 | 76 | 70 | 176 | 87 |
| RESPONSE | 65 | 43 | 81 | 62 | 50 |
| Channel, advert, ACK, PATH, GRP_DATA | 0 | 0 | 0 | 0 | 0 |

**Answers to the phase 2 questions so far:**

1. **Delivery: yes for everything phase 2 protects.** No channel message, advert, ACK, PATH or GRP_DATA packet was
   skipped on any of the 5 ON days, and the receiver got 99.4-99.7% of what the repeater forwarded (OFF days:
   99.5-99.7%). **What a dependent radio still loses is 9-12% of the day's floods, all of them private messages and
   requests addressed to radios further away.** Those skipped floods almost never reached the receiver some other
   way (0.4-3.5%; 16% on 12-31, see the note above), so "two other strong repeaters carried it" does not mean it reached this area.
2. **Airtime: about 12-13% fewer transmissions.** Counting on-air hours only, the repeater relayed 88-92% of the
   packets it heard on OFF days (12-24, 12-26, 12-28, 12-30) and 78-79% on ON days (12-25, 12-27, 12-29).
   Phase 1 saved 27%. Skips are 29-44% of phase 1's rate, above the "at most 28%" estimate made from one
   day's traffic mix. An airtime (seconds per hour) figure will follow at the end.
3. **The local-radio rule:** on 12-23, 47 addressed floods were forwarded because their destination is a radio the
   repeater hears directly. Whether the short (1-2 byte) destination IDs cause extra forwards will be checked at the end.
4. **Worth it?** Not decided yet. Phase 2 removes the channel-traffic cost completely, but keeps under half of
   phase 1's saving. Much of the addressed flood traffic here comes from a few automated senders (the same
   request repeated every few minutes), so a narrower rule aimed at repeated automated requests may keep most of the saving with
   less private-message loss. That is a possible phase 3, not tested yet.

Daily counts: [flood-suppression-daily.csv](flood-suppression-daily.csv) (counts only).
Raw logs are not published: they contain other people's node IDs, message paths and locations.
