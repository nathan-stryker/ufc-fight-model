"""
Scrape the next upcoming UFC event's fight card for the website's "This
Week's Card" home section.

Two sources, deliberately combined rather than picking one:
- Sherdog.com for event discovery + metadata (name/date/location) -- the
  established, vetted source in this project (unrestricted robots.txt,
  clean itemprop microdata), unchanged from the original version of this
  script.
- ufc.com for the actual bout list, card-segment membership (Main Card /
  Prelims / Early Prelims), and title-fight detection. This replaces the
  original fixed `MAIN_CARD_SIZE = 5` positional guess -- confirmed live
  while building this that real cards do NOT always have exactly 5 main
  card bouts (one real Fight Night card had 6), so the guess was silently
  wrong for any card that didn't match the "standard" count. ufc.com's
  event pages expose explicit `#main-card`/`#prelims-card`/`#early-prelims`
  containers with real segment membership instead of guessing from
  position, plus each bout's weight-class text distinguishes a normal bout
  ("Light Heavyweight Bout") from a title bout ("Welterweight Title Bout"),
  which Sherdog's listing doesn't expose at all.
  ufc.com's robots.txt has a 15s crawl-delay, ruled impractical earlier
  only for the ~800-fighter nationality bulk scrape -- fine here since this
  script only ever fetches ~2 ufc.com pages (the /events list + one event
  page) per run.

ufc.com is used opportunistically, not as a hard dependency: its segment
containers are only reliably populated once an event is close (a distant
future PPV can go months without a finalized main-card/prelims split, only
carrying one flat "how to watch" bout list instead) -- see
`scrape_card_ufc_com`. If ufc.com's event page doesn't parse cleanly, its
date doesn't match the Sherdog event we're looking for (guards against
silently mixing data from two different events), or its main-card segment
comes back empty, this falls back to the original Sherdog-only scrape +
positional tier heuristic so the card still ships (missing the real
segment/title-fight data, same degrade-gracefully philosophy as the flag
scraper) rather than the whole feature failing.

Fighter names are matched against our own fighters.csv by EXACT normalized
name only -- no fuzzy fallback. This mirrors the explicit decision made for
the nationality gap (see manual_nationality_overrides.py's docstring): a
plausible-but-wrong automated match is the worst failure mode for a name
matcher, and unlike that one-time backlog, this runs unattended every week
with no one to sanity-check individual guesses. A genuine UFC debutant is
ALSO expected to miss here (they have no fight history in our data at all,
so there'd be nothing to predict from even with a perfect name match) --
the site shows unmatched fighters as plain text with no "Call This Fight"
button rather than guessing.

Run: python -m src.data.scrape_upcoming_card
Writes: data/processed/upcoming_card.csv (and renames the PREVIOUS run's
upcoming_card.csv to data/processed/last_card.csv first, so "last week's
card" is always one run behind -- see export_web_model.py's
_last_results_payload(), which joins that snapshot against fights.csv to
build the site's "Last Week's Results" section without a separate scraper)
"""
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

from src.data.fighter_renames import DISPLAY_NAMES
from src.data.load_data import _weight_to_division
from src.models.predict import predict_full_by_id

PROCESSED_DIR = Path(__file__).resolve().parents[2] / "data" / "processed"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal MMA-stats research script)"}
ORG_URL = "https://www.sherdog.com/organizations/Ultimate-Fighting-Championship-UFC-2"
UFC_EVENTS_URL = "https://www.ufc.com/events"

# Fallback-only now (used when ufc.com's segment data isn't available for the
# next event -- see module docstring). No longer the primary tiering method.
MAIN_CARD_SIZE = 5


def assign_tiers(bouts):
    """Positional fallback: main event=index 0, co-main=index 1, featured
    prelim=index MAIN_CARD_SIZE. Only used when ufc.com's real segment data
    (assign_tiers_ufc) isn't available for this event."""
    n = len(bouts)
    for i, b in enumerate(bouts):
        if i == 0:
            b["tier"] = "main_event"
        elif i == 1 and n > 1:
            b["tier"] = "co_main"
        elif i < MAIN_CARD_SIZE:
            b["tier"] = "main_card"
        elif i == MAIN_CARD_SIZE:
            b["tier"] = "featured_prelim"
        else:
            b["tier"] = "prelim"
        b["is_title_fight"] = False  # Sherdog's listing carries no title-fight or rank signal
        b["rank_a"] = None
        b["rank_b"] = None
    return bouts


def _strip_bout_suffix(text):
    return re.sub(r"\s+(Title\s+)?Bout$", "", text).strip()


