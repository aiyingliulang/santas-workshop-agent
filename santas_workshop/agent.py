"""Santa's Workshop Agent — an agent whose memory is an Archil disk.

The agent itself is stateless. Each "station" (intake, plan, cards, recall)
is ONE serverless tool call: `disk.exec()` boots a fresh Firecracker
microVM with the disk mounted, runs the station, and shuts down. Files the
station writes are durable before the call returns, so the next station —
in a different microVM, minutes or days later — picks up exactly where the
last one left off. No sandbox stays running, nothing bills while idle.

Usage:
    export ARCHIL_API_KEY=...            # from console.archil.com
    python -m santas_workshop.agent demo examples/wishlist.json
    python -m santas_workshop.agent recall --disk dsk-...
    python -m santas_workshop.agent cleanup --disk dsk-...   # delete disk

Offline development / tests (no Archil account needed):
    python -m santas_workshop.agent demo examples/wishlist.json --local ./workshop
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys

from . import stations

MOUNT = "/mnt/archil"
# The station code shipped into each microVM. It is the very same module the
# tests import, base64-wrapped so the exec payload needs no quoting games.
_STATION_SRC = base64.b64encode(
    open(os.path.join(os.path.dirname(__file__), "stations.py"), "rb").read()
).decode()


def _station_command(fn: str, payload: dict | None) -> str:
    arg = base64.b64encode(json.dumps(payload or {}).encode()).decode()
    return (
        "python3 - <<'PYEOF'\n"
        "import base64, json, sys, types\n"
        f"src = base64.b64decode('{_STATION_SRC}').decode()\n"
        "mod = types.ModuleType('stations'); exec(src, mod.__dict__)\n"
        f"payload = json.loads(base64.b64decode('{arg}'))\n"
        f"fn = getattr(mod, '{fn}')\n"
        f"result = fn('{MOUNT}', payload) if payload else fn('{MOUNT}')\n"
        "print(json.dumps(result, ensure_ascii=False))\n"
        "PYEOF"
    )


class ArchilWorkshop:
    """Drives the stations through Archil serverless tool calls."""

    def __init__(self, disk_id: str | None = None, region: str | None = None):
        import archil  # pip install archil

        self._archil = archil
        if region:
            archil.configure(region=region)
        self.disk = archil.get_disk(disk_id) if disk_id else None
        self.calls = 0

    def create_disk(self, name: str = "santas-workshop") -> str:
        result = self._archil.create_disk(name=name)
        self.disk = self._archil.get_disk(result.disk.id)
        return result.disk.id

    def run_station(self, fn: str, payload: dict | None = None) -> dict:
        if self.disk is None:
            raise RuntimeError("create or pass a disk first")
        res = self.disk.exec(_station_command(fn, payload))
        self.calls += 1
        if res.exit_code != 0:
            raise RuntimeError(f"station {fn} failed: {res.stderr[-500:]}")
        return json.loads(res.stdout.strip().splitlines()[-1])

    def fetch(self, rel: str) -> bytes:
        """Read a file the agent produced, via the S3-compatible API."""
        data = self.disk.get_object(rel)
        return data if isinstance(data, bytes) else data.data

    def cleanup(self) -> None:
        """Delete the disk so storage billing stops completely."""
        self.disk.delete()


class LocalWorkshop:
    """Same stations, plain directory — for tests and offline demos."""

    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)
        self.calls = 0

    def run_station(self, fn: str, payload: dict | None = None) -> dict:
        self.calls += 1
        func = getattr(stations, fn)
        return func(self.root, payload) if payload else func(self.root)

    def fetch(self, rel: str) -> bytes:
        with open(os.path.join(self.root, rel), "rb") as fh:
            return fh.read()


def demo(workshop, wishlist: dict, out_dir: str = ".") -> dict:
    """The full holiday run: four stations, four fresh microVMs."""
    print("🎅 Station 1/4 intake  — storing wishlist on the disk")
    print("  ", workshop.run_station("intake", wishlist))
    print("🧮 Station 2/4 plan    — optimal gifts within budget (exact DP)")
    plan = workshop.run_station("plan")
    for pick in plan["picks"]:
        print(f"   {pick['name']}: {pick['gift']} "
              f"(${pick['price']:.2f}, delight {pick['delight']})")
    print(f"   total ${plan['total']:.2f} / ${plan['budget']}, "
          f"delight {plan['delight']}")
    print("💌 Station 3/4 cards   — gift cards + dashboard")
    print("  ", workshop.run_station("cards"))
    print("🧠 Station 4/4 recall  — a new VM remembers everyone")
    print("  ", workshop.run_station("recall"))
    dash = os.path.join(out_dir, "dashboard.html")
    with open(dash, "wb") as fh:
        fh.write(workshop.fetch("out/dashboard.html"))
    print(f"🎄 Dashboard saved to {dash} "
          f"({workshop.calls} serverless tool calls, no VM left running)")
    return plan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_demo = sub.add_parser("demo", help="run all four stations")
    p_demo.add_argument("wishlist")
    p_demo.add_argument("--disk", help="reuse an existing disk id")
    p_demo.add_argument("--local", help="offline mode: use this directory")
    p_demo.add_argument("--keep", action="store_true",
                        help="keep the disk afterwards (default: delete it)")
    for name in ("recall", "cleanup"):
        p = sub.add_parser(name)
        p.add_argument("--disk", required=True)
    p_add = sub.add_parser("add-person", help="add a late RSVP to a kept disk")
    p_add.add_argument("--disk", required=True)
    p_add.add_argument("person", help="JSON file with one person object")
    args = parser.parse_args(argv)

    if args.cmd == "demo":
        with open(args.wishlist, encoding="utf-8") as fh:
            wishlist = json.load(fh)
        if args.local:
            demo(LocalWorkshop(args.local), wishlist)
            return 0
        if not os.environ.get("ARCHIL_API_KEY"):
            print("Set ARCHIL_API_KEY (console.archil.com) or use --local.",
                  file=sys.stderr)
            return 2
        workshop = ArchilWorkshop(args.disk,
                                  region=os.environ.get("ARCHIL_REGION"))
        disk_id = args.disk or workshop.create_disk()
        print(f"💾 Archil disk: {disk_id}")
        try:
            demo(workshop, wishlist)
        finally:
            if args.keep or args.disk:
                print(f"Disk kept: {disk_id} (delete with: cleanup --disk "
                      f"{disk_id})")
            else:
                workshop.cleanup()
                print("🧹 Disk deleted — storage billing stopped.")
        return 0

    workshop = ArchilWorkshop(args.disk,
                              region=os.environ.get("ARCHIL_REGION"))
    if args.cmd == "add-person":
        with open(args.person, encoding="utf-8") as fh:
            person = json.load(fh)
        print(json.dumps(workshop.run_station("add_person", person),
                         ensure_ascii=False, indent=2))
        print(json.dumps(workshop.run_station("plan"),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "recall":
        print(json.dumps(workshop.run_station("recall"),
                         ensure_ascii=False, indent=2))
    else:
        workshop.cleanup()
        print(f"🧹 Disk {args.disk} deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
