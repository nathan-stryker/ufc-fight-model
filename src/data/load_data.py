"""
Parse the raw UFCStats.com CSV mirror (github.com/Greco1899/scrape_ufc_stats)
into three tidy tables written to data/processed/:

  fighters.csv     one row per fighter: physical attributes
  fights.csv       one row per fight: date, weight class, winner, method
  round_stats.csv  one row per fighter per round: strikes/grappling stats

Run: python -m src.data.load_data
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"
SUPPLEMENT_DIR = RAW_DIR.parent / "supplement"


def _read_raw(name: str) -> pd.DataFrame:
    """A raw mirror file plus any data/supplement/ rows (src/data/backfill_ufccom.py)
    for events the mirror doesn't have yet. Matched by event DATE, so once
    the mirror catches up (whatever it calls the event) its rows win and the
    supplement is ignored -- no double counting, nothing to clean up."""
    raw = pd.read_csv(RAW_DIR / name)
    supp_path = SUPPLEMENT_DIR / name
    if not supp_path.exists():
        return raw
    supp = pd.read_csv(supp_path)
    raw_events = pd.read_csv(RAW_DIR / "ufc_event_details.csv")
    supp_events = pd.read_csv(SUPPLEMENT_DIR / "ufc_event_details.csv")
    covered = set(raw_events["DATE"].str.strip())
    keep = set(supp_events.loc[~supp_events["DATE"].str.strip().isin(covered), "EVENT"].str.strip())
    supp = supp[supp["EVENT"].str.strip().isin(keep)]
    if len(supp):
        print(f"{name}: +{len(supp)} supplement row(s) for {sorted(keep)}")
    return pd.concat([raw, supp], ignore_index=True)
PROCESSED_DIR = Path(__file__).resolve().parents[2] / "data" / "processed"

HEIGHT_RE = re.compile(r"(\d+)'\s*(\d+)\"")
X_OF_Y_RE = re.compile(r"(\d+)\s+of\s+(\d+)")

# Ordered longest-first so "Light Heavyweight" is checked before "Heavyweight"
# (which is a substring match target, not "Light Heavyweight"). Raw WEIGHTCLASS
# values include noise like "UFC Welterweight" (title bouts), "UFC Interim
# Heavyweight", and early-era "Ultimate Fighter 33 Welterweight Tournament" /
# "UFC 6 Tournament" -- stripping only "Bout"/"Title Bout" suffixes (as before)
# leaves these as separate categories from their real division, which breaks
# any per-division analysis (e.g. weight-class-aware Elo).
DIVISION_KEYWORDS = [
    "Light Heavyweight", "Heavyweight", "Middleweight", "Welterweight",
    "Lightweight", "Featherweight", "Bantamweight", "Flyweight", "Strawweight",
]

# (upper bound in lbs, division name) -- non-title-bout weight limits, checked
# in ascending order. Used only to disambiguate a fighter's OWN listed weight
# (their fight weight, not a random walking weight -- UFCStats' tott "WEIGHT"
# field clusters tightly on these exact numbers) against a duplicate-named
# fighter's division, not as a general classifier.
_DIVISION_BOUNDS = [
    (115, "Strawweight"), (125, "Flyweight"), (135, "Bantamweight"),
    (145, "Featherweight"), (155, "Lightweight"), (170, "Welterweight"),
    (185, "Middleweight"), (205, "Light Heavyweight"), (10_000, "Heavyweight"),
]


def _weight_to_division(weight_lbs):
    if pd.isna(weight_lbs):
        return None
    for bound, division in _DIVISION_BOUNDS:
        if weight_lbs <= bound:
            return division
    return "Heavyweight"


def _normalize_weightclass(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return "Unknown"
    lower = raw.lower()
    is_womens = "women" in lower
    for kw in DIVISION_KEYWORDS:
        if kw.lower() in lower:
            return f"Women's {kw}" if is_womens else kw
    if "catch" in lower:
        return "Catch Weight"
    return "Open Weight"


def _strip_cols(df: pd.DataFrame, cols) -> pd.DataFrame:
    for c in cols:
        df[c] = df[c].astype(str).str.strip()
    return df


def _real_event_names() -> set:
    events = _read_raw("ufc_event_details.csv")
    events = _strip_cols(events, ["EVENT"])
    return set(events["EVENT"])


def _dedupe_duplicate_events(df: pd.DataFrame, real_events: set, subset=None):
    """The Greco1899/scrape_ufc_stats mirror double-scrapes some cards --
    confirmed 2026-09-10 for 2 "Noche UFC" specials (46 bouts / 274
    ufc_fight_stats.csv rows) -- once under their real "Noche UFC: ..."
    name (present in ufc_event_details.csv) and again, byte-identical
    otherwise, under a generic "UFC Fight Night: ..." label that has no
    matching ufc_event_details.csv row. Left alone, every fighter on those
    cards gets that fight double-counted in every rolling/aggregate stat
    (this is what made Rafa Garcia's and Rongzhu's submission-attempt
    rates look off to a domain-expert user). A handful of pre-2000 events
    also carry literal same-event duplicate rows (a separate, smaller
    scraper glitch), which this also catches since it doesn't require the
    EVENT strings to differ, only the rest of the row to match.

    subset=None compares every column except EVENT (used for
    ufc_fight_stats.csv, which has no per-fight id until merged later).
    Pass subset=["URL"] for ufc_fight_results.csv/ufc_fight_details.csv,
    which already carry a real per-fight id -- comparing only URL (not the
    full row) is what lets this also catch a duplicate whose OUTCOME/METHOD
    text happens to differ trivially by whitespace.
    """
    if subset is None:
        subset = [c for c in df.columns if c != "EVENT"]
    is_real = df["EVENT"].isin(real_events)
    ordered = df.assign(_is_real=is_real).sort_values("_is_real", ascending=False)
    deduped = ordered.drop_duplicates(subset=subset, keep="first").drop(columns="_is_real")
    return deduped.sort_index(), len(df) - len(deduped)


def _parse_height(val: str) -> float:
    if not isinstance(val, str) or val.strip() == "--":
        return np.nan
    m = HEIGHT_RE.search(val)
    if not m:
        return np.nan
    feet, inches = int(m.group(1)), int(m.group(2))
    return feet * 12 + inches


def _parse_reach(val: str) -> float:
    if not isinstance(val, str) or val.strip() == "--":
        return np.nan
    return float(val.replace('"', "").strip())


def _parse_weight(val: str) -> float:
    if not isinstance(val, str) or val.strip() == "--":
        return np.nan
    m = re.search(r"(\d+)", val)
    return float(m.group(1)) if m else np.nan


def _parse_pct(val: str) -> float:
    if not isinstance(val, str) or val.strip() in ("--", "---", ""):
        return np.nan
    return float(val.replace("%", "").strip()) / 100.0


def _parse_x_of_y(val: str):
    if not isinstance(val, str):
        return np.nan, np.nan
    m = X_OF_Y_RE.search(val)
    if not m:
        return np.nan, np.nan
    return float(m.group(1)), float(m.group(2))


def _parse_ctrl_seconds(val: str) -> float:
    if not isinstance(val, str) or val.strip() in ("--", "---", ""):
        return np.nan
    parts = val.strip().split(":")
    if len(parts) != 2:
        return np.nan
    mins, secs = parts
    try:
        return int(mins) * 60 + int(secs)
    except ValueError:
        return np.nan


def load_fighters() -> pd.DataFrame:
    details = pd.read_csv(RAW_DIR / "ufc_fighter_details.csv")
    tott = pd.read_csv(RAW_DIR / "ufc_fighter_tott.csv")

    details = _strip_cols(details, ["FIRST", "LAST", "NICKNAME", "URL"])
    tott = _strip_cols(tott, ["FIGHTER", "URL"])

    details["name"] = (details["FIRST"].fillna("") + " " + details["LAST"].fillna("")).str.strip()

    fighters = tott.merge(
        details[["URL", "name", "NICKNAME"]], on="URL", how="left"
    )
    fighters["name"] = fighters["name"].fillna(fighters["FIGHTER"])

    fighters = fighters.rename(columns={"URL": "fighter_id", "NICKNAME": "nickname", "STANCE": "stance"})
    fighters["height_in"] = fighters["HEIGHT"].apply(_parse_height)
    fighters["reach_in"] = fighters["REACH"].apply(_parse_reach)
    fighters["weight_lbs"] = fighters["WEIGHT"].apply(_parse_weight)
    fighters["dob"] = pd.to_datetime(fighters["DOB"], format="%b %d, %Y", errors="coerce")
    fighters["stance"] = fighters["stance"].replace("", np.nan)

    fighters = fighters[
        ["fighter_id", "name", "nickname", "dob", "height_in", "reach_in", "weight_lbs", "stance"]
    ].drop_duplicates(subset="fighter_id")

    return fighters


# UFCStats itself records the same real person under two different exact
# name strings across different fight rows (not a scraper bug on our side
# -- confirmed by hand, both spellings appear in the raw mirror's own
# ufc_fight_results.csv). fighters.csv only has ONE row per fighter_id, so
# whichever spelling that row's own "name" field carries becomes the only
# string resolve_id() below will match -- any OTHER raw fight row using
# the other spelling silently gets fighter_1_id/fighter_2_id = NaN and
# vanishes from that fighter's entire history (stats, Elo, fight-history
# payload) without any error. Keyed by the raw fights.csv spelling ->
# fighters.csv's own spelling, same convention as scrape_upcoming_card.py's
# NAME_ALIASES (hand-verified, no fuzzy matching).
RAW_FIGHTER_NAME_ALIASES = {
    # fighters.csv has him as "Patricio Pitbull" (his ring name, apparently
    # from a more recent UFCStats profile update), but his 2 pre-UFC-327
    # UFC fights (Yair Rodriguez, Dan Ige) are recorded in
    # ufc_fight_results.csv under his birth name "Patricio Freire" -- both
    # were silently unresolved (fighter_2_id NaN), leaving only his most
    # recent fight (the Aaron Pico loss) counted anywhere. Flagged by the
    # user after the site showed him 0-1 in the UFC instead of his real
    # 1-2 (2026-09-14).
    "Patricio Freire": "Patricio Pitbull",
    # (Removed 2026-11-23: "Nick Galanti" -> "Nicholas Galanti". UFCStats has
    # since renamed his profile to "Nick Galanti", matching the fight row, so
    # the alias pointed at a name that no longer existed and unmatched his
    # debut vs. Julien Leblanc. Override keys now use "Nick Galanti".)
    # Found by the UFC Fight Night 290 card audit (2026-10-05): 9 more UFC
    # fights silently dropped by spelling variants. Each checked against
    # Sherdog's fight list for that fighter.
    "Kai Kamaka": "Kai Kamaka III",              # 4 fights 2020-21 (Kelley, Pearce, TJ Brown, Chavez draw)
    "Rafael Cerquiera": "Rafael Cerqueira",      # misspelled; 3 fights incl. Julius Walker's 2025 win
    "Bibulatov Magomed": "Magomed Bibulatov",    # surname-first; 3 fights 2017-19
}

# A raw fight row whose name matches two same-named fighters and the bout's
# weight class can't tell them apart (e.g. a catchweight or a one-off
# division change). (raw name, event date) -> the right fighter_id, each
# confirmed against Sherdog / fight reports.
RAW_FIGHT_FIGHTER_IDS = {
    # Featherweight Jean Silva (b. 1996) beat Drew Dober at lightweight,
    # 2024-07-13 -- Sherdog lists it on his record.
    ("Jean Silva", "2024-07-13"): "http://ufcstats.com/fighter-details/52ef95b5860fb28c",
    # UFC 243 vs Khalid Taha (137 lb catchweight, later overturned to NC) was
    # Bruno Gustavo da Silva -- the 125 lb Bruno Silva, not the middleweight.
    ("Bruno Silva", "2019-10-05"): "http://ufcstats.com/fighter-details/294aa73dbf37d281",
}

# Results later overturned to a no contest that the raw data still shows as a
# win/loss. Keyed by UFCStats fight URL.
OVERTURNED_TO_NC = {
    # Ode Osbourne vs. Alibi Idiris, 2026-02-21: Sherdog lists "No Contest
    # (Overturned)"; UFC.com still counts it as an Osbourne loss. User chose
    # no contest (UFC Fight Night 292 audit, 2026-10-27).
    "http://ufcstats.com/fight-details/7ffdaa44fc8d111b",
}


def load_fights(fighters: pd.DataFrame, real_events: set) -> pd.DataFrame:
    results = _read_raw("ufc_fight_results.csv")
    events = _read_raw("ufc_event_details.csv")

    results = _strip_cols(results, ["EVENT", "BOUT", "OUTCOME", "WEIGHTCLASS", "METHOD", "URL"])
    events = _strip_cols(events, ["EVENT", "LOCATION"])

    results, n_dropped = _dedupe_duplicate_events(results, real_events, subset=["URL"])
    if n_dropped:
        print(f"load_fights: dropped {n_dropped} duplicate-event rows from ufc_fight_results.csv")

    events["event_date"] = pd.to_datetime(events["DATE"], format="%B %d, %Y", errors="coerce")
    events = events.rename(columns={"LOCATION": "location"})[["EVENT", "event_date", "location"]]

    fights = results.merge(events, on="EVENT", how="left")

    bout_split = fights["BOUT"].str.split(r"\s+vs\.?\s+", n=1, regex=True, expand=True)
    fights["fighter_1_name"] = bout_split[0].str.strip()
    fights["fighter_2_name"] = bout_split[1].str.strip()
    fights["weightclass"] = fights["WEIGHTCLASS"].apply(_normalize_weightclass)

    named = fighters.dropna(subset=["name"])
    dupe_names = set(named.loc[named.duplicated(subset="name", keep=False), "name"])
    unique_map = named[~named["name"].isin(dupe_names)].set_index("name")["fighter_id"]

    # Duplicate-named fighters (8 real, distinct people who happen to share a
    # name, e.g. two different "Bruno Silva"s at different weights) used to
    # be dropped from name_to_id ENTIRELY via drop_duplicates(keep=False) --
    # which silently excluded every one of their fights from the dataset,
    # not just genuinely ambiguous ones (confirmed: "Mike Davis" -- a real,
    # active UFC lightweight -- had 7 real fights all showing up with no
    # fighter_id, making him look like he'd never fought). Disambiguate
    # per-fight instead: compare each candidate's own listed fight weight
    # (UFCStats' tott "WEIGHT" field, which clusters on real division
    # numbers, not a random walking weight) against the bout's own weight
    # class. Only resolves when EXACTLY ONE candidate's division matches --
    # stays unresolved (NaN, same safe fallback as before) if zero or
    # multiple candidates match, so a genuinely ambiguous fight is never
    # guessed at.
    dupe_candidates = {
        name: [(row.fighter_id, _weight_to_division(row.weight_lbs)) for row in group.itertuples()]
        for name, group in named[named["name"].isin(dupe_names)].groupby("name")
    }

    def resolve_id(name, weightclass, event_date=None):
        if event_date is not None and pd.notna(event_date):
            pinned = RAW_FIGHT_FIGHTER_IDS.get((name, pd.Timestamp(event_date).strftime("%Y-%m-%d")))
            if pinned:
                return pinned
        name = RAW_FIGHTER_NAME_ALIASES.get(name, name)
        if name in unique_map.index:
            return unique_map[name]
        candidates = dupe_candidates.get(name)
        if not candidates:
            return np.nan
        matches = [fid for fid, div in candidates if div == weightclass]
        return matches[0] if len(matches) == 1 else np.nan

    fights["fighter_1_id"] = [resolve_id(n, w, d) for n, w, d in zip(fights["fighter_1_name"], fights["weightclass"], fights["event_date"])]
    fights["fighter_2_id"] = [resolve_id(n, w, d) for n, w, d in zip(fights["fighter_2_name"], fights["weightclass"], fights["event_date"])]

    overturned = fights["URL"].str.strip().isin(OVERTURNED_TO_NC)
    fights.loc[overturned, "OUTCOME"] = "NC/NC"
    fights.loc[overturned, "METHOD"] = "Overturned"
    outcome_split = fights["OUTCOME"].str.split("/", expand=True)
    fights["result_1"] = outcome_split[0]
    fights["result_2"] = outcome_split[1]

    def resolve_winner(row):
        if row["result_1"] == "W":
            return row["fighter_1_id"]
        if row["result_2"] == "W":
            return row["fighter_2_id"]
        return np.nan

    fights["winner_id"] = fights.apply(resolve_winner, axis=1)
    fights["is_draw"] = fights["OUTCOME"] == "D/D"
    fights["is_no_contest"] = fights["OUTCOME"] == "NC/NC"

    fights = fights.rename(
        columns={
            "URL": "fight_id",
            "EVENT": "event",
            "BOUT": "bout",
            "METHOD": "method",
            "ROUND": "round",
            "TIME": "time",
            "TIME FORMAT": "time_format",
            "REFEREE": "referee",
        }
    )

    fights = fights[
        [
            "fight_id", "event", "event_date", "location", "bout", "weightclass",
            "fighter_1_name", "fighter_1_id", "fighter_2_name", "fighter_2_id",
            "winner_id", "is_draw", "is_no_contest", "method", "round", "time",
            "time_format", "referee",
        ]
    ]

    return fights


def load_round_stats(fighters: pd.DataFrame, fights: pd.DataFrame, real_events: set) -> pd.DataFrame:
    stats = _read_raw("ufc_fight_stats.csv")
    fight_details = _read_raw("ufc_fight_details.csv")

    stats = _strip_cols(stats, ["EVENT", "BOUT", "ROUND", "FIGHTER"])
    fight_details = _strip_cols(fight_details, ["EVENT", "BOUT", "URL"])

    stats, n_dropped_stats = _dedupe_duplicate_events(stats, real_events)
    if n_dropped_stats:
        print(f"load_round_stats: dropped {n_dropped_stats} duplicate-event rows from ufc_fight_stats.csv")
    fight_details, n_dropped_details = _dedupe_duplicate_events(fight_details, real_events, subset=["URL"])
    if n_dropped_details:
        print(f"load_round_stats: dropped {n_dropped_details} duplicate-event rows from ufc_fight_details.csv")

    stats = stats.merge(fight_details, on=["EVENT", "BOUT"], how="left")
    stats = stats.rename(columns={"URL": "fight_id"})
    # Belt-and-suspenders: the fake "UFC Fight Night: ..." EVENT label is
    # only dropped from fight_details above when it's a byte-identical
    # duplicate of a real event's URL row. Also collapse any (fight_id,
    # round, fighter) rows that still ended up identical after the merge
    # (e.g. a fake-event stats row whose fight_details counterpart wasn't
    # itself flagged as a duplicate for some other reason) so a real fight
    # is never double-counted downstream.
    before = len(stats)
    stats = stats.drop_duplicates(subset=["fight_id", "ROUND", "FIGHTER"], keep="first")
    if len(stats) != before:
        print(f"load_round_stats: dropped {before - len(stats)} residual (fight_id, round, fighter) duplicate rows")

    # Resolve fighter_id via fights.csv's OWN already-disambiguated mapping
    # (per-fight weight-class matching, see load_fights()'s comment) instead
    # of a second, independent name->id lookup -- a plain
    # drop_duplicates(subset="name", keep=False) here silently dropped EVERY
    # round-stats row for any fighter who shares a name with someone else in
    # this project's ~4600-fighter roster. Confirmed: the current active
    # "Jean Silva" (UFCStats has two people with that exact name) lost 6 of
    # 8 striking/grappling rate features this way despite having 7 real,
    # fully-scraped fights sitting right here in ufc_fight_stats.csv --
    # flagged directly by the user (2026-09-08), who wants exactly this
    # class of silent gap surfaced. Joining through fights.csv by fight_id
    # reuses load_fights()'s resolution, so round_stats.csv can never
    # disagree with fights.csv about who someone is.
    fid_lookup = fights[["fight_id", "fighter_1_name", "fighter_1_id", "fighter_2_name", "fighter_2_id"]]
    stats = stats.merge(fid_lookup, on="fight_id", how="left")
    stats["fighter_id"] = np.where(
        stats["FIGHTER"] == stats["fighter_1_name"], stats["fighter_1_id"],
        np.where(stats["FIGHTER"] == stats["fighter_2_name"], stats["fighter_2_id"], np.nan),
    )
    stats = stats.drop(columns=["fighter_1_name", "fighter_1_id", "fighter_2_name", "fighter_2_id"])

    xoy_cols = {
        "SIG.STR.": "sig_str",
        "TOTAL STR.": "total_str",
        "TD": "td",
        "HEAD": "head",
        "BODY": "body",
        "LEG": "leg",
        "DISTANCE": "distance",
        "CLINCH": "clinch",
        "GROUND": "ground",
    }
    for raw_col, out_prefix in xoy_cols.items():
        parsed = stats[raw_col].apply(_parse_x_of_y)
        stats[f"{out_prefix}_landed"] = [p[0] for p in parsed]
        stats[f"{out_prefix}_attempted"] = [p[1] for p in parsed]

    stats["sig_str_pct"] = stats["SIG.STR. %"].apply(_parse_pct)
    stats["td_pct"] = stats["TD %"].apply(_parse_pct)
    stats["ctrl_sec"] = stats["CTRL"].apply(_parse_ctrl_seconds)
    stats["round_num"] = stats["ROUND"].str.extract(r"(\d+)").astype(float)

    stats = stats.rename(
        columns={
            "EVENT": "event",
            "BOUT": "bout",
            "FIGHTER": "fighter_name",
            "KD": "kd",
            "SUB.ATT": "sub_att",
            "REV.": "rev",
        }
    )

    out_cols = [
        "fight_id", "event", "bout", "round_num", "fighter_name", "fighter_id",
        "kd", "sig_str_landed", "sig_str_attempted", "sig_str_pct",
        "total_str_landed", "total_str_attempted",
        "td_landed", "td_attempted", "td_pct",
        "sub_att", "rev", "ctrl_sec",
        "head_landed", "head_attempted", "body_landed", "body_attempted",
        "leg_landed", "leg_attempted", "distance_landed", "distance_attempted",
        "clinch_landed", "clinch_attempted", "ground_landed", "ground_attempted",
    ]
    return stats[out_cols]


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    real_events = _real_event_names()

    fighters = load_fighters()
    fights = load_fights(fighters, real_events)
    round_stats = load_round_stats(fighters, fights, real_events)

    # After round stats: load_round_stats() joins on the raw UFCStats names.
    from src.data.fighter_renames import apply_display_names
    apply_display_names(fighters, fights)

    fighters.to_csv(PROCESSED_DIR / "fighters.csv", index=False)
    fights.to_csv(PROCESSED_DIR / "fights.csv", index=False)
    round_stats.to_csv(PROCESSED_DIR / "round_stats.csv", index=False)

    print(f"fighters: {len(fighters)} rows -> {PROCESSED_DIR / 'fighters.csv'}")
    print(f"fights: {len(fights)} rows -> {PROCESSED_DIR / 'fights.csv'}")
    print(f"round_stats: {len(round_stats)} rows -> {PROCESSED_DIR / 'round_stats.csv'}")

    # Re-apply hand-supplied and UFC.com-scraped height/reach (fill-only) --
    # fighters.csv was just rewritten from the raw mirror, which lacks them.
    from src.data import manual_physical_overrides
    manual_physical_overrides.main()

    unmatched_1 = fights["fighter_1_id"].isna().sum()
    unmatched_2 = fights["fighter_2_id"].isna().sum()
    unmatched_winner = fights.loc[~fights["is_draw"] & ~fights["is_no_contest"], "winner_id"].isna().sum()
    print(f"unmatched fighter_1: {unmatched_1}, fighter_2: {unmatched_2}, unresolved winner (excl draw/NC): {unmatched_winner}")


if __name__ == "__main__":
    main()
