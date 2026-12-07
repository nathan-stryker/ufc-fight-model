"""
One-off backfill for an event the UFCStats mirror (github.com/Greco1899/
scrape_ufc_stats) hasn't picked up: pulls each bout's official stats from
UFC.com's own fight feed and writes them in the mirror's exact CSV formats
to data/supplement/.

load_data.py reads data/supplement/ alongside data/raw/, but only for events
the raw mirror doesn't have -- so a weekly re-pull of data/raw/ doesn't wipe
the backfill, and once the mirror catches up its own rows win and the
supplement rows are ignored (no double counting).

First used 2026-12-07 for UFC Fight Night 295 (Adesanya vs. Kopylov): the
mirror stopped updating after 2026-11-22.

Fighter names are written as our fighters.csv spells them (via
last_card.csv's fighter ids), so load_data's name matching resolves them.

Run: python -m src.data.backfill_ufccom <ufc.com event url> [--check]
  --check: compare against data/raw/ instead of writing (for an event the
  mirror DOES have) -- how the conversion was verified.
"""
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
SUPP = ROOT / "data" / "supplement"
PROCESSED = ROOT / "data" / "processed"
FEED = "https://d29dxerjsp82wz.cloudfront.net/api/v3/fight/live/{}.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal MMA-stats research script)"}


def of(l, a):
    return f"{int(l)} of {int(a)}"


def pct(l, a):
    return f"{round(100 * l / a)}%" if a else "---"


def last(n):
    return re.sub(r"[^a-z]", "", n.split()[-1].lower())


def our_names(bouts_ids):
    """{frozenset(last names) -> {ufc last name: our fighters.csv name}} from last_card.csv ids."""
    fighters = pd.read_csv(PROCESSED / "fighters.csv").set_index("fighter_id")["name"]
    out = {}
    for path in (PROCESSED / "last_card.csv", PROCESSED / "upcoming_card.csv"):
        if not path.exists():
            continue
        for r in pd.read_csv(path).itertuples():
            names = [fighters.get(r.fighter_a_id), fighters.get(r.fighter_b_id)]
            if all(isinstance(n, str) for n in names):
                out.setdefault(frozenset(map(last, names)), names)
    return out


def convert(feeds, event_name, event_date, event_url):
    mapping = our_names(None)
    ev, det, res, stats = [], [], [], []
    loc = None
    for f in feeds:
        e = f["Event"]
        loc = loc or ", ".join(x for x in (e["Location"].get("City"), e["Location"].get("State"), e["Location"].get("Country")) if x)
        fs = sorted(f["Fighters"], key=lambda x: x["Corner"] != "Red")  # red corner listed first, like UFCStats
        ufc = [f"{x['Name']['FirstName']} {x['Name']['LastName']}".strip() for x in fs]
        key = frozenset(map(last, ufc))
        ours = mapping.get(key)
        if ours is None:  # last names don't line up (e.g. "Letho-Duclos"): match on either last name
            ours = next((v for k, v in mapping.items() if k & key), None)
        if ours:
            ours = sorted(ours, key=lambda n: 0 if last(n) in map(last, [ufc[0]]) or last(ufc[0]) in last(n) else 1)
        names = ours or ufc
        bout = f"{names[0]} vs. {names[1]}"
        url = FEED.format(f["FightId"])
        r = f["Result"]
        oc = {"Win": "W", "Loss": "L", "Draw": "D", "No Contest": "NC"}
        outcome = "/".join(oc.get((x.get("Outcome") or {}).get("Outcome"), "") for x in fs)
        if r["Method"].startswith("Decision"):
            ids = [x["FighterId"] for x in fs]
            # Each fighter's own score, in bout order. (UFCStats is inconsistent
            # here -- checked on FN 294: fighter order for Topuria vs. Luna, but
            # Hooker shown with 27 in a decision he won. Display-only field.)
            details = "".join(
                f"{j['JudgeFirstName']} {j['JudgeLastName']} "
                f"{next(x['Score'] for x in j['Fighters'] if x['FighterId'] == ids[0])} - "
                f"{next(x['Score'] for x in j['Fighters'] if x['FighterId'] == ids[1])}."
                for j in r.get("FightScores") or [])
        elif r.get("EndingSubmission"):
            details = r["EndingSubmission"]
        else:
            details = " ".join(x for x in (r.get("EndingStrike"), "to" if r.get("EndingTarget") else None,
                                            r.get("EndingTarget"), r.get("EndingPosition")) if x)
        ref = f"{f['Referee']['FirstName']} {f['Referee']['LastName']}" if f.get("Referee") else ""
        res.append({"EVENT": event_name, "BOUT": bout, "OUTCOME": outcome, "WEIGHTCLASS": f"{f['WeightClass']['Description']} Bout",
                    "METHOD": r["Method"], "ROUND": r["EndingRound"], "TIME": r["EndingTime"],
                    "TIME FORMAT": f["RuleSet"]["Description"], "REFEREE": ref, "DETAILS": details, "URL": url})
        det.append({"EVENT": event_name, "BOUT": bout, "URL": url})
        by_id = {s["FighterId"]: s["Rounds"] for s in f["RoundStats"]}
        for x, name in zip(fs, names):
            for rd in by_id.get(x["FighterId"], []):
                g = lambda k: rd.get(k) or 0
                stats.append({
                    "EVENT": event_name, "BOUT": bout, "ROUND": f"Round {rd['RoundNumber']}", "FIGHTER": name,
                    "KD": g("Knockdowns"), "SIG.STR.": of(g("SigStrikesLanded"), g("SigStrikesAttempted")),
                    "SIG.STR. %": pct(g("SigStrikesLanded"), g("SigStrikesAttempted")),
                    "TOTAL STR.": of(g("TotalStrikesLanded"), g("TotalStrikesAttempted")),
                    "TD": of(g("TakedownsLanded"), g("TakedownsAttempted")), "TD %": pct(g("TakedownsLanded"), g("TakedownsAttempted")),
                    "SUB.ATT": g("SubmissionsAttempted"), "REV.": g("Reversals"), "CTRL": rd.get("ControlTime") or "0:00",
                    "HEAD": of(g("SigHeadStrikesLanded"), g("SigHeadStrikesAttempted")),
                    "BODY": of(g("SigBodyStrikesLanded"), g("SigBodyStrikesAttempted")),
                    "LEG": of(g("SigLegStrikesLanded"), g("SigLegStrikesAttempted")),
                    "DISTANCE": of(g("SigDistanceStrikesLanded"), g("SigDistanceStrikesAttempted")),
                    "CLINCH": of(g("SigClinchStrikesLanded"), g("SigClinchStrikesAttempted")),
                    "GROUND": of(g("SigGroundStrikesLanded"), g("SigGroundStrikesAttempted")),
                })
    ev.append({"EVENT": event_name, "URL": event_url, "DATE": event_date, "LOCATION": loc})
    return {"ufc_event_details.csv": pd.DataFrame(ev), "ufc_fight_details.csv": pd.DataFrame(det),
            "ufc_fight_results.csv": pd.DataFrame(res), "ufc_fight_stats.csv": pd.DataFrame(stats)}


