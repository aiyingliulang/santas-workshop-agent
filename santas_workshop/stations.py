"""Workshop stations: pure-stdlib logic that runs *inside* Archil.

Each station is executed as one serverless tool call (`disk.exec`) in a fresh
Firecracker microVM with the agent's disk mounted at /mnt/archil. Nothing
stays running between stations; all state lives in files on the disk:

    state/wishlist.json   intake output
    state/plan.json       budget-optimised gift plan
    state/memory.json     long-term memory (people, notes, run log)
    out/dashboard.html    printable holiday dashboard
    out/cards/<name>.txt  one gift card per person

The same functions run locally (``--local``) against a plain directory, which
is how the test-suite exercises them without touching Archil.
"""
from __future__ import annotations

import html
import json
import os
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(root: str, rel: str, default):
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write(root: str, rel: str, data) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _log(root: str, station: str, detail: str) -> dict:
    memory = _read(root, "state/memory.json",
                   {"people": {}, "notes": [], "runs": []})
    memory["runs"].append({"at": _now(), "station": station, "detail": detail})
    _write(root, "state/memory.json", memory)
    return memory


# ---------------------------------------------------------------- stations

def intake(root: str, wishlist: dict) -> dict:
    """Station 1: validate + store the wishlist, remember the people."""
    people = wishlist.get("people") or []
    if not people:
        raise ValueError("wishlist has no people")
    for person in people:
        if not person.get("name") or not person.get("options"):
            raise ValueError(f"person missing name/options: {person!r}")
        for opt in person["options"]:
            if "gift" not in opt or "price" not in opt:
                raise ValueError(f"option missing gift/price: {opt!r}")
            opt.setdefault("delight", 5)
    wishlist.setdefault("budget", 200)
    wishlist.setdefault("currency", "USD")
    _write(root, "state/wishlist.json", wishlist)
    memory = _read(root, "state/memory.json",
                   {"people": {}, "notes": [], "runs": []})
    for person in people:
        memory["people"][person["name"]] = {
            "likes": person.get("likes", []),
            "note": person.get("note", ""),
            "first_seen": memory["people"].get(person["name"], {})
                                     .get("first_seen", _now()),
        }
    _write(root, "state/memory.json", memory)
    _log(root, "intake", f"{len(people)} people, budget {wishlist['budget']}")
    return {"people": [p["name"] for p in people],
            "budget": wishlist["budget"]}


def plan(root: str) -> dict:
    """Station 2: pick one gift per person, max delight within budget.

    Exact DP over people x budget (budgets are small integers), so the plan
    is provably optimal, not a greedy guess.
    """
    wishlist = _read(root, "state/wishlist.json", None)
    if wishlist is None:
        raise RuntimeError("no wishlist on disk - run intake first")
    people, budget = wishlist["people"], int(wishlist["budget"])
    # dp[i][b] = best delight using first i people with spend <= b
    neg = float("-inf")
    dp = [[0] * (budget + 1)]
    for person in people:
        prev, row = dp[-1], [neg] * (budget + 1)
        for b in range(budget + 1):
            for opt in person["options"]:
                price = int(round(opt["price"]))
                if price <= b and prev[b - price] != neg:
                    row[b] = max(row[b], prev[b - price] + opt["delight"])
        dp.append(row)
    if dp[-1][budget] == neg:
        raise RuntimeError("budget too small for one gift per person")
    picks, b = [], budget
    for i in range(len(people), 0, -1):
        for opt in people[i - 1]["options"]:
            price = int(round(opt["price"]))
            if price <= b and dp[i][b] == dp[i - 1][b - price] + opt["delight"]:
                picks.append({"name": people[i - 1]["name"],
                              "gift": opt["gift"], "price": opt["price"],
                              "delight": opt["delight"],
                              "note": people[i - 1].get("note", "")})
                b -= price
                break
    picks.reverse()
    result = {"picks": picks, "budget": budget,
              "total": round(sum(p["price"] for p in picks), 2),
              "delight": sum(p["delight"] for p in picks),
              "currency": wishlist.get("currency", "USD"),
              "planned_at": _now()}
    result["leftover"] = round(budget - result["total"], 2)
    _write(root, "state/plan.json", result)
    _log(root, "plan", f"total {result['total']} delight {result['delight']}")
    return result


