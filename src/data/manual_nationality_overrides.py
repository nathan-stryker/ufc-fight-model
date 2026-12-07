"""
Hand-supplied nationality for active fighters that src/data/scrape_nationality.py
couldn't resolve automatically -- Sherdog's own search has no relevance
ranking (a common surname can be 20+ pages deep, confirmed by hand for
"Jon Jones"), and heuristic fixes (name-order reversal, camelCase
splitting) risk silently mismatching people for exactly the ambiguous
Chinese/Korean-style names where getting it wrong is easiest, so this was
done as a direct question-and-answer with the user instead of automated
guessing.

Safe to rerun: only touches the fighters listed below (by exact name),
leaves every scraped row untouched, and is idempotent. Kept as a real,
rerunnable script (not just a one-off shell command) so this data survives
if fighter_nationality.csv is ever regenerated from scratch -- run this
right after scrape_nationality.py in that case.

Run: python -m src.data.manual_nationality_overrides
"""
from pathlib import Path

import pandas as pd

from src.data.fighter_renames import fighter_mask

PROCESSED_DIR = Path(__file__).resolve().parents[2] / "data" / "processed"

# name -> (nationality display name, ISO code)
MANUAL = {
    "Alexandr Romanov": ("Moldova", "MD"),
    "Benoit Saint Denis": ("France", "FR"),
    "Casey O'Neill": ("Australia", "AU"),
    "Dooho Choi": ("South Korea", "KR"),
    "Ian Machado Garry": ("Ireland", "IE"),
    "Jon Jones": ("United States", "US"),
    "Khalil Rountree Jr.": ("United States", "US"),
    "Li Jingliang": ("China", "CN"),
    "Loma Lookboonmee": ("Thailand", "TH"),
    "Loopy Godinez": ("Mexico", "MX"),
    "Marcus Buchecha": ("Brazil", "BR"),
    "Mizuki": ("Japan", "JP"),
    "Ovince Saint Preux": ("United States", "US"),
    "Patricio Pitbull": ("Brazil", "BR"),
    "Paul Craig": ("Scotland", "SCT"),
    "Renato Moicano": ("Brazil", "BR"),
    "Song Kenan": ("China", "CN"),
    "Song Yadong": ("China", "CN"),
    "Waldo Cortes Acosta": ("Dominican Republic", "DO"),
    "Xiong Jingnan": ("China", "CN"),
    "Yan Xiaonan": ("China", "CN"),
    "Zhang Weili": ("China", "CN"),
    "AJ Cunningham": ("United States", "US"),
    "Abdul Rakhman Yakhyaev": ("Turkey", "TR"),
    "Alatengheili": ("China", "CN"),
    "Allen Frye Jr.": ("United States", "US"),
    "Aoriqileng": ("China", "CN"),
    "Ariane da Silva": ("Brazil", "BR"),
    "Ateba Gautier": ("Cameroon", "CM"),
    "Baergeng Jieleyisi": ("Kazakhstan", "KZ"),
    "Benardo Sopaj": ("Albania", "AL"),
    "Bia Mesquita": ("Brazil", "BR"),
    "Billy Ray Goff": ("United States", "US"),
    "CJ Vergara": ("United States", "US"),
    "Cam Rowston": ("Australia", "AU"),
    "ChangHo Lee": ("South Korea", "KR"),
    "Chepe Mariscal": ("United States", "US"),
    "Chris Duncan": ("Scotland", "SCT"),
    "Daria Zhelezniakova": ("Russia", "RU"),
    "Ding Meng": ("China", "CN"),
    "DongHun Choi": ("South Korea", "KR"),
    "Felipe Lima": ("Brazil", "BR"),
    "Feng Xiaocan": ("China", "CN"),
    "Gabe Green": ("United States", "US"),
    "HyunSung Park": ("South Korea", "KR"),
    "JJ Aldrich": ("United States", "US"),
    "JeongYeong Lee": ("South Korea", "KR"),
    "Jesus Aguilar": ("Mexico", "MX"),
    "JooSang Yoo": ("South Korea", "KR"),
    "Jose Daniel Medina": ("Bolivia", "BO"),
    "Jose Delano": ("Brazil", "BR"),
    "Josefine Knutsson": ("Sweden", "SE"),
    "Josh Culibao": ("Australia", "AU"),
    "JunYong Park": ("South Korea", "KR"),
    "Khaos Williams": ("United States", "US"),
    "Kiru Sahota": ("England", "EN"),
    "Levi Rodrigues Jr.": ("Brazil", "BR"),
    "Maheshate": ("China", "CN"),
    "Michael Aswell Jr.": ("United States", "US"),
    "Montse Rendon": ("Mexico", "MX"),
    "Montserrat Conejo Ruiz": ("Mexico", "MX"),
    "Muhammad Naimov": ("Tajikistan", "TJ"),
    "Ollie Schmid": ("New Zealand", "NZ"),
    "Ozzy Diaz": ("United States", "US"),
    "Patchy Mix": ("United States", "US"),
    "Phil Rowe": ("United States", "US"),
    "RJ Harris": ("United States", "US"),
    "Rafael Cerqueira": ("Brazil", "BR"),
    "Ramazan Temirov": ("Uzbekistan", "UZ"),
    "Rongzhu": ("China", "CN"),
    "Sangwook Kim": ("South Korea", "KR"),
    "Seokhyeon Ko": ("South Korea", "KR"),
    "SeungWoo Choi": ("South Korea", "KR"),
    "Shara Magomedov": ("Russia", "RU"),
    "Shem Rock": ("England", "EN"),
    "Shi Ming": ("China", "CN"),
    "SuYoung You": ("South Korea", "KR"),
    "Sulangrangbo": ("China", "CN"),
    "Sumudaerji": ("China", "CN"),
    "Tainara Lisboa": ("Brazil", "BR"),
    "Taiyilake Nueraji": ("China", "CN"),
    "Timmy Cuamba": ("United States", "US"),
    "Tommy Gantt": ("United States", "US"),
    "Tre'ston Vines": ("United States", "US"),
    "Tuco Tokkos": ("England", "EN"),
    "Ty Miller": ("United States", "US"),
    "Viktoriia Dudakova": ("Russia", "RU"),
    "Wang Cong": ("China", "CN"),
    "Wes Schultz": ("United States", "US"),
    "Xiao Long": ("China", "CN"),
    "YiSak Lee": ("South Korea", "KR"),
    "Yizha": ("China", "CN"),
    "Zachary Scroggin": ("United States", "US"),
    "Zhang Mingyang": ("China", "CN"),
    "Zhu Kangjie": ("China", "CN"),
    # Both genuinely multi-national -- confirmed via web search, then a
    # direct question to the user rather than picking one automatically
    # (same policy as every other entry in this file). Vlasto Cepo: born in
    # Serbia; sources described him as now representing Slovakia, which is
    # what the user originally picked -- they later corrected themselves
    # ("vlasto cepo should have a serbian flag i know you asked me before
    # my bad") back to Serbia, so that's the value that sticks. Nina
    # Milosevic: ties to Serbia (birth, IMMAF national team), Sweden (her
    # own stated identity), and Australia (where she trains) -- user chose
    # Serbia.
    "Vlasto Cepo": ("Serbia", "RS"),
    "Nina Milosevic": ("Serbia", "RS"),
    # Sherdog's own itemprop=nationality field says "United States" for him
    # (he fights out of Anchorage, AK) but he was born and raised in Novi
    # Sad, Serbia and is Serbian -- confirmed via web search (Wikipedia,
    # EssentiallySports) after the user flagged the site showing the wrong
    # flag. Not a matching bug (the automated search found the correct
    # Sherdog profile, nickname "The Doctor" matches) -- Sherdog's own data
    # conflates fights-out-of location with nationality here.
    "Uros Medic": ("Serbia", "RS"),
    # Three brand new UFC debut fighters (added to this week's card after
    # ufc.com hadn't posted it yet -- see the upcoming_card.csv patch),
    # never scraped by scrape_nationality.py at all since they weren't on
    # any "active" roster before this card. User-supplied directly, same as
    # every other entry in this file.
    "Marina Spasic": ("Serbia", "RS"),
    "Noah Gugnon": ("France", "FR"),
    "Milos Janicic": ("Montenegro", "ME"),
    # Replaced Max Gimenis as Jovan Leka's opponent (Poppeck stepped in) --
    # another true UFC debut with no prior row here, same as the three above.
    "Alexander Poppeck": ("Germany", "DE"),
    # Replaced Josias Musasa as Mark Vologdin's opponent -- another true
    # UFC debut, same pattern as every other late card change this week.
    "Borislav Nikolic": ("Serbia", "RS"),
    # New card, UFC Fight Night 284 (Gamrot vs. Salkilld) -- three more true
    # UFC debuts with no prior row here, user-supplied directly.
    "Jose Montanha": ("Brazil", "BR"),
    "Jessie Rosas": ("Mexico", "MX"),
    "Richie Miranda": ("United States", "US"),
    # Added to this week's card as the opening (lowest-billed) fight -- both
    # true UFC debuts, per the user. Gigi Canuto in particular didn't even
    # have a fighters.csv row until a fresh pull of the raw UFCStats mirror
    # picked her up (see load_data.py rerun same session).
    "Gigi Canuto": ("Brazil", "BR"),
    "Carol Foro": ("Brazil", "BR"),
    # New card, UFC 330 (Makhachev vs. Garry) -- another true UFC debut with
    # no prior row here, user-supplied directly.
    "Lucas Fernando": ("Brazil", "BR"),
    # Same card -- late addition (Charles Johnson's opponent swap), another
    # true UFC debut, user-supplied directly.
    "Eduardo Henrique": ("Brazil", "BR"),
    # New card, UFC Fight Night 285 (Hernandez vs. Rodrigues) -- four more
    # fighters with no prior row here, user-supplied directly.
    "Terrance Chatman": ("United States", "US"),
    "Anthony Wint": ("United States", "US"),
    "Ryan Kuse": ("United States", "US"),
    "Stan Dorsainvil": ("United States", "US"),
    # New card, UFC Fight Night 286 (Nurmagomedov vs. Song) -- no prior row
    # here, user-supplied directly. Keyed by "Cameron Nelson" (fighters.csv/
    # UFCStats' name) rather than "Cam Nelson" (upcoming_card.csv/UFC.com's
    # display name) since this script's insert-by-name fallback matches
    # against fighters.csv.
    "Cameron Nelson": ("Canada", "CA"),
    # New card, UFC Fight Night 287 (Hooker vs. Parnasse, Paris) -- six more
    # fighters with no prior row here, user-supplied directly. Two of them
    # (Matthieu Duclos, and Muhammad Naimov -- already had a row) also had
    # their upcoming_card.csv display name corrected this same pass ("Matthieu
    # Letho Duclos"/"Muhammadjon Naimov" didn't match fighters.csv at all,
    # leaving both fighter_id unresolved and their bouts unpredictable).
    "Salahdine Parnasse": ("France", "FR"),
    "Delphine Benouaich": ("France", "FR"),
    "Sofia Montenegro": ("Argentina", "AR"),
    "Fabia Sintes": ("Spain", "ES"),
    "Michael Aljarouj": ("France", "FR"),
    "Matthieu Duclos": ("France", "FR"),
    # Added to the UFC Paris card as a short-notice replacement for the
    # injured Mairon Santos (Nathaniel Wood's original opponent) -- a true
    # UFC debut with no prior row here, user-supplied directly.
    "Pavel Andrusca": ("Moldova", "MD"),
    # New card, UFC Fight Night 288 (Noche UFC 4) -- a true UFC debut with
    # no prior row here, user-supplied directly. upcoming_card.csv originally
    # scraped him as plain "Sean King" (no fighters.csv match, unresolved
    # fighter_id) -- corrected to "Sean King III" (fighters.csv's actual name)
    # in the same pass.
    "Sean King III": ("United States", "US"),
    # Sherdog's scraped nationality says "Russia" for him (likely conflating
    # his Dagestan training base with citizenship, same failure mode as the
    # Uros Medic case above) -- he's Armenian, born in Armenia, a point UFC
    # broadcasts themselves regularly note. Flagged directly by the user
    # ahead of UFC 331 (2026-09-14).
    "Arman Tsarukyan": ("Armenia", "AM"),
    # New card, UFC Fight Night 289 (Rosas Jr. vs. Barcelos) -- 4 true UFC
    # debuts with no prior row here (Valesca Machado literally didn't have
    # a fighters.csv row at all as of last week -- her raw UFCStats profile
    # only appeared after this week's mirror refresh) plus Brady Hiestand,
    # a non-debut fighter with a genuine gap. User-supplied directly
    # (2026-09-23). "Tina Black" is Valesca Machado's nickname, not her
    # UFCStats name -- keyed by the real name here, same as every other
    # entry in this file.
    "Brady Hiestand": ("United States", "US"),
    "Valesca Machado": ("Brazil", "BR"),
    "Melissa Amaya": ("United States", "US"),
    "Ilimbek Akylbek Uulu": ("Kyrgyzstan", "KG"),
    "Mehemmedeli Osmanli": ("Azerbaijan", "AZ"),
    # Replaced Mickey Gall on UFC Fight Night 289 (user, 2026-09-24). Born in
    # Miami per both UFC.com and Sherdog.
    "Luis Hernandez": ("United States", "US"),
    # Sherdog lists United States; UFC.com's card lists him under Mexico, and
    # the user confirmed Mexico (2026-09-25).
    "Raul Rosas Jr.": ("Mexico", "MX"),
    # UFC 332 (2026-10-03) debuts, user-supplied directly (2026-09-28).
    "Bruce Whitehead": ("United States", "US"),
    "Lucas Armand": ("United States", "US"),
    "Roberto Soldic": ("Croatia", "HR"),
    # The scraped Sherdog match was a different, Irish Eric Nolan (no UFC
    # fights). The real one (DOB 1997-09-13 = ours, UFC 0-2 vs Susurkaev and
    # Hasanov) is American, as UFC.com's card also lists him. Third element
    # replaces the wrong Sherdog URL. (UFC 332 card audit, 2026-09-28.)
    "Eric Nolan": ("United States", "US", "https://www.sherdog.com/fighter/Eric-Nolan-346419"),
    # Sherdog lists Austria; UFC.com's card lists Morocco -- user chose
    # Morocco (2026-09-29).
    "Ismail Naurdiev": ("Morocco", "MA"),
    # Anthony "The Bully" Romero (UFC 332 debut vs. Marcus McGhee) -- keyed by
    # fighter_id: a different, Canadian Anthony "The Genius" Romero is also in
    # fighters.csv. User-supplied US; Sherdog agrees (2026-10-02).
    "http://ufcstats.com/fighter-details/4419acb81e6f0ea4": ("United States", "US"),
    # UFC Fight Night 291 (Buckley vs. Malott, Edmonton) -- user-supplied
    # directly (2026-10-12). Card fighters booked after the weekly
    # nationality scrape ran, so none had a row yet.
    "Cody Chovancek": ("Canada", "CA"),
    "Steven Koslow": ("United States", "US"),
    "Katlyn Cerminara": ("United States", "US"),
    "Mackenzie Stiller": ("United States", "US"),
    "Javad Mahjoub": ("Canada", "CA"),
    "Joel Faglier": ("United States", "US"),
    "Nick Galanti": ("United States", "US"),
    "Louis Jourdain": ("Canada", "CA"),
    "Cristian Perez": ("Mexico", "MX"),
    # UFC 333 (Volkanovski vs. Evloev) -- user-supplied directly (2026-10-19).
    "Asaf Chopurov": ("Russia", "RU"),
    # Sources disagree; user's call (2026-10-19). Krylov: Sherdog Ukraine vs
    # UFC.com Russia. Magomedov: Sherdog Russia vs UFC.com Germany.
    "Nikita Krylov": ("Ukraine", "UA"),
    "Abus Magomedov": ("Germany", "DE"),
    # UFC Fight Night 292 (Moicano vs. Nolan) -- user-supplied (2026-10-25).
    "Joe Kropschot": ("United States", "US"),
    # The scraped Sherdog match was a different Zach Reese (no UFC fights). The
    # real one is Sherdog's "Zachary Reese" -- same UFC fights as ours (Gandra,
    # Pereira, McVey, ...), also American. (UFC Fight Night 292 audit, 2026-10-26.)
    "Zach Reese": ("United States", "US", "https://www.sherdog.com/fighter/Zachary-Reese-100903"),
    # Sherdog lists United States; UFC.com lists Jamaica (born Kingston) --
    # user chose Jamaica (2026-10-27).
    "Ode Osbourne": ("Jamaica", "JM"),
    # UFC Fight Night 293 (Cortes-Acosta vs. Walker): the nationality scrape
    # found no Sherdog match for these three; links come from the event
    # page's own bouts, nationality from each Sherdog profile (2026-11-02).
    "Gabriel Lorenco": ("Brazil", "BR", "https://www.sherdog.com/fighter/Gabriel-Lourenco-398156"),
    "Marcos Degli": ("Brazil", "BR", "https://www.sherdog.com/fighter/Marcos-Degli-377798"),
    "Jonny Parsons": ("United States", "US", "https://www.sherdog.com/fighter/Jonny-Parsons-65875"),
    # Scraped Sherdog match was a different, American Jose Souza (no UFC
    # fights). The real one (b. 2002-05-23 = ours, beat Meng Ding) is
    # Brazilian, as UFC.com's card also lists him (audit, 2026-11-02).
    "Jose Souza": ("Brazil", "BR", "https://www.sherdog.com/fighter/Jose-Henrique-Souza-362437"),
    # Scraped Sherdog match was a different, Spanish Carlos Calderon. The real
    # one (b. 1996-02-10 = ours, "The Chief") is American; UFC.com lists Los
    # Angeles. Link from the event page (UFC Fight Night 293, 2026-11-05).
    "Carlos Calderon": ("United States", "US", "https://www.sherdog.com/fighter/Carlos-Calderon-247279"),
    # Ours USA vs UFC.com's card Indonesia -- user chose Indonesia (UFC 334, 2026-11-09).
    "Bilal Hasan": ("Indonesia", "ID"),
    # Flyweight Bruno "Bulldog" Silva -- keyed by fighter_id because the
    # middleweight Bruno "Blindado" Silva shares the name, and both rows had
    # been given Blindado's Sherdog page. Link from the UFC Fight Night 295
    # event page (vs. Jafel Filho), 2026-11-23.
    "http://ufcstats.com/fighter-details/294aa73dbf37d281": ("Brazil", "BR", "https://www.sherdog.com/fighter/Bruno-Silva-118601"),
    # Ours Germany (Sherdog) vs UFC.com's card Türkiye -- user chose Türkiye (UFC Fight Night 295, 2026-11-23).
    "Islam Dulatov": ("Turkey", "TR"),
    # UFC 335 debuts that Sherdog lists as "Christopher Ewert" and "Roque
    # Conceicao Moreira Junior"; links from the event page (2026-12-07).
    "Chris Ewert": ("Chile", "CL", "https://www.sherdog.com/fighter/Christopher-Ewert-419404"),
    "Roque Conceicao": ("Brazil", "BR", "https://www.sherdog.com/fighter/Roque-Conceicao-Moreira-Junior-239909"),
    # Ours New Zealand (Sherdog) vs UFC.com's card Australia -- user chose Australia (UFC 335, 2026-12-07).
    "Junior Tafa": ("Australia", "AU"),
}


