# 🎄 Santa's Workshop Agent

**A holiday gift-planning agent — optimal gifts within budget, a card for
every person, and a memory of everyone you gift — with no server and no
sandbox left running. Its memory is an [Archil](https://archil.com) disk,
and every step it takes is one serverless tool call.**

Built for the Archil Holiday Hackathon (#ArchilHolidayHack).

## The idea

Most agents keep a VM alive just so they don't forget. This one doesn't:

- The agent's whole state — wishlist, gift plan, long-term memory of people,
  gift cards, a printable dashboard — lives as plain files on **one Archil
  disk**.
- Each "workshop station" is a single `disk.exec()` **serverless tool call**:
  Archil boots a fresh Firecracker microVM with the disk mounted, runs the
  station, and shuts the VM down. Writes are durable before the call
  returns.
- So the next station — in a *different* microVM, minutes or days later —
  picks up exactly where the last one left off. Nothing bills while the
  agent is thinking or idle: tool calls are $0.05 per 1,000, and the demo
  below uses four of them.

## The four stations

| Station | What it does | Files on the disk |
|---|---|---|
| 1. `intake` | Validates the wishlist, remembers each person (likes, notes, first seen) | `state/wishlist.json`, `state/memory.json` |
| 2. `plan` | Picks one gift per person maximising total delight within budget — exact DP, provably optimal, not greedy | `state/plan.json` |
| 3. `cards` | Writes a gift card per person + a printable holiday dashboard | `out/cards/*.txt`, `out/dashboard.html` |
| 4. `recall` | A brand-new microVM proves it remembers everyone from earlier sessions | reads `state/memory.json` |

There's also a fifth station, `add_person`, for the relative who RSVPs
late — old memory stays intact, the plan re-optimises around them.

A note on "agent": the stations are deterministic, zero-dependency Python
(exact DP, no LLM in the loop) — this is the *harness* pattern an LLM or
MCP client would drive, with Archil providing the durable memory and the
ephemeral compute. Swap any station's logic for a model call and the
architecture doesn't change.

```
agent.py (your machine) ──disk.exec()──▶ fresh microVM ──▶ station runs
        ▲                                    │  reads/writes
        └──disk.get_object()── dashboard ◀───┴── Archil disk (state/, out/)
```

## Run it on Archil

Requires Python 3.10+.

```bash
git clone https://github.com/aiyingliulang/santas-workshop-agent
cd santas-workshop-agent
pip install archil
export ARCHIL_API_KEY=...        # from console.archil.com
python -m santas_workshop.agent demo examples/wishlist.json
```

That creates a disk, runs the four stations as four serverless tool calls,
downloads `dashboard.html` (saved next to where you ran it) through
Archil's S3-compatible API, and then **deletes the disk** — in a
`try/finally`, even on error — so storage billing stops completely.
With `--keep` the disk (and its small storage charge) stays until you run
`cleanup`. Use `--keep` to
keep the disk and poke at it later:

```bash
python -m santas_workshop.agent demo examples/wishlist.json --keep
python -m santas_workshop.agent recall     --disk dsk-...  # days later, still remembers
python -m santas_workshop.agent add-person --disk dsk-... late-rsvp.json
python -m santas_workshop.agent cleanup --disk dsk-...   # delete when done
```

## Run it offline (no account)

The station logic is pure stdlib Python and runs identically against a
plain directory — that's how the tests work:

```bash
python -m santas_workshop.agent demo examples/wishlist.json --local ./workshop
python -m unittest discover -s tests -v
```

## How it uses Archil

- **Disks** — one disk per agent; all state is files on it
  (`santas_workshop/stations.py` is the code that runs *inside* the
  microVMs).
- **Serverless tool calls** — each station is one `disk.exec()`; the
  station source is shipped in the call payload, so there is nothing to
  pre-install (`santas_workshop/agent.py`).
- **S3-compatible object API** — the finished dashboard is fetched with
  `disk.get_object()` without mounting anything.
- **No persistent sandbox** — deliberately. A sandbox bills per
  vCPU/GiB-hour while it runs; this agent only exists while a tool call
  executes.

## Layout

```
santas_workshop/
  agent.py       # driver: ArchilWorkshop (real) + LocalWorkshop (offline)
  stations.py    # the five stations; runs inside Archil microVMs
examples/
  wishlist.json  # Mom, Dad, Sister, Best friend — $180 budget, spent exactly
tests/
  test_stations.py
```

MIT licensed. Merry hacking! 🎅
