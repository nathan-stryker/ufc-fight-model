"""
Spot data for the Rewrite History game (web/rewrite_history.js).

A "spot" is a real moment in a real five-round UFC fight, played from the
LOSER's corner: it starts at the bell of the round where history turned (the
finish round, or the last round of a decision), with the real rounds before
it already banked. Both fighters carry the numbers they brought INTO that
fight (rebuilt from round_stats.csv over their earlier UFC fights only, pulled
toward league averages when the sample is small), so 2007 GSP plays like
2007 GSP.

Everything shown as fact (event, date, method, round, time, finish detail,
the real round-by-round numbers) comes from the data. The only hand-written
parts are the one-line stories for the CLASSICS below.

Outputs:
  docs/games/cornered/spots.json   every spot (fetched by the game)
  web/rh_schedule.json                    the daily order -- append-only, so
                                          No. 12 stays the same fight forever
                                          as new fights join the pool
  web/games_data.json                     small inline meta (schedule, classics)

Run: python -m src.build_games_data   (web/build_site.py runs it)
"""
import json
import random
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
RAW = ROOT / "data" / "raw"
SPOTS_OUT = ROOT / "docs" / "games" / "cornered" / "spots.json"
SCHEDULE = ROOT / "web" / "rh_schedule.json"
META_OUT = ROOT / "web" / "games_data.json"
DAILY_START = "2026-12-07"  # No. 1
SCHEDULE_AHEAD = 120  # keep this many days scheduled past today

# Famous ones get a story, open the daily schedule, and make up Classics mode.
# Fights pinned to a specific day, e.g. a rematch-week tie-in. May be outside
# the five-round pool (the engine plays any round count). Only future days:
# a pinned id is inserted at its day and later days shift back by one.
# (date, event prefix, player = losing corner, story)
PINNED = [
    ("2026-12-12", "UFC Fight Night: Whittaker vs. Aliskerov", "Sergei Pavlovich",
     "Pavlovich fights Alex Pereira at UFC 335 this weekend. Back in Riyadh in June 2024, Alexander Volkov "
     "out-pointed him over three rounds. Take Pavlovich's corner for the last round and change it."),
]

CLASSICS = [
    ("UFC 193", "Ronda Rousey",
     "Unbeaten and an overwhelming favorite. Rousey chased Holm in straight lines, ate counters, and could never get her judo going."),
    ("UFC 194", "Jose Aldo",
     "Ten years unbeaten. Aldo lunged in with a big right hand and walked straight into the counter left."),
    ("UFC 162", "Anderson Silva",
     "Champion for nearly seven years. Silva dropped his hands to taunt Weidman and got knocked out mid-showboat."),
    ("UFC 278", "Kamaru Usman",
     "Usman was winning going into the last round. With under a minute left, Edwards landed the head kick."),
    ("UFC 69", "Georges St-Pierre",
     "A huge favorite against a TUF winner. St-Pierre stood and traded, got clipped behind the ear and never recovered."),
    ("UFC 196", "Conor McGregor",
     "Up two weight classes against a short-notice replacement. McGregor won the first round, then faded and shot a tired takedown."),
    ("UFC 281", "Israel Adesanya",
     "Adesanya was ahead going into round 5, then got backed onto the fence and swarmed by Pereira."),
    ("UFC 199", "Luke Rockhold",
     "Rockhold had already submitted Bisping, who took the rematch on short notice. Rockhold walked forward with his hands low and got caught."),
    ("UFC 217", "Joanna Jedrzejczyk",
     "Five title defenses deep. Joanna came out to walk Rose down and got dropped by a left hook in the first round."),
    ("UFC 229", "Conor McGregor",
     "Two years out of the cage. Khabib took him down early and ground him out; by round 4 McGregor needed something big."),
    ("UFC 285", "Valentina Shevchenko",
     "A long-reigning champion and a heavy favorite. In round 4 she threw a spinning back kick, Grasso took her back, and that was it."),
    ("UFC 298", "Alexander Volkanovski",
     "Volkanovski pushed Topuria back to the fence and walked into a counter combination in round 2."),
    ("UFC 173", "Renan Barao",
     "A massive favorite on a 30-plus fight unbeaten run. Dillashaw out-pointed him for four rounds; Barao needed a finish in the fifth."),
]

LEAGUE = {"slpm": 3.5, "sapm": 3.5, "acc": 0.45, "def": 0.55, "td15": 1.4, "tdacc": 0.38, "tddef": 0.62,
          "sub15": 0.5, "ctrl": 0.12, "kd15": 0.25, "leg": 0.14, "clinch": 0.14}
# Order of the per-fighter stats array the game reads (keep in sync with S_KEYS in rewrite_history.js).
S_KEYS = ["slpm", "sapm", "acc", "def", "td15", "tdacc", "tddef", "sub15", "ctrl", "kd15", "leg", "clinch"]


def fight_seconds(row):
    m, s = str(row["time"]).split(":")
    return (int(row["round"]) - 1) * 300 + int(m) * 60 + int(s)


