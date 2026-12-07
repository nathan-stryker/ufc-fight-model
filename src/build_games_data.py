"""
Scenario data for the Rewrite History game (web/rewrite_history.js).

Each scenario is a famous fight, played from the LOSER's corner. Both
fighters get the stats they carried INTO that fight (rebuilt from
round_stats.csv over their earlier UFC fights only), so 2007 GSP plays like
2007 GSP. The opponent is blended toward how they actually fought that night
(weighted by fight length) -- history pushes back.

Facts shown in the game (event, date, method, round, time, finish detail,
the real round-by-round numbers) all come from the data, not from memory.
The hand-written parts are SCENARIOS below: the one-line story of what went
wrong, and which tactic is the historical trap / the key to rewriting it.

Run: python -m src.build_games_data
Writes: web/games_data.json (embedded by web/build_site.py)
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
RAW = ROOT / "data" / "raw"
OUT = ROOT / "web" / "games_data.json"

# Tactics the engine knows (rewrite_history.js TACTICS): pressure, counter,
# kicks, swing, takedown, clinch. "trap": choosing it in those rounds is the
# mistake history punishes; "key": the plan that gives an edge.
SCENARIOS = [
    {"event": "UFC 193", "player": "Ronda Rousey",
     "story": "Unbeaten and an overwhelming favorite. Rousey chased Holm in straight lines, ate counters, and could never get her judo going.",
     "trap": {"tactic": "pressure", "rounds": [1, 2]}, "key": "clinch"},
    {"event": "UFC 69", "player": "Georges St-Pierre",
     "story": "A huge favorite against a TUF winner. St-Pierre stood and traded, got clipped behind the ear and never recovered.",
     "trap": {"tactic": "swing", "rounds": [1]}, "key": "takedown"},
    {"event": "UFC 194", "player": "Jose Aldo",
     "story": "Ten years unbeaten. Aldo lunged in with a big right hand and walked straight into the counter left.",
     "trap": {"tactic": "swing", "rounds": [1]}, "key": "kicks"},
    {"event": "UFC 199", "player": "Luke Rockhold",
     "story": "Rockhold had already submitted Bisping, who took the rematch on short notice. Rockhold walked forward with his hands low and got caught.",
     "trap": {"tactic": "pressure", "rounds": [1]}, "key": "takedown"},
    {"event": "UFC 162", "player": "Anderson Silva",
     "story": "Champion for nearly seven years. Silva dropped his hands to taunt Weidman and got knocked out mid-showboat.",
     "trap": {"tactic": "counter", "rounds": [2]}, "key": "kicks"},
    {"event": "UFC 196", "player": "Conor McGregor",
     "story": "Up two weight classes against a short-notice replacement. McGregor loaded up on power shots, faded, then shot a tired takedown in round 2.",
     "trap": {"tactic": "swing", "rounds": [1, 2]}, "key": "kicks"},
    {"event": "UFC 229", "player": "Conor McGregor",
     "story": "Two years out of the cage. Khabib took him down in round 1 and ground him out until the choke in round 4.",
     "trap": {"tactic": "clinch", "rounds": [1, 2, 3, 4]}, "key": "counter"},
    {"event": "UFC 217", "player": "Joanna Jedrzejczyk",
     "story": "Five title defenses deep. Joanna came out to walk Rose down and got dropped by a left hook in the first round.",
     "trap": {"tactic": "pressure", "rounds": [1]}, "key": "counter"},
    {"event": "UFC 278", "player": "Kamaru Usman",
     "story": "Usman was winning the fight going into the last round. With under a minute left, Edwards landed the head kick.",
     "trap": {"tactic": "counter", "rounds": [5]}, "key": "takedown"},
    {"event": "UFC 281", "player": "Israel Adesanya",
     "story": "Adesanya was ahead going into round 5, then got backed onto the fence and swarmed by Pereira.",
     "trap": {"tactic": "counter", "rounds": [5]}, "key": "kicks"},
    {"event": "UFC 285", "player": "Valentina Shevchenko",
     "story": "A long-reigning champion and a heavy favorite. In round 4 she threw a spinning back kick, Grasso took her back, and that was it.",
     "trap": {"tactic": "swing", "rounds": [4]}, "key": "takedown"},
    {"event": "UFC 298", "player": "Alexander Volkanovski",
     "story": "Volkanovski pushed Topuria back to the fence and walked into a counter combination in round 2.",
     "trap": {"tactic": "pressure", "rounds": [2]}, "key": "kicks"},
    {"event": "UFC 173", "player": "Renan Barao",
     "story": "A massive favorite on a 30-plus fight unbeaten run. Dillashaw's footwork and angles beat him from the opening minute.",
     "trap": {"tactic": "counter", "rounds": [1, 2, 3, 4, 5]}, "key": "pressure"},
]

LEAGUE = {"slpm": 3.5, "sapm": 3.5, "acc": 0.45, "def": 0.55, "td15": 1.4, "tdacc": 0.38, "tddef": 0.62,
          "sub15": 0.5, "ctrl": 0.12, "kd15": 0.25}


def fight_seconds(row):
    m, s = str(row["time"]).split(":")
    return (int(row["round"]) - 1) * 300 + int(m) * 60 + int(s)


def main():
    fights = pd.read_csv(PROCESSED / "fights.csv")
    rounds = pd.read_csv(PROCESSED / "round_stats.csv")
    fighters = pd.read_csv(PROCESSED / "fighters.csv").set_index("fighter_id")
    raw = pd.read_csv(RAW / "ufc_fight_results.csv")
    details = dict(zip(raw["URL"], raw["DETAILS"].fillna("").str.strip()))

    fights = fights[fights["time"].notna()].copy()
    fights["secs"] = fights.apply(fight_seconds, axis=1)
    per = rounds.groupby(["fight_id", "fighter_id"])[
        ["kd", "sig_str_landed", "sig_str_attempted", "td_landed", "td_attempted", "sub_att", "ctrl_sec"]].sum().reset_index()

    def line(fid, opp_fid, fight_ids):
        """Totals for a fighter over fight_ids: own and opponent numbers."""
        own = per[(per.fighter_id == fid) & per.fight_id.isin(fight_ids)]
        opp = per[(per.fighter_id != fid) & per.fight_id.isin(fight_ids)]
        return own.sum(numeric_only=True), opp.sum(numeric_only=True)

    def stats(fid, before_date, weight_prior=6.0):
        past = fights[((fights.fighter_1_id == fid) | (fights.fighter_2_id == fid)) & (fights.event_date < before_date)]
        ids = set(past.fight_id)
        own, opp = line(fid, None, ids)
        mins = past["secs"].sum() / 60
        wins = past[past.winner_id == fid]
        losses = past[(past.winner_id.notna()) & (past.winner_id != fid) & ~past.is_draw & ~past.is_no_contest]

        def shrink(num, den, prior, k=weight_prior):  # pull small samples toward the league
            return float((num + prior * k) / (den + k)) if den + k else prior

        m15 = mins / 15
        s = {
            "slpm": shrink(own.get("sig_str_landed", 0), mins, LEAGUE["slpm"], 10),
            "sapm": shrink(opp.get("sig_str_landed", 0), mins, LEAGUE["sapm"], 10),
            "acc": shrink(own.get("sig_str_landed", 0), own.get("sig_str_attempted", 0), LEAGUE["acc"], 40),
            "def": 1 - shrink(opp.get("sig_str_landed", 0), opp.get("sig_str_attempted", 0), 1 - LEAGUE["def"], 40),
            "td15": shrink(own.get("td_landed", 0), m15, LEAGUE["td15"], 1.5),
            "tdacc": shrink(own.get("td_landed", 0), own.get("td_attempted", 0), LEAGUE["tdacc"], 6),
            "tddef": 1 - shrink(opp.get("td_landed", 0), opp.get("td_attempted", 0), 1 - LEAGUE["tddef"], 6),
            "sub15": shrink(own.get("sub_att", 0), m15, LEAGUE["sub15"], 1.5),
            "ctrl": shrink(own.get("ctrl_sec", 0) / 60, mins, LEAGUE["ctrl"], 10),
            "kd15": shrink(own.get("kd", 0), m15, LEAGUE["kd15"], 1.5),
        }
        s = {k: round(v, 3) for k, v in s.items()}
        meth = lambda df, pat: int(df["method"].fillna("").str.contains(pat).sum())
        rec = {"fights": len(past), "w": len(wins), "l": len(losses),
               "ko_w": meth(wins, "KO"), "sub_w": meth(wins, "Submission"), "ko_l": meth(losses, "KO")}
        return s, rec

    def night(fid, fight_id, secs):
        own, opp = line(fid, None, {fight_id})
        mins = secs / 60
        return {
            "slpm": own.get("sig_str_landed", 0) / mins if mins else None,
            "acc": own.get("sig_str_landed", 0) / own.get("sig_str_attempted", 1) if own.get("sig_str_attempted", 0) else None,
            "td15": own.get("td_landed", 0) / (mins / 15) if mins else None,
        }

    def bio(fid, date):
        f = fighters.loc[fid]
        age = None
        if pd.notna(f.get("dob")):
            age = int((pd.Timestamp(date) - pd.Timestamp(f["dob"])).days // 365.25)
        num = lambda v: None if pd.isna(v) else float(v)
        return {"name": f["name"], "age": age, "height": num(f.get("height_in")), "reach": num(f.get("reach_in")),
                "stance": None if pd.isna(f.get("stance")) else f["stance"]}

    out = []
    for sc in SCENARIOS:
        cand = fights[fights.event.str.startswith(sc["event"] + ":")
                      & ((fights.fighter_1_name == sc["player"]) | (fights.fighter_2_name == sc["player"]))]
        assert len(cand) == 1, (sc["event"], sc["player"], len(cand))
        f = cand.iloc[0]
        pid = f.fighter_1_id if f.fighter_1_name == sc["player"] else f.fighter_2_id
        oid = f.fighter_2_id if pid == f.fighter_1_id else f.fighter_1_id
        assert f.winner_id == oid, f"{sc['player']} didn't lose {sc['event']}"
        date = f.event_date
        p_stats, p_rec = stats(pid, date)
        o_stats, o_rec = stats(oid, date)
        # History pushes back: the opponent fights partly at their real-night level.
        nt = night(oid, f.fight_id, f.secs)
        w = min(f.secs / 900, 0.5)
        for k in ("slpm", "acc", "td15"):
            if nt[k] is not None:
                o_stats[k] = round(o_stats[k] * (1 - w) + nt[k] * w, 3)
        sched = 5 if str(f.time_format).startswith("5") else 3
        r = rounds[rounds.fight_id == f.fight_id]
        real = []
        for rn in sorted(r.round_num.dropna().unique()):
            row = {}
            for side, fid in (("p", pid), ("o", oid)):
                x = r[(r.round_num == rn) & (r.fighter_id == fid)]
                row[side] = {k: int(x[c].sum()) for k, c in
                             (("sig", "sig_str_landed"), ("td", "td_landed"), ("kd", "kd"), ("ctrl", "ctrl_sec"))}
            real.append({"round": int(rn), **row})
        out.append({
            "id": sc["event"].lower().replace(" ", "-"),
            "event": f.event.split(":")[0].strip(),
            "event_full": f.event.strip(),
            "date": date,
            "weightclass": f.weightclass,
            "rounds": sched,
            "player": {"id": pid, **bio(pid, date), "rec": p_rec, "stats": p_stats},
            "opp": {"id": oid, **bio(oid, date), "rec": o_rec, "stats": o_stats},
            "history": {"method": f.method, "round": int(f["round"]), "time": f.time,
                        "detail": details.get(f.fight_id, ""), "secs": int(f.secs)},
            "real_rounds": real,
            "story": sc["story"], "trap": sc["trap"], "key": sc["key"],
        })
        print(f"{out[-1]['event']}: {sc['player']} vs {out[-1]['opp']['name']} -- {f.method} R{f['round']} {f.time} "
              f"({out[-1]['history']['detail']}); {p_rec['w']}-{p_rec['l']} vs {o_rec['w']}-{o_rec['l']} entering (UFC)")
    OUT.write_text(json.dumps({"scenarios": out}, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} scenarios)")


if __name__ == "__main__":
    main()