def find_ufc_com_event_urls(session, limit=3):
    """ufc.com's events page lists upcoming events in ascending date order,
    same convention as Sherdog's org page -- but it can keep a just-finished
    event at the top of the upcoming block for a few days (found for real
    2026-09-28: the 09-26 Fight Night was still listed first, so the
    date check rejected it and the whole card fell back to Sherdog). Return
    the first few distinct event URLs; the caller keeps whichever one
    scrape_card_ufc_com()'s date check accepts."""
    resp = session.get(UFC_EVENTS_URL, headers=HEADERS, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    container = soup.select_one("#events-list-upcoming")
    if not container:
        return []
    urls = []
    for a in container.select('a[href^="/event/"]'):
        url = "https://www.ufc.com" + a["href"].split("#")[0]
        if url not in urls:
            urls.append(url)
        if len(urls) >= limit:
            break
    return urls


def _extract_ranks(fight_node):
    """ufc.com's `.c-listing-fight__ranks-row` always holds exactly two
    `.c-listing-fight__corner-rank` divs in [red, blue] order -- each either
    holds a "#N" span, the literal text "C" for the reigning champion, or is
    empty for an unranked fighter. Confirmed champion notation against a
    real title fight (UFC 330: Makhachev showed "C", his challenger "#1").
    Returns (None, None) if the row itself isn't present at all."""
    row = fight_node.select_one(".c-listing-fight__ranks-row")
    if not row:
        return None, None
    divs = row.select(".c-listing-fight__corner-rank")
    if len(divs) != 2:
        return None, None
    return (divs[0].get_text(strip=True) or None, divs[1].get_text(strip=True) or None)


def _extract_segment_bouts(container):
    if not container:
        return []
    bouts = []
    for f in container.select(".c-listing-fight"):
        red = f.select_one(".c-listing-fight__corner-name--red")
        blue = f.select_one(".c-listing-fight__corner-name--blue")
        if not red or not blue:
            continue
        cls_el = (
            f.select_one(".c-listing-fight__class--desktop .c-listing-fight__class-text")
            or f.select_one(".c-listing-fight__class-text")
        )
        wc_raw = cls_el.get_text(strip=True) if cls_el else None
        rank_a, rank_b = _extract_ranks(f)
        bouts.append({
            "fighter_a_name": red.get_text(" ", strip=True),
            "fighter_b_name": blue.get_text(" ", strip=True),
            "weight_class": _strip_bout_suffix(wc_raw) if wc_raw else None,
            "is_title_fight": bool(wc_raw) and "title" in wc_raw.lower(),
            "rank_a": rank_a,
            "rank_b": rank_b,
        })
    return bouts


def _find_segment_container(soup, base_id):
    """ufc.com's segment containers used to be exactly id="main-card" etc.
    -- confirmed broken 2026-09-14 (live UFC 331 page): they're now
    "main-card--2"/"prelims-card--2"/"early-prelims--2" (a Drupal block-
    delta suffix, evidently not fixed at "--2" forever). A plain #main-card
    lookup silently returned None, and a naive [id^="main-card"] prefix
    match would have wrongly grabbed the page's OTHER "main-card-id" node
    (the ticket-purchase widget) too -- anchor the regex so it only matches
    the bare id or id--<digits>."""
    return soup.find(id=re.compile(rf"^{re.escape(base_id)}(--\d+)?$"))


def scrape_card_ufc_com(session, event_url, expected_date):
    """Returns None (triggering the Sherdog fallback) if the page doesn't
    parse as expected, its date doesn't match the Sherdog event we're
    looking for, or its main-card segment is empty (happens for distant
    future events that ufc.com hasn't broken into main-card/prelims yet)."""
    resp = session.get(event_url, headers=HEADERS, timeout=15)
    html = resp.text
    # "[Oo]n": the meta description usually reads "...On <date>", but UFC 332's
    # (2026-09-28) reads "...Utah on October 3, 2026" -- lowercase.
    date_match = re.search(r"\b[Oo]n ([A-Z][a-z]+ \d{1,2}, \d{4})", html)
    if not date_match:
        return None
    try:
        parsed_date = datetime.strptime(date_match.group(1), "%B %d, %Y").strftime("%Y-%m-%d")
    except ValueError:
        return None
    if parsed_date != expected_date:
        return None

    soup = BeautifulSoup(html, "html.parser")
    main_card = _extract_segment_bouts(_find_segment_container(soup, "main-card"))
    if not main_card:
        return None
    prelims = _extract_segment_bouts(_find_segment_container(soup, "prelims-card"))
    early_prelims = _extract_segment_bouts(_find_segment_container(soup, "early-prelims"))
    return {"main_card": main_card, "prelims": prelims, "early_prelims": early_prelims}


def assign_tiers_ufc(segments):
    """Real segment membership from ufc.com, not a position guess. Within
    each segment, bout order is prominence-descending (most prominent
    first) -- confirmed live: a Fight Night main-card's first listed bout
    was literally the event's own namesake main event -- so index 0 within
    main_card is the main event, index 1 the co-main; index 0 within
    prelims (or early_prelims if prelims is empty) is the featured prelim,
    same "most prominent prelim, fought last chronologically" convention
    the original positional heuristic used."""
    bouts = []
    for i, b in enumerate(segments["main_card"]):
        b["tier"] = "main_event" if i == 0 else ("co_main" if i == 1 else "main_card")
        bouts.append(b)

    prelim_list = segments["prelims"] if segments["prelims"] else segments["early_prelims"]
    leftover_early = segments["early_prelims"] if segments["prelims"] else []
    for i, b in enumerate(prelim_list):
        b["tier"] = "featured_prelim" if i == 0 else "prelim"
        bouts.append(b)
    for b in leftover_early:
        b["tier"] = "prelim"
        bouts.append(b)
    return bouts

# Hand-verified name variants between the card-listing source (Sherdog or
# ufc.com) and our own UFCStats-derived fighters.csv (e.g. a fuller/shorter
# form of the same given name) -- extend this dict, don't add fuzzy
# matching, if a future week reports an unmatched fighter you can
# personally confirm is the same person. Keyed by the scraped source's
# normalized name -> our normalized name.
NAME_ALIASES = {
    # Sherdog lists his full given name; UFCStats/our fighters.csv has the
    # short form. Same Uzbek fighter (also in manual_nationality_overrides.py
    # as "Ramazan Temirov" -> Uzbekistan) -- confirmed by weight class +
    # opponent match on the UFC Fight Night 282 card, not a guess.
    "ramazonbek temirov": "ramazan temirov",
    # ufc.com's fuller spelling vs our fighters.csv's shorter one. Confirmed
    # by weight class (both 205 lbs / Light Heavyweight) and by our data
    # already carrying a zero-fight-history "Muhammad Said" entry (nickname
    # "Kubik") lining up with this exact debut opposite Dustin Jacoby on
    # UFC Fight Night 282 -- not a guess. Direct UFCStats confirmation isn't
    # possible (the site's own bot-detection blocks a live lookup).
    "muhammad saidov": "muhammad said",
    # UFC Fight Night 291 (2026-10-17), confirmed by the user (2026-10-12):
    # the same fighters as fighters.csv's "Cristian Perez" (El Puas, Mexico)
    # and "Nicholas Galanti". "SuYoung You" is fighters.csv's old UFCStats
    # spelling, now shown as "Soo Young Yoo" (fighter_renames.DISPLAY_NAMES).
    "cristian perez gonzalez": "cristian perez",
    "nick galanti": "nicholas galanti",
    "suyoung you": "soo young yoo",
    # normalize_name()'s NFKD+ascii-encode strips "ł" (U+0142) entirely
    # rather than converting it to "l" -- unlike an accented letter (e.g.
    # "á"), "ł" has no NFKD decomposition into a base letter + combining
    # mark, so it just vanishes, turning "Błachowicz" into "Bachowicz"
    # instead of "Blachowicz". Confirmed same fighter (former UFC light
    # heavyweight champion, unambiguous), found on the UFC Fight Night 283
    # card (2026-08-01) opposite Navajo Stirling.
    "jan bachowicz": "jan blachowicz",
    # UFC 331 (2026-09-19), confirmed by hand against fighters.csv (each is
    # the only candidate at the bout's own weight class) and the user
    # directly, who supplied UFC/overall records for two of them (Ozzy
    # Diaz, Joo Sang Yoo) that only line up with these exact people
    # (2026-09-14).
    "osman diaz": "ozzy diaz",
    "michael aswell": "michael aswell jr",
    "joo sang yoo": "joosang yoo",
    "renato carneiro": "renato moicano",
    "patricio freire": "patricio pitbull",
    "doo ho choi": "dooho choi",
    # UFC Fight Night 289 (2026-09-23). "Tina Black" is her nickname, not
    # her UFCStats name (Valesca Machado) -- her fighters.csv row only
    # appeared this week (didn't exist at all as of last week's mirror
    # pull). "Ilimbek Akylbek" is missing fighters.csv's own patronymic
    # suffix. Both confirmed by weight class + the user directly.
    "tina black": "valesca machado",
    "ilimbek akylbek": "ilimbek akylbek uulu",
    # ufc.com re-spelled him between 2026-09-23 and 09-24 (was "Mehemmedeli",
    # which matched fighters.csv directly; Sherdog has a third spelling,
    # "Mehemmedali"). Same fighter, same bout.
    "mahammadali osmanli": "mehemmedeli osmanli",
    # UFC Fight Night 292 (2026-10-31), Sherdog-fallback spellings. Each is
    # the only fighters.csv candidate at the bout's weight class (Lee: 4 UFC
    # featherweight bouts; Reese: UFC middleweight, 9 bouts); Kropschot/Reese
    # pairs were already recorded in manual_style_recategorization.py from
    # roster.watch's identical "Joseph"/"Zachary" spellings.
    "jeong yeong lee": "jeongyeong lee",
    "joseph kropschot": "joe kropschot",
    "zachary reese": "zach reese",
}


def normalize_name(name):
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9\s]", "", s)
    return re.sub(r"\s+", " ", s).strip()