def main():
    path = PROCESSED_DIR / "fighter_nationality.csv"
    df = pd.read_csv(path)
    before = df["iso_code"].notna().sum()

    # scrape_nationality.py only ever processes the "active" roster (fought
    # within the last ACTIVE_WINDOW_MONTHS) -- a fighter making their actual
    # UFC debut this week has NO row here at all yet, not just a blank
    # iso_code, so a plain update-by-name (the original behavior) would
    # silently no-op for them. Falls back to inserting a brand new row,
    # resolving fighter_id from fighters.csv by exact name (fine here since
    # every name below was confirmed by hand against a specific real
    # fighter, same as the update path already assumes).
    fighters = pd.read_csv(PROCESSED_DIR / "fighters.csv")[["fighter_id", "name"]]

    applied, inserted, not_found = 0, 0, []
    new_rows = []
    for name, entry in MANUAL.items():
        nat, iso = entry[0], entry[1]
        fixed_url = entry[2] if len(entry) > 2 else None
        mask = fighter_mask(df, name)  # name, or fighter_id for same-name pairs
        if mask.any():
            df.loc[mask, "nationality"] = nat
            df.loc[mask, "iso_code"] = iso
            if fixed_url:
                df.loc[mask, "sherdog_url"] = fixed_url
                applied += 1
                continue
            # Keep a real Sherdog URL if one was scraped -- src/audit_card.py
            # uses it to check the fighter's record/DOB.
            has_url = df.loc[mask, "sherdog_url"].astype(str).str.startswith("http")
            df.loc[mask & ~has_url.reindex(df.index, fill_value=False), "sherdog_url"] = "manual"
            applied += 1
            continue
        fmatch = fighters[fighter_mask(fighters, name)]
        if fmatch.empty:
            not_found.append(name)
            continue
        if (df["fighter_id"] == fmatch.iloc[0]["fighter_id"]).any():  # renamed; row exists under the new name
            m = df["fighter_id"] == fmatch.iloc[0]["fighter_id"]
            df.loc[m, "nationality"], df.loc[m, "iso_code"] = nat, iso
            applied += 1
            continue
        new_rows.append({
            "fighter_id": fmatch.iloc[0]["fighter_id"], "name": fmatch.iloc[0]["name"],
            "sherdog_url": "manual", "nationality": nat, "iso_code": iso,
        })
        inserted += 1

    if new_rows:
        df = pd.concat([df, pd.DataFrame(new_rows)], ignore_index=True)

    after = df["iso_code"].notna().sum()
    df.to_csv(path, index=False)
    print(f"updated {applied} existing row(s), inserted {inserted} new row(s) "
          f"(not found in fighters.csv at all: {not_found})")
    print(f"matched: {before} -> {after} / {len(df)}")


if __name__ == "__main__":
    main()
