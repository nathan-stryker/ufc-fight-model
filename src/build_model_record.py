"""
The model's running record on real, pre-fight picks: web/model_record.json.

Every graded card the site has shown (web/last_results_data.json, one card
at a time) is kept here, so the home page can show a season record instead
of only last week's card, and saved user picks can settle against any past
card, not just the latest one.

Each bout keeps the model's pick as it was frozen before the fight
(modelPick in last_results_data.json, carried from the pre-fight
last_card.csv snapshot) and the real result.

Pre-fight pick snapshots started with UFC Fight Night 283 (2026-08-01).
FN 282's picks were computed after the fight, so the record starts at
RECORD_START.

  python -m src.build_model_record             merge the current card in
  python -m src.build_model_record --backfill  rebuild from git history
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAST = ROOT / "web" / "last_results_data.json"
OUT = ROOT / "web" / "model_record.json"
RECORD_START = "2026-08-01"


def card_entry(d):
    bouts = []
    for b in d.get("bouts") or []:
        mp = b.get("modelPick") or {}
        bouts.append({"a": b["nameA"], "b": b["nameB"], "pick": mp.get("side"), "outcome": b.get("outcome"),
                      "method": b.get("method"), "round": b.get("round")})
    return {"event": d["eventName"], "date": d["eventDate"], "bouts": bouts}


def load():
    if OUT.exists():
        return json.loads(OUT.read_text(encoding="utf-8"))
    return {"since": RECORD_START, "cards": []}


def merge(rec, d):
    """Insert or replace the card for this event date (a card can be
    re-graded later in the week, e.g. a late result added)."""
    if not d or not d.get("eventDate") or d["eventDate"] < RECORD_START:
        return False
    e = card_entry(d)
    if not any(x["pick"] for x in e["bouts"]):
        return False
    rec["cards"] = [c for c in rec["cards"] if c["date"] != e["date"]] + [e]
    rec["cards"].sort(key=lambda c: c["date"])
    return True


def totals(rec):
    hits = misses = 0
    for c in rec["cards"]:
        for b in c["bouts"]:
            if b["pick"] in ("a", "b") and b["outcome"] in ("a", "b"):
                hits += b["pick"] == b["outcome"]
                misses += b["pick"] != b["outcome"]
    return hits, misses


def backfill():
    rec = {"since": RECORD_START, "cards": []}
    hashes = subprocess.run(["git", "log", "--reverse", "--format=%H", "--", "web/last_results_data.json"],
                            cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    for h in hashes:  # oldest first, so a later version of the same card wins
        raw = subprocess.run(["git", "show", f"{h}:web/last_results_data.json"], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8").stdout
        try:
            merge(rec, json.loads(raw))
        except (json.JSONDecodeError, TypeError, KeyError):
            continue
    return rec


def main():
    rec = backfill() if "--backfill" in sys.argv else load()
    if LAST.exists():
        merge(rec, json.loads(LAST.read_text(encoding="utf-8")))
    OUT.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    h, m = totals(rec)
    print(f"model record: {h}-{m} ({h / max(h + m, 1):.1%}) over {len(rec['cards'])} cards since {rec['since']}")


if __name__ == "__main__":
    main()