# Sherdog lists these under the UFC organization's own event calendar, but
# they're prospect/qualifying tournaments feeding into the roster, not an
# actual numbered UFC card -- their fighters aren't on our roster and the
# site's "This Week's Card" is meant to be the real fight card. Found for
# real 2026-08-24: "UFC - Road to UFC Season 5: Shanghai Semifinals" sorted
# ahead of "UFC Fight Night 286 - Nurmagomedov vs. Song" by one day, same
# venue -- naively taking the first row picked the wrong event entirely.
NON_ROSTER_EVENT_PATTERNS = ("road to ufc",)


def _is_roster_event(name):
    normalized = name.lower()
    return not any(p in normalized for p in NON_ROSTER_EVENT_PATTERNS)


def find_next_event(session):
    """Sherdog's org page lists upcoming events in ascending date order --
    the first row in the 'Upcoming Events' tab is normally the soonest, but
    we skip non-roster events (see NON_ROSTER_EVENT_PATTERNS) to find the
    soonest actual UFC card."""
    resp = session.get(ORG_URL, headers=HEADERS, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    upcoming_tab = soup.select_one("#upcoming_tab")
    rows = upcoming_tab.select("tr[itemscope]")
    for row in rows:
        name = row.select_one('[itemprop="name"]').get_text(strip=True)
        if not _is_roster_event(name):
            continue
        date = row.select_one('[itemprop="startDate"]')["content"][:10]
        location = row.select_one('[itemprop="location"]').get_text(strip=True)
        url = "https://www.sherdog.com" + row.select_one('a[itemprop="url"]')["href"]
        return {"event_name": name, "event_date": date, "event_location": location, "event_url": url}
    raise RuntimeError("no upcoming roster event found in Sherdog's UFC upcoming events tab")


def scrape_card(session, event_url):
    """Bout order in the page is card billing order (main event first) --
    both the header main-event block and every table row below carry an
    itemprop="subEvent" node with its own meta[itemprop=name] content
    formatted as 'Fighter A vs Fighter B', which sidesteps needing two
    different parsers for the header's plain-text names vs the table's
    <br>-split ones."""
    resp = session.get(event_url, headers=HEADERS, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    bouts = []
    for node in soup.select('[itemprop="subEvent"]'):
        name_meta = node.select_one('meta[itemprop="name"]')
        if not name_meta or " vs " not in name_meta.get("content", ""):
            continue
        fighter_a, fighter_b = name_meta["content"].split(" vs ", 1)
        wc_el = node.select_one(".weight_class")
        bouts.append({
            "fighter_a_name": fighter_a.strip(),
            "fighter_b_name": fighter_b.strip(),
            "weight_class": wc_el.get_text(strip=True) if wc_el else None,
        })
    return bouts


def _bout_division(weight_class):
    """Strips a "Women's " prefix so it compares cleanly against
    _weight_to_division()'s bare division names (the weight boundaries are
    the same for men's/women's divisions, gender isn't part of that lookup)."""
    if not weight_class:
        return None
    return re.sub(r"^women's\s+", "", weight_class, flags=re.IGNORECASE).strip()


# Card name -> the exact UFCStats fighter_id, for a card name shared by more
# than one fighters.csv row where weight class alone can't be trusted to pick.
MANUAL_FIGHTER_IDS = {
    # UFC 332: Anthony "The Bully" Romero (145, US), not the Canadian Anthony
    # "The Genius" Romero (155) -- user, confirmed via Sherdog (2026-10-02).
    "anthony romero": "http://ufcstats.com/fighter-details/4419acb81e6f0ea4",
}


def match_fighter_ids(bouts):
    fighters = pd.read_csv(PROCESSED_DIR / "fighters.csv")
    by_norm_name = {}
    for row in fighters.itertuples():
        by_norm_name.setdefault(normalize_name(row.name), []).append((row.fighter_id, row.weight_lbs))

    for b in bouts:
        for side in ("fighter_a_name", "fighter_b_name"):
            raw_key = normalize_name(b[side])
            key = NAME_ALIASES.get(raw_key, raw_key)
            candidates = by_norm_name.get(key, [])
            if not candidates and key != raw_key and raw_key in by_norm_name:
                # The alias target vanished because the upstream mirror
                # re-spelled fighters.csv to match ufc.com (found 2026-11-23:
                # "mahammadali osmanli" -> "mehemmedeli osmanli" alias went
                # stale once fighters.csv itself switched to "Mahammadali").
                # The raw name is still an EXACT match, so it's safe to use.
                key = raw_key
                candidates = by_norm_name[key]
            if key in MANUAL_FIGHTER_IDS:
                fid = MANUAL_FIGHTER_IDS[key]
            elif len(candidates) == 1:
                fid = candidates[0][0]
            elif len(candidates) > 1:
                # Same real-world case this fixes in load_data.py's
                # load_fights(): more than one distinct fighter shares this
                # exact name (e.g. two different "Bruno Silva"s). Disambiguate
                # via the bout's own weight class against each candidate's
                # listed fight weight -- only resolve when EXACTLY ONE
                # candidate's division matches, otherwise leave unmatched
                # (None) rather than guess which same-named person this is.
                target = _bout_division(b.get("weight_class"))
                matches = [fid for fid, w in candidates if _weight_to_division(w) == target]
                fid = matches[0] if len(matches) == 1 else None
            else:
                fid = None
            b[side.replace("_name", "_id")] = fid
            if fid in DISPLAY_NAMES:
                b[side] = DISPLAY_NAMES[fid]
    return bouts


# UFC occasionally schedules a non-title bout for 5 rounds anyway (a
# "special attraction" -- usually a co-main or a fight the promotion wants
# built up as a bigger draw) -- neither ufc.com's event-listing page nor
# Sherdog's exposes this anywhere our scraper can read (confirmed live,
# 2026-09-14: no "5 Rnd"/"Round" text anywhere near the bout's listing
# block), so tier/title-fight alone silently under-predicts a fight like
# this as a standard 3-rounder. Hand-verified per bout, same "no fuzzy
# matching, extend as flagged" discipline as NAME_ALIASES above -- keyed
# by a normalized, order-independent pair of both fighters' names so it
# still matches regardless of which corner ufc.com lists as A/B.
MANUAL_FIVE_ROUND_BOUTS = {
    # UFC 331 (2026-09-19) co-main -- user-supplied directly (2026-09-14).
    frozenset({"arman tsarukyan", "mauricio ruffy"}),
}


# User-supplied running order for an event, for when ufc.com's listing is
# behind the real card (UFC 332, 2026-09-28: ufc.com still had the old order
# and no Smith vs. Whitehead, a nine-days'-notice addition). Keyed by the
# event name's prefix. "order" is most-prominent-first as (name, name)
# pairs; "main_card" is how many of those are on the main card (the next
# one is the featured prelim). "added" supplies weight class for bouts
# ufc.com doesn't list yet. A scraped bout missing from "order" is kept at
# the end with a warning rather than dropped.
MANUAL_CARDS = {
    "UFC 332": {
        "main_card": 5,
        "order": [
            # Full running order from the user, 2026-09-30 (top of the card first).
            ("Natalia Silva", "Wang Cong"),
            ("Deiveson Figueiredo", "Payton Talbott"),
            ("King Green", "Esteban Ribovics"),
            ("Khaos Williams", "Roberto Soldic"),
            ("Ateba Gautier", "Roman Kopylov"),
            ("Imanol Rodriguez", "Alden Coria"),  # featured prelim
            ("Damian Pinas", "Andrey Pulyaev"),
            ("Marcus McGhee", "Anthony Romero"),  # replaced Benardo Sopaj (user, 2026-10-02)
            ("Anthony Wint", "Lucas Armand"),
            ("Johnny Walker", "Mick Parkin"),
            ("Rafael Dos Anjos", "Alexander Hernandez"),
            ("Marvin Vettori", "Ismail Naurdiev"),
            ("Jacobe Smith", "Bruce Whitehead"),
            ("Court McGee", "Eric Nolan"),  # opener
        ],
        "added": {
            # Welterweight, reported by MMA Mania / MMA Sucka (2026-09-27).
            frozenset({"jacobe smith", "bruce whitehead"}): {"weight_class": "Welterweight", "is_title_fight": False},
        },
    },
    "UFC 333": {
        "main_card": 5,
        "order": [
            # Full running order from the user, 2026-10-19 (top of the card first).
            ("Alexander Volkanovski", "Movsar Evloev"),
            ("Petr Yan", "Merab Dvalishvili"),
            ("Lone'er Kavanagh", "Ramazan Temirov"),
            ("Alexander Volkov", "Rizvan Kuniev"),
            ("Aaron Pico", "Losene Keita"),
            ("Azamat Murzakanov", "Dominick Reyes"),  # featured prelim
            ("Nikita Krylov", "Abdul Rakhman Yakhyaev"),
            ("Abus Magomedov", "Cam Rowston"),
            ("Grant Dawson", "Nurullo Aliev"),
            ("Colby Thicknesse", "Asaf Chopurov"),
            ("Abubakar Vagaev", "Jacob Malkoun"),
            ("Bolaji Oki", "Daniel Santos"),
            ("Kody Steele", "Noah Gugnon"),
            ("Iasmin Lucindo", "Nicolle Caliari"),  # opener
        ],
        "added": {
            # Not on ufc.com yet; weight classes from Sherdog's event page (2026-10-19).
            frozenset({"bolaji oki", "daniel santos"}): {"weight_class": "Featherweight", "is_title_fight": False},
            frozenset({"kody steele", "noah gugnon"}): {"weight_class": "Lightweight", "is_title_fight": False},
            frozenset({"iasmin lucindo", "nicolle caliari"}): {"weight_class": "Women's Strawweight", "is_title_fight": False},
        },
    },
    "UFC Fight Night 292": {
        "main_card": 6,
        "order": [
            # Full running order from the user, 2026-10-25 (top of the card first).
            # Names as Sherdog lists them (ufc.com hadn't split the card yet).
            ("Renato Carneiro", "Tom Nolan"),
            ("Randy Brown", "Jacobe Smith"),
            ("Yana Santos", "Luana Santos"),
            ("Cody Durden", "Ode Osbourne"),
            ("Zachary Reese", "Mickey Gall"),
            ("Jean-Paul Lebosnoyani", "Farman Hasanov"),
            ("Francis Marshall", "Dakota Hope"),  # featured prelim
            ("Rodrigo Sezinando", "Theodor Berggren"),
            ("Julian Erosa", "Jeong Yeong Lee"),
            ("Nick Klein", "Joseph Kropschot"),
            ("Piera Rodriguez", "Talita Alencar"),
            ("Lucia Szabova", "Tainara Lisboa"),  # opener
        ],
    },
    "UFC 334": {
        "main_card": 5,
        "order": [
            # Full running order from the user, 2026-11-09 (top of the card first).
            ("Ciryl Gane", "Josh Hokit"),
            ("Kayla Harrison", "Amanda Nunes"),
            ("Caio Borralho", "Yousri Belgaroui"),
            ("Uros Medic", "Kevin Holland"),
            ("Bilal Hasan", "Luis Gurule"),
            ("Stephen Thompson", "Charles Radtke"),  # featured prelim
            ("Drew Dober", "Chris Duncan"),
            ("Jim Miller", "Terrance McKinney"),
            ("Donte Johnson", "Cesar Almeida"),
            ("Jared Gordon", "Melquizael Costa"),
            ("Macy Chiasson", "Bia Mesquita"),
            ("Alatengheili", "Juan Diaz"),  # replaced Adrian Yanez
            ("Evan Elder", "Samuel Sanches"),  # opener
        ],
        "added": {
            # Sherdog already lists "Juan Diaz vs Heili Alateng", bantamweight (2026-11-09).
            frozenset({"alatengheili", "juan diaz"}): {"weight_class": "Bantamweight", "is_title_fight": False},
        },
        "removed": [("Adrian Yanez", "Juan Diaz")],
    },
    "UFC Fight Night 294": {
        "main_card": 5,
        "order": [
            # Full running order from the user, 2026-11-16 (top of the card first).
            ("Jiri Prochazka", "Navajo Stirling"),
            ("Aljamain Sterling", "Kevin Vallejos"),
            ("Dan Hooker", "Brian Ortega"),
            ("Kyoji Horiguchi", "Asu Almabayev"),
            ("Jared Cannonier", "Ikram Aliskerov"),
            ("Aleksandre Topuria", "Santiago Luna"),  # featured prelim
            ("Shamil Gaziev", "Tallison Teixeira"),
            ("Amir Albazi", "Alessandro Costa"),
            ("Jake Matthews", "Tahir Abdullayev"),
            ("Nikolas Motta", "Dom Mar Fan"),
            ("Diyar Nurgozhay", "Alik Lorenz"),
            ("John Mitchell", "Shoaib Yousaf"),  # opener, added 2026-11-17
        ],
        "added": {
            # Not on ufc.com yet; weight classes from Sherdog's event page (2026-11-16).
            frozenset({"nikolas motta", "dom mar fan"}): {"weight_class": "Lightweight", "is_title_fight": False},
            frozenset({"diyar nurgozhay", "alik lorenz"}): {"weight_class": "Light Heavyweight", "is_title_fight": False},
            frozenset({"john mitchell", "shoaib yousaf"}): {"weight_class": "Lightweight", "is_title_fight": False},
        },
    },
    "UFC Fight Night 295": {
        "main_card": 6,
        "order": [
            # Full running order from the user, 2026-11-30 (top of the card first).
            ("Israel Adesanya", "Roman Kopylov"),  # Magomedov withdrew; Kopylov in (user, 2026-12-03)
            ("Ian Machado Garry", "Yaroslav Amosov"),
            ("Luke Riley", "Gabriel Santos"),
            ("Levan Chokheli", "Islam Dulatov"),
            ("Mairon Santos", "Akbar Abdullaev"),
            ("Ion Cutelaba", "Magomed Tuchalov"),
            ("Uran Satybaldiev", "Ivan Gnizditskiy"),  # featured prelim
            ("Abdul Hussein", "Hecher Sosa"),
            ("Mateusz Rebecki", "Elves Brener"),
            ("Matthieu Duclos", "Modestino Rodrigues"),
            ("Jafel Filho", "Bruno Silva"),
            ("Mahammadali Osmanli", "Pavel Andrusca"),
            ("JunYong Park", "Marco Tulio"),
            ("Robert Bryczek", "Anvarbek Daniyalbekov"),  # opener
        ],
        # Off the card per the user (2026-11-30); ufc.com still lists it.
        "removed": [("Serghei Spivac", "Mario Pinto"), ("Israel Adesanya", "Shara Magomedov")],
        "added": {
            # Not on ufc.com yet; weight classes from Sherdog's event page (2026-11-23).
            frozenset({"mateusz rebecki", "elves brener"}): {"weight_class": "Lightweight", "is_title_fight": False},
            frozenset({"luke riley", "gabriel santos"}): {"weight_class": "Featherweight", "is_title_fight": False},
            frozenset({"israel adesanya", "roman kopylov"}): {"weight_class": "Middleweight", "is_title_fight": False},
        },
    },
    "UFC 335": {
        "main_card": 5,
        "order": [
            # Full running order from the user, 2026-12-07 (top of the card first).
            ("Charles Oliveira", "Diego Lopes"),
            ("Alex Pereira", "Sergei Pavlovich"),
            ("Brandon Moreno", "Charles Johnson"),
            ("King Green", "Jared Gordon"),
            ("Damian Pinas", "Chris Ewert"),
            ("Kyler Phillips", "Ethyn Ewing"),  # featured prelim
            ("Chase Hooper", "Chris Padilla"),
            ("Chris Gutierrez", "Cody Haddon"),
            ("Quentin Pasley", "Junior Tafa"),
            ("Jacqueline Cavalcanti", "Michelle Montague"),
            ("Malcolm Wellmaker", "John Yannis"),
            ("Angela Hill", "Shanelle Dyer"),
            ("Roque Conceicao", "Nilson Rojas"),  # opener
        ],
    },
}


def fix_sherdog_fallback(bouts):
    """Sherdog's event page differs from ufc.com in two ways that matter
    (found 2026-10-25, UFC Fight Night 292, before ufc.com split the card):
    it drops "Women's" from women's weight classes -- and the method/round
    model reads that label to pick women's finishing rates -- and it uses
    legal names ("Renato Carneiro" for Renato Moicano). Re-add "Women's" when
    either fighter's last UFC bout was in a women's division, and show our
    UFCStats name unless the two differ only in spacing ("Jeong Yeong Lee")."""
    fights = pd.read_csv(PROCESSED_DIR / "fights.csv", parse_dates=["event_date"]).sort_values("event_date")
    last_wc = {}
    for r in fights.itertuples():
        for fid in (r.fighter_1_id, r.fighter_2_id):
            if isinstance(fid, str):
                last_wc[fid] = r.weightclass
    names = pd.read_csv(PROCESSED_DIR / "fighters.csv").set_index("fighter_id")["name"].to_dict()
    for b in bouts:
        wc = b.get("weight_class") or ""
        ids = [b.get("fighter_a_id"), b.get("fighter_b_id")]
        if wc and not wc.lower().startswith("women's") and any(
                str(last_wc.get(fid, "")).lower().startswith("women's") for fid in ids if fid):
            b["weight_class"] = f"Women's {wc}"
        for side, fid in (("fighter_a_name", ids[0]), ("fighter_b_name", ids[1])):
            ours = names.get(fid)
            if ours and fid not in DISPLAY_NAMES and (
                    normalize_name(ours).replace(" ", "") != normalize_name(b[side]).replace(" ", "")):
                b[side] = ours
    return bouts


def apply_manual_card(event_name, bouts):
    spec = next((v for k, v in MANUAL_CARDS.items() if event_name.startswith(k)), None)
    if spec is None:
        return bouts
    # Alias- and spacing-insensitive, so an order written with Sherdog's names
    # ("Renato Carneiro", "Jeong Yeong Lee") still matches once ufc.com lists
    # the card ("Renato Moicano", "JeongYeong Lee") -- FN 292, 2026-10-26.
    one = lambda n: NAME_ALIASES.get(normalize_name(n), normalize_name(n)).replace(" ", "")
    key = lambda a, b: frozenset({one(a), one(b)})
    by_key = {key(b["fighter_a_name"], b["fighter_b_name"]): b for b in bouts}
    added = {frozenset(map(one, k)): v for k, v in spec.get("added", {}).items()}
    ordered = []
    for a, b in spec["order"]:
        k = key(a, b)
        bout = by_key.pop(k, None)
        if bout is None:
            extra = added.get(k)
            if extra is None:
                print(f"  manual card: {a} vs {b} not on ufc.com and not in 'added' -- skipped")
                continue
            bout = {"fighter_a_name": a, "fighter_b_name": b, "rank_a": None, "rank_b": None, **extra}
        ordered.append(bout)
    removed = {key(a, b) for a, b in spec.get("removed", [])}
    for k, bout in by_key.items():
        if k in removed:
            print(f"  manual card: {bout['fighter_a_name']} vs {bout['fighter_b_name']} removed (off the card per the user)")
            continue
        print(f"  manual card: {bout['fighter_a_name']} vs {bout['fighter_b_name']} is on ufc.com but not in the manual order -- kept last")
        ordered.append(bout)
    n_main = spec["main_card"]
    for i, bout in enumerate(ordered):
        bout["tier"] = ("main_event" if i == 0 else "co_main" if i == 1 else "main_card" if i < n_main
                        else "featured_prelim" if i == n_main else "prelim")
    return ordered


def _is_manual_five_rounds(b):
    key = frozenset({normalize_name(b["fighter_a_name"]), normalize_name(b["fighter_b_name"])})
    return key in MANUAL_FIVE_ROUND_BOUTS


def add_model_predictions(bouts):
    """
    The model's own predicted winner/method/round for each bout, computed
    now (before the card happens) and carried through the last_card.csv
    snapshot -- see export_web_model.py's _last_results_payload() -- so
    "Last Week's Results" can show what the model actually called next to
    what really happened. This is graded against a real prediction made
    ahead of time, not a backtest computed after the fact.

    Uses predict_full_by_id() (not predict_full()'s name-based lookup) --
    match_fighter_ids() above already disambiguated any duplicate-named
    fighters via weight class, and re-resolving by name here could hit
    that same ambiguity again and raise. Only computed for bouts where
    BOTH fighters resolved to a fighter_id -- same "omit, don't guess"
    rule as everything else in this script.
    """
    for b in bouts:
        b["predicted_winner_side"] = None
        b["predicted_method"] = None
        b["predicted_round"] = None
        b["is_five_rounds"] = b.get("tier") == "main_event" or bool(b.get("is_title_fight")) or _is_manual_five_rounds(b)
        if not b.get("fighter_a_id") or not b.get("fighter_b_id"):
            continue
        scheduled_rounds = 5 if b["is_five_rounds"] else 3
        try:
            r = predict_full_by_id(b["fighter_a_id"], b["fighter_b_id"], scheduled_rounds=scheduled_rounds,
                                   weightclass=b.get("weight_class"))
        except SystemExit:
            continue
        top_method = max(r["method"], key=r["method"].get)
        b["predicted_winner_side"] = "a" if r["prob_a_wins"] >= 0.5 else "b"
        b["predicted_method"] = top_method
        if top_method != "dec" and r["round_given_finish"]:
            b["predicted_round"] = max(r["round_given_finish"], key=r["round_given_finish"].get)
    return bouts


def main():
    # Fighter names routinely carry diacritics (Uroš, Błachowicz, ...) that
    # aren't representable in Windows' default cp1252 console encoding --
    # this used to crash the summary print loop below AFTER all the real
    # scraping/writing work had already finished successfully, making a
    # fully-successful run look like a failure. errors="replace" degrades
    # to "?" for anything truly unprintable rather than crashing.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    session = requests.Session()
    event = find_next_event(session)

    source = "sherdog (fallback)"
    bouts = None
    try:
        for ufc_url in find_ufc_com_event_urls(session):
            segments = scrape_card_ufc_com(session, ufc_url, event["event_date"])
            if segments:
                bouts = assign_tiers_ufc(segments)
                source = "ufc.com"
                break
    except requests.RequestException as e:
        print(f"ufc.com fetch failed ({e}), falling back to Sherdog")

    if bouts is None:
        bouts = assign_tiers(scrape_card(session, event["event_url"]))

    bouts = apply_manual_card(event["event_name"], bouts)
    bouts = match_fighter_ids(bouts)
    if source.startswith("sherdog"):
        bouts = fix_sherdog_fallback(bouts)
    bouts = add_model_predictions(bouts)

    rows = []
    for i, b in enumerate(bouts, 1):
        rows.append({**event, "bout_order": i, **b})
    out = pd.DataFrame(rows)
    out_path = PROCESSED_DIR / "upcoming_card.csv"

    # Snapshot the card we're about to replace as "last week's card" BEFORE
    # overwriting it -- by the next time this runs, that event has already
    # happened and fights.csv (refreshed earlier in the same weekly pipeline
    # run, see load_data.py) should already carry its results. This is what
    # export_web_model.py's _last_results_payload() joins against to build
    # the site's "Last Week's Results" section -- no separate results
    # scraper needed, we already have everything both sides of that join
    # need. Only overwrite last_card.csv if there's actually a previous
    # upcoming_card.csv to promote (skip on a from-scratch first run).
    # Also skip if the existing file is already THIS event (a same-week
    # re-run) -- promoting it would clobber last week's real snapshot with
    # this week's not-yet-fought card, emptying "Last Week's Results".
    if out_path.exists():
        prev_event = pd.read_csv(out_path, usecols=["event_url"])["event_url"].iloc[:1].tolist()
        if prev_event != [event["event_url"]]:
            last_card_path = PROCESSED_DIR / "last_card.csv"
            out_path.replace(last_card_path)

    out.to_csv(out_path, index=False)

    matched = sum(1 for b in bouts if b["fighter_a_id"] and b["fighter_b_id"])
    titles = sum(1 for b in bouts if b["is_title_fight"])
    print(f"{event['event_name']} ({event['event_date']}, {event['event_location']})")
    print(f"source: {source}")
    print(f"{len(bouts)} bouts, {matched} fully matched to our fighter data, {titles} title fight(s)")
    for b in bouts:
        tag = "" if (b["fighter_a_id"] and b["fighter_b_id"]) else "  <-- unmatched"
        belt = "  [TITLE]" if b["is_title_fight"] else ""
        print(f"  [{b['tier']:>14}] [{b['weight_class']}] {b['fighter_a_name']} vs {b['fighter_b_name']}{belt}{tag}")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