def cards(root: str) -> dict:
    """Station 3: gift cards + a printable dashboard, written to out/."""
    plan_data = _read(root, "state/plan.json", None)
    if plan_data is None:
        raise RuntimeError("no plan on disk - run plan first")
    memory = _read(root, "state/memory.json", {"people": {}, "runs": []})
    os.makedirs(os.path.join(root, "out/cards"), exist_ok=True)
    for pick in plan_data["picks"]:
        likes = ", ".join(memory["people"].get(pick["name"], {})
                          .get("likes", [])) or "surprises"
        text = (f"🎁 For {pick['name']}\n"
                f"Gift: {pick['gift']}\n"
                f"Because you love: {likes}\n"
                f"{pick['note']}\n"
                f"— Santa's Workshop Agent\n")
        with open(os.path.join(root, "out/cards", f"{pick['name']}.txt"),
                  "w", encoding="utf-8") as fh:
            fh.write(text)
    rows = "".join(
        f"<tr><td>{html.escape(p['name'])}</td><td>{html.escape(p['gift'])}</td>"
        f"<td>${p['price']:.2f}</td><td>{'★' * int(p['delight'])}</td></tr>"
        for p in plan_data["picks"])
    runs = "".join(f"<li>{r['at']} — <b>{r['station']}</b>: "
                   f"{html.escape(r['detail'])}</li>"
                   for r in memory.get("runs", []))
    page = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Santa's Workshop — Holiday Dashboard</title>
<style>body{{font-family:system-ui;background:#0b2e1f;color:#fdf6e3;
max-width:760px;margin:40px auto;padding:0 20px}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:10px;
border-bottom:1px solid #2e5c46;text-align:left}}
.big{{font-size:2rem}} .card{{background:#123d2a;border-radius:14px;
padding:18px 22px;margin:16px 0}}</style></head><body>
<h1>🎄 Santa's Workshop Agent</h1>
<p>Every station below ran in a <b>fresh Archil microVM</b>; the files on
the agent's Archil disk are the only memory between calls.</p>
<div class="card"><div class="big">${plan_data['total']:.2f} / ${plan_data['budget']}</div>
<p>{len(plan_data['picks'])} gifts · total delight {plan_data['delight']} ·
${plan_data['leftover']:.2f} left for hot chocolate ☕</p>
<table><tr><th>Person</th><th>Gift</th><th>Price</th><th>Delight</th></tr>
{rows}</table></div>
<div class="card"><h2>Workshop log (persisted on the disk)</h2><ul>{runs}</ul></div>
</body></html>"""
    with open(os.path.join(root, "out/dashboard.html"), "w",
              encoding="utf-8") as fh:
        fh.write(page)
    _log(root, "cards", f"{len(plan_data['picks'])} cards + dashboard")
    return {"cards": len(plan_data["picks"]), "dashboard": "out/dashboard.html"}


def recall(root: str) -> dict:
    """Station 4: a brand-new VM proves it remembers earlier sessions."""
    memory = _read(root, "state/memory.json", None)
    if memory is None:
        raise RuntimeError("empty disk - nothing to recall yet")
    summary = {"people_remembered": sorted(memory["people"]),
               "likes": {n: p["likes"] for n, p in memory["people"].items()},
               "runs_so_far": len(memory["runs"]),
               "stations": [r["station"] for r in memory["runs"]]}
    _log(root, "recall", f"{len(summary['people_remembered'])} people")
    return summary


def add_person(root: str, person: dict) -> dict:
    """Station 5: append someone mid-season; old memory stays intact."""
    wishlist = _read(root, "state/wishlist.json", None)
    if wishlist is None:
        raise RuntimeError("no wishlist on disk - run intake first")
    wishlist["people"] = [p for p in wishlist["people"]
                          if p["name"] != person["name"]] + [person]
    intake(root, wishlist)
    _log(root, "add_person", person["name"])
    return {"people": [p["name"] for p in wishlist["people"]]}