def main():
    fights = pd.read_csv(PROCESSED / "fights.csv")
    rounds = pd.read_csv(PROCESSED / "round_stats.csv")
    fighters = pd.read_csv(PROCESSED / "fighters.csv").set_index("fighter_id")
    raw = pd.read_csv(RAW / "ufc_fight_results.csv")
    details = dict(zip(raw["URL"], raw["DETAILS"].fillna("").str.strip()))
    wclass = dict(zip(raw["URL"], raw["WEIGHTCLASS"].fillna("").str.strip()))

    fights = fights[fights["time"].notna()].copy()
    fights["secs"] = fights.apply(fight_seconds, axis=1)
    cols = ["kd", "sig_str_landed", "sig_str_attempted", "td_landed", "td_attempted", "sub_att", "ctrl_sec",
            "head_landed", "leg_landed", "clinch_landed"]
    per = rounds.groupby(["fight_id", "fighter_id"])[cols].sum().reset_index()
    per_by_fighter = {k: g for k, g in per.groupby("fighter_id")}
    opp_rows = per.rename(columns={"fighter_id": "opp_id"})

    # Each fighter's fight list, for "entering" stats.
    long = pd.concat([
        fights[["fight_id", "event_date", "secs", "winner_id", "method", "is_draw", "is_no_contest", "fighter_1_id"]]
        .rename(columns={"fighter_1_id": "fid"}),
        fights[["fight_id", "event_date", "secs", "winner_id", "method", "is_draw", "is_no_contest", "fighter_2_id"]]
        .rename(columns={"fighter_2_id": "fid"}),
    ])
    by_fid = {k: g for k, g in long.groupby("fid")}

    def shrink(num, den, prior, k):
        return float((num + prior * k) / (den + k))

    def entering(fid, before):
        past = by_fid.get(fid)
        past = past[past.event_date < before] if past is not None else long.iloc[:0]
        ids = set(past.fight_id)
        mine = per_by_fighter.get(fid)
        own = mine[mine.fight_id.isin(ids)].sum(numeric_only=True) if mine is not None else pd.Series(dtype=float)
        theirs = opp_rows[opp_rows.fight_id.isin(ids) & (opp_rows.opp_id != fid)].sum(numeric_only=True)
        g = lambda s, k: float(s.get(k, 0) or 0)
        mins = past["secs"].sum() / 60
        m15 = mins / 15
        sig = g(own, "sig_str_landed")
        s = {
            "slpm": shrink(sig, mins, LEAGUE["slpm"], 10),
            "sapm": shrink(g(theirs, "sig_str_landed"), mins, LEAGUE["sapm"], 10),
            "acc": shrink(sig, g(own, "sig_str_attempted"), LEAGUE["acc"], 40),
            "def": 1 - shrink(g(theirs, "sig_str_landed"), g(theirs, "sig_str_attempted"), 1 - LEAGUE["def"], 40),
            "td15": shrink(g(own, "td_landed"), m15, LEAGUE["td15"], 1.5),
            "tdacc": shrink(g(own, "td_landed"), g(own, "td_attempted"), LEAGUE["tdacc"], 6),
            "tddef": 1 - shrink(g(theirs, "td_landed"), g(theirs, "td_attempted"), 1 - LEAGUE["tddef"], 6),
            "sub15": shrink(g(own, "sub_att"), m15, LEAGUE["sub15"], 1.5),
            "ctrl": shrink(g(own, "ctrl_sec") / 60, mins, LEAGUE["ctrl"], 10),
            "kd15": shrink(g(own, "kd"), m15, LEAGUE["kd15"], 1.5),
            "leg": shrink(g(own, "leg_landed"), sig, LEAGUE["leg"], 30),
            "clinch": shrink(g(own, "clinch_landed"), sig, LEAGUE["clinch"], 30),
        }
        done = past[past.winner_id.notna() & ~past.is_draw.astype(bool) & ~past.is_no_contest.astype(bool)]
        wins, losses = done[done.winner_id == fid], done[done.winner_id != fid]
        return ([round(s[k], 3) for k in S_KEYS], int(len(wins)), int(len(losses)),
                int(losses["method"].fillna("").str.contains("KO").sum()))

    def bio(fid, date, stats):
        f = fighters.loc[fid]
        age = None
        if pd.notna(f.get("dob")):
            age = int((pd.Timestamp(date) - pd.Timestamp(f["dob"])).days // 365.25)
        num = lambda v: None if pd.isna(v) else round(float(v), 1)
        s, w, l, kol = stats
        return {"n": f["name"], "a": age, "h": num(f.get("height_in")), "rc": num(f.get("reach_in")),
                "w": w, "l": l, "kl": kol, "s": s}

    pool = fights[(fights.time_format == "5 Rnd (5-5-5-5-5)") & fights.winner_id.notna()
                  & ~fights.is_draw.astype(bool) & ~fights.is_no_contest.astype(bool)
                  & ~fights.method.fillna("").str.startswith("DQ")]
    pinned_ids = {}
    for day, ev, player, story in PINNED:
        c = fights[(fights.event == ev) & ((fights.fighter_1_name == player) | (fights.fighter_2_name == player))
                   & fights.winner_id.notna()]
        assert len(c) == 1, (ev, player, len(c))
        pinned_ids[c.iloc[0].fight_id] = (day, story)
    pool = pd.concat([pool, fights[fights.fight_id.isin(pinned_ids) & ~fights.fight_id.isin(pool.fight_id)]])
    rstats = {k: g for k, g in rounds.groupby("fight_id")}

    classic_ids = {}
    for ev, player, story in CLASSICS:
        c = pool[pool.event.str.startswith(ev + ":") & ((pool.fighter_1_name == player) | (pool.fighter_2_name == player))]
        assert len(c) == 1, (ev, player, len(c))
        classic_ids[c.iloc[0].fight_id] = (player, story)

    spots = []
    for f in pool.itertuples():
        r = rstats.get(f.fight_id)
        if r is None:
            continue
        loser = f.fighter_2_id if f.winner_id == f.fighter_1_id else f.fighter_1_id
        winner = f.winner_id
        if loser not in fighters.index or winner not in fighters.index:
            continue
        rr = []
        for rn in sorted(r.round_num.dropna().unique()):
            row = []
            for fid in (loser, winner):
                x = r[(r.round_num == rn) & (r.fighter_id == fid)]
                row += [int(x[c].sum()) for c in ("sig_str_landed", "td_landed", "kd", "ctrl_sec", "head_landed")]
            rr.append(row)
        sid = f.fight_id.rstrip("/").split("/")[-1]
        spot = {
            "id": sid, "ev": f.event.split(":")[0].strip(), "evf": f.event.strip(), "d": f.event_date,
            "wc": wclass.get(f.fight_id) or f.weightclass,
            "n": int(f.time_format.split()[0]) if str(f.time_format).split()[0].isdigit() else 5,
            "p": bio(loser, f.event_date, entering(loser, f.event_date)),
            "o": bio(winner, f.event_date, entering(winner, f.event_date)),
            "h": {"m": f.method, "r": int(f.round), "t": f.time, "dt": details.get(f.fight_id, ""), "s": int(f.secs)},
            "rr": rr,
        }
        if f.fight_id in pinned_ids:
            spot["st"] = pinned_ids[f.fight_id][1]
        if f.fight_id in classic_ids:
            spot["st"] = classic_ids[f.fight_id][1]
            spot["c"] = 1
        spots.append(spot)

    SPOTS_OUT.parent.mkdir(parents=True, exist_ok=True)
    SPOTS_OUT.write_text(json.dumps({"spots": spots}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    # Daily schedule: append-only. Classics first (in CLASSICS order), then
    # title fights, then other five-rounders, each shuffled once.
    by_id = {s["id"]: s for s in spots}
    sched = json.loads(SCHEDULE.read_text(encoding="utf-8")) if SCHEDULE.exists() else []
    missing = [i for i in sched if i not in by_id]
    if missing:  # never rewrite past days; the game skips an id it can't find
        print(f"warning: {len(missing)} scheduled spot(s) no longer in the pool: {missing[:5]}")
    used = set(sched)
    classic_order = []
    for ev, player, _ in CLASSICS:
        classic_order += [s["id"] for s in spots if s.get("c") and s["ev"] == ev and s["p"]["n"] == player]
    rng = random.Random(len(sched) + 20261207)
    pinned_sids = {fid.rstrip("/").split("/")[-1] for fid in pinned_ids}
    titles = sorted(s["id"] for s in spots if "Title" in s["wc"] and s["id"] not in used and not s.get("c")
                    and s["id"] not in pinned_sids)
    others = sorted(s["id"] for s in spots if "Title" not in s["wc"] and s["id"] not in used and not s.get("c")
                    and s["id"] not in pinned_sids)
    rng.shuffle(titles)
    rng.shuffle(others)
    queue = [i for i in classic_order if i not in used] + titles + others
    days_needed = (pd.Timestamp.today().normalize() - pd.Timestamp(DAILY_START)).days + 1 + SCHEDULE_AHEAD
    while len(sched) < days_needed and queue:
        sched.append(queue.pop(0))
    today_iso = pd.Timestamp.today().strftime("%Y-%m-%d")
    for fid, (day, _) in pinned_ids.items():
        sid = fid.rstrip("/").split("/")[-1]
        idx = (pd.Timestamp(day) - pd.Timestamp(DAILY_START)).days
        if day < today_iso or (idx < len(sched) and sched[idx] == sid):
            continue  # already placed, or the day has passed (never rewrite past days)
        if sid in sched:
            sched.remove(sid)
        sched.insert(idx, sid)
    SCHEDULE.write_text(json.dumps(sched, indent=0), encoding="utf-8")

    META_OUT.write_text(json.dumps({
        "dailyStart": DAILY_START, "schedule": sched, "count": len(spots),
        "classics": classic_order,
    }, separators=(",", ":")), encoding="utf-8")
    print(f"rewrite history: {len(spots)} spots ({sum(1 for s in spots if 'Title' in s['wc'])} title fights), "
          f"{len(classic_order)} classics, {len(sched)} days scheduled; "
          f"{SPOTS_OUT.stat().st_size / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