def fetch(event_url):
    s = requests.Session()
    html = s.get(event_url, headers=HEADERS, timeout=20).text
    ids = sorted(set(re.findall(r'data-fmid="(\d+)"', html)), key=int)
    feeds = []
    for i in ids:
        time.sleep(1)
        d = s.get(FEED.format(i), headers=HEADERS, timeout=20).json().get("LiveFightDetail")
        if d and d.get("Fighters") and d.get("RoundStats"):
            feeds.append(d)
    # The page also embeds unrelated feeds (a PRIDE 17 fight on FN 295's): keep the event's own.
    names = pd.Series([f["Event"]["Name"] for f in feeds])
    main = names.mode()[0]
    feeds = [f for f in feeds if f["Event"]["Name"] == main]
    assert all(f["Status"] == "Final" and f.get("OfficialStats") for f in feeds), "not every bout is final/official yet"
    start = datetime.strptime(feeds[0]["Event"]["StartTime"][:10], "%Y-%m-%d")
    return feeds, main, start


def main():
    url = sys.argv[1]
    check = "--check" in sys.argv
    feeds, name, start = fetch(url)
    date = start.strftime("%B %d, %Y")
    out = convert(feeds, name, date, url)
    print(f"{name} ({date}): {len(feeds)} bouts, {len(out['ufc_fight_stats.csv'])} fighter-rounds")
    if check:
        raw_s = pd.read_csv(RAW / "ufc_fight_stats.csv")
        raw_s = raw_s[raw_s["EVENT"].str.strip() == name]
        new_s = out["ufc_fight_stats.csv"]
        cols = ["KD", "SIG.STR.", "TOTAL STR.", "TD", "SUB.ATT", "REV.", "CTRL", "HEAD", "BODY", "LEG", "DISTANCE", "CLINCH", "GROUND"]
        m = raw_s.merge(new_s, on=["ROUND", "FIGHTER"], suffixes=("_raw", "_ufc"))
        print(f"matched {len(m)}/{len(raw_s)} fighter-rounds by name")
        for c in cols:
            a = m[f"{c}_raw"].astype(str).str.replace(".0", "", regex=False).str.strip()
            b = m[f"{c}_ufc"].astype(str).str.strip()
            bad = m[a != b]
            print(f"  {c:10} {len(m) - len(bad)}/{len(m)} identical" + (f"   e.g. {bad.iloc[0]['FIGHTER']} {bad.iloc[0]['ROUND']}: {a[a != b].iloc[0]} vs {b[a != b].iloc[0]}" if len(bad) else ""))
        raw_r = pd.read_csv(RAW / "ufc_fight_results.csv")
        raw_r = raw_r[raw_r["EVENT"].str.strip() == name]
        rr = raw_r.assign(BOUT=raw_r.BOUT.str.strip()).merge(out["ufc_fight_results.csv"], on="BOUT", suffixes=("_raw", "_ufc"))
        print(f"results matched {len(rr)}/{len(raw_r)} bouts by name")
        for c in ["OUTCOME", "METHOD", "ROUND", "TIME", "TIME FORMAT", "DETAILS"]:
            a, b = rr[f"{c}_raw"].astype(str).str.strip(), rr[f"{c}_ufc"].astype(str).str.strip()
            print(f"  {c:12} {int((a == b).sum())}/{len(rr)} identical" + (f"   e.g. {a[a != b].iloc[0]!r} vs {b[a != b].iloc[0]!r}" if (a != b).any() else ""))
        return
    SUPP.mkdir(parents=True, exist_ok=True)
    for fname, df in out.items():
        path = SUPP / fname
        if path.exists():
            old = pd.read_csv(path)
            df = pd.concat([old[old["EVENT"].str.strip() != name], df], ignore_index=True)
        df.to_csv(path, index=False)
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
