"""Collects headlines from public news feeds and writes site/news.json.
Uses only Python's standard library. No AI and no accounts.
Stories reported by more outlets rank higher. To add or remove a news source, edit FEEDS."""
import html, json, math, os, re, sys, unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "site", "news.json")
FEEDS = {
    "world": [
        ("BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
        ("The Guardian", "https://www.theguardian.com/world/rss"),
        ("DW", "https://rss.dw.com/rdf/rss-en-world"),
        ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml"),
        ("NPR", "https://feeds.npr.org/1004/rss.xml"),
        ("Sky News", "https://feeds.skynews.com/feeds/rss/world.xml"),
        ("CBS News", "https://www.cbsnews.com/latest/rss/world"),
        ("UN News", "https://news.un.org/feed/subscribe/en/news/all/rss.xml"),
    ],
    "costa-rica": [
        ("La Nación", "https://www.nacion.com/arc/outboundfeeds/rss/?outputType=xml"),
        ("Delfino.cr", "https://delfino.cr/feed"),
        ("Semanario Universidad", "https://semanariouniversidad.com/feed/"),
        ("Monumental", "https://www.monumental.co.cr/feed/"),
        ("El Observador", "https://observador.cr/feed/"),
        ("The Tico Times", "https://ticotimes.net/feed"),
    ],
}
HOURS = {"world": 36, "costa-rica": 48}
STORIES, BRIEFS = 8, 8

STOP = set("""a an the of in on at to for from by with and or but as is are was were be been it its this that after before over
under into out up down new says said say will would could may has have had not no more most than about amid against his her their he she they
who what why how when where which while during live update updates news latest watch video day days week year years us first two three
el la los las un una unos unas de del al en y o u que se su sus por para con sin sobre entre es son fue ser ha han como mas ya lo le les
tras ante desde hasta este esta estos estas costa rica costarricense anos ano dias dia segun""".split())
SKIP = re.compile(r"/(sport|sports|deportes|puro-deporte|football|soccer|tennis|cricket|opinion|opinions|commentisfree|lifeandstyle|"
                  r"music|film|culture|entertainment|entretenimiento|farandula|viva|revista|blogs?|podcasts?|travel|horoscopo|video|videos|"
                  r"program|gallery|ancla|el-explicador)/", re.I)
SKIP_TITLE = re.compile(r"\b(podcast|quiz|crossword|horóscopo|lotería|chances|in pictures|letters|recipe|receta|world cup|champions league|"
                        r"premier league|open tennis|saprissa|alajuelense|herediano|futbol|fútbol|soccer|football|selección nacional)\b", re.I)
FOREIGN = re.compile(r"\b(EE\.? ?UU|Estados Unidos|Trump|Rusia|Ucrania|Irán|Israel|Gaza|China|España|México|Venezuela|Cuba|Argentina|Iran|Ukraine|Russia)\b", re.I)
WEIGHTY = re.compile(r"\b(war|guerra|attack\w*|strikes?|ceasefire|killed|dead|deaths|muert\w+|missile\w*|troops|invasion|nuclear|sanctions|"
                     r"famine|hunger|earthquake|terremoto|sismo|flood\w*|inundacion\w*|hurricane|huracán|emergenc\w+|outbreak|epidemic|"
                     r"election\w*|eleccion\w*|referend\w+|referéndum|president\w*|gobierno|congress|asamblea|diputad\w+|court|corte|ley|"
                     r"economy|economía|inflation|empleo\w*|despid\w+|jobs|desempleo|summit|united nations|oij|fiscal\w*|homicid\w+|ccss|salud|agua)\b", re.I)
TOPICS = [
    ("Disaster", r"\b(?:earthquake|terremoto|sismo|temblor|flood|inundaci|hurricane|huracán|cyclone|volcan|volcán|wildfire|landslide|deslizamiento|storm|tormenta|tsunami)"),
    ("Conflict", r"\b(?:war|guerra|missile|troops|airstrike|ceasefire|military|drone|shelling|hostage|militant|rebels|invasion|peacekeeper)"),
    ("Humanitarian", r"\b(?:famine|hunger|refugee|refugiad|migrant|humanitarian|aid\b)"),
    ("Health", r"\b(?:health|salud|hospital|ccss|virus|outbreak|disease|enfermedad|vaccin|vacuna|malaria|dengue|cancer)"),
    ("Crime and justice", r"\b(?:police|policía|oij|murder|homicid|arrest|detenid|narco|drug|droga|court|corte suprema|corte plena|judge|juez|fiscal|trial|juicio|robo|estafa)"),
    ("Climate and nature", r"\b(?:climate|clima|environment|ambient|wildlife|forest|bosque|pollution|contamina|whale|turtle|tortuga|minería|mining|drought|sequía|lluvia)"),
    ("Economy", r"\b(?:econom|despid|trabajador|empresa|fábrica|inflation|inflación|trade|tariff|arancel|jobs|empleo|market|(?<!west )bank|banco|dólar|colón|prices|precio|tourism|turis|oil|budget|presupuesto|peaje)"),
    ("Politics", r"\b(?:president|minister|ministr|election|eleccion|parliament|congres|asamblea|diputad|vote|voto|government|gobierno|party|partido|senate|referend)"),
]
ALIASES = {  # words in a headline -> map position
    "United States": ["U.S.", "US", "Washington", "Trump", "White House", "Pentagon", "American"], "United Kingdom": ["UK", "Britain", "British", "London", "England", "Scotland"],
    "Russia": ["Russian", "Moscow", "Putin", "Kremlin"], "Ukraine": ["Ukrainian", "Kyiv", "Zelensky", "Zelenskyy", "Kharkiv", "Odesa"],
    "Iran": ["Iranian", "Tehran", "Hormuz"], "Israel": ["Israeli", "Jerusalem", "Tel Aviv"], "Palestine": ["Gaza", "West Bank", "Palestinian", "Hamas"],
    "China": ["Chinese", "Beijing", "Xi Jinping"], "Germany": ["German", "Berlin"], "France": ["French", "Paris", "Macron"], "Spain": ["Spanish", "Madrid"],
    "Italy": ["Italian", "Rome"], "India": ["Indian", "Delhi", "Modi"], "Pakistan": ["Pakistani", "Islamabad"], "Japan": ["Japanese", "Tokyo"],
    "South Korea": ["South Korean", "Seoul"], "North Korea": ["North Korean", "Pyongyang", "Kim Jong Un"], "Syria": ["Syrian", "Damascus"],
    "Lebanon": ["Lebanese", "Beirut", "Hezbollah"], "Yemen": ["Yemeni", "Houthi", "Houthis"], "Saudi Arabia": ["Saudi", "Riyadh"], "Turkey": ["Turkish", "Ankara", "Erdogan", "Türkiye"],
    "Sudan": ["Sudanese", "Darfur", "Khartoum"], "S. Sudan": ["South Sudan"], "Dem. Rep. Congo": ["Congo", "DRC", "Kinshasa"], "Central African Rep.": ["Central African Republic"],
    "Nigeria": ["Nigerian"], "Ethiopia": ["Ethiopian"], "Somalia": ["Somali"], "Kenya": ["Kenyan"], "South Africa": ["South African"], "Egypt": ["Egyptian", "Cairo"],
    "Brazil": ["Brazilian", "Lula", "São Paulo"], "Mexico": ["Mexican"], "Venezuela": ["Venezuelan", "Caracas"], "Colombia": ["Colombian", "Bogotá"], "Argentina": ["Argentine", "Milei"],
    "Cuba": ["Cuban", "Havana", "Guantánamo", "Guantanamo"], "Haiti": ["Haitian"], "Canada": ["Canadian"], "Australia": ["Australian", "Sydney"], "Philippines": ["Philippine", "Manila"],
    "Taiwan": ["Taiwanese", "Taipei"], "Myanmar": ["Burma"], "Indonesia": ["Indonesian"], "Afghanistan": ["Afghan", "Taliban", "Kabul"], "Iraq": ["Iraqi", "Baghdad"],
    "Poland": ["Polish", "Warsaw"], "Hungary": ["Hungarian"], "Serbia": ["Serbian", "Belgrade"], "Greece": ["Greek", "Athens"], "Nepal": ["Nepali", "Nepalese"],
    "Belgium": ["Brussels", "European Union", "EU", "Nato", "NATO"], "Switzerland": ["Swiss", "Geneva"], "Czechia": ["Czech"], "Nicaragua": ["Nicaraguan", "Ortega"],
    "Denmark": ["Danish"], "Netherlands": ["Dutch"], "Sweden": ["Swedish"], "Bosnia and Herz.": ["Bosnia"], "United Arab Emirates": ["UAE", "Dubai"],
}
CR = {"San José": (9.93, -84.08), "Limón": (9.99, -83.04), "Puntarenas": (9.98, -84.83), "Alajuela": (10.02, -84.21), "Heredia": (10.0, -84.12), "Cartago": (9.86, -83.92),
      "Guanacaste": (10.5, -85.4), "Liberia": (10.63, -85.44), "Nicoya": (10.14, -85.45), "Santa Cruz": (10.26, -85.59), "Tamarindo": (10.3, -85.84), "Papagayo": (10.63, -85.65),
      "San Carlos": (10.33, -84.43), "Crucitas": (10.86, -84.37), "Los Chiles": (11.03, -84.72), "Upala": (10.9, -85.02), "Sarapiquí": (10.45, -84.0), "Guápiles": (10.21, -83.79),
      "Siquirres": (10.1, -83.51), "Matina": (10.08, -83.29), "Talamanca": (9.62, -82.85), "Puerto Viejo": (9.66, -82.75), "Tortuguero": (10.54, -83.5), "Turrialba": (9.9, -83.68),
      "Pérez Zeledón": (9.37, -83.7), "Cerro de la Muerte": (9.57, -83.75), "Quepos": (9.43, -84.16), "Manuel Antonio": (9.39, -84.14), "Jacó": (9.61, -84.63), "Garabito": (9.65, -84.6),
      "Osa": (8.96, -83.5), "Corcovado": (8.54, -83.57), "Golfito": (8.64, -83.17), "Corredores": (8.53, -82.94), "Buenos Aires": (9.17, -83.33), "Monteverde": (10.3, -84.82),
      "Caldera": (9.91, -84.72), "Escazú": (9.92, -84.14), "Desamparados": (9.9, -84.06), "Poás": (10.2, -84.23), "San Ramón": (10.09, -84.47), "Grecia": (10.07, -84.31),
      "Moín": (10.0, -83.08), "Nosara": (9.98, -85.65), "Curridabat": (9.91, -84.03), "Paso Canoas": (8.53, -82.84), "Peñas Blancas": (11.21, -85.61)}


def plain(text):
    """Feed text -> one clean line. Tags are removed, and the page escapes the rest."""
    text = html.unescape(re.sub(r"<[^>]*>", " ", html.unescape(text or "")))
    text = re.sub(r"(The post|La entrada|El cargo)\b.*?(appeared first on|apareció primero|se publicó primero).*$", "", text, flags=re.S)
    text = re.sub(r"(Leer más|Read more|Continue reading|Seguir leyendo).*$", "", text, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"\s*\[?(…|\.\.\.)\]?\s*$", "…", text)).strip()


def shorten(text, limit=230):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(". "), cut.rfind("? "))
    return cut[:stop + 1] if stop > 90 else cut[:cut.rfind(" ")].rstrip(",;:") + "…"


def when(text):
    text = (text or "").strip()
    for read in (parsedate_to_datetime, lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))):
        try:
            d = read(text)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except (ValueError, TypeError, IndexError):
            pass
    return None


def parse(outlet, data):
    items = []
    for node in ET.fromstring(data).iter():
        if node.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f = {}
        for child in node:
            name = child.tag.split("}")[-1]
            value = child.text or (child.get("href") if name == "link" else "") or ""
            if value.strip():
                f.setdefault(name, value)
        title, link = plain(f.get("title")), (f.get("link") or "").strip()
        date = when(f.get("pubDate") or f.get("date") or f.get("published") or f.get("updated"))
        link = re.sub(r"^http://", "https://", link)
        if not title or not date or not link.startswith("https://") or SKIP.search(link) or SKIP_TITLE.search(title):
            continue
        text = plain(f.get("description") or f.get("summary"))
        items.append({"outlet": outlet, "title": title, "text": "" if text == title else shorten(text), "url": link, "date": date, "rank": len(items)})
    return items


def fetch(feed):
    outlet, url = feed
    try:
        with urlopen(Request(url, headers={"User-Agent": "WorldBrief/1.0 (personal news page)"}), timeout=25) as r:
            items = parse(outlet, r.read(8_000_000))
        print(f"  {outlet}: {len(items)} items")
        return items
    except Exception as e:  # one broken feed must never stop the others
        print(f"  {outlet}: skipped ({type(e).__name__}: {e})")
        return []


def words(text):
    text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return [w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z0-9]{3,}", text) if w not in STOP]


def group(items):
    """Put reports of the same event together by the uncommon words they share."""
    for i in items:
        i["bag"] = Counter(words(i["title"]) * 2 + words(i["text"]))
    seen = Counter(w for i in items for w in i["bag"])
    for i in items:
        v = {w: (1 + math.log(n)) * math.log(1 + len(items) / seen[w]) for w, n in i["bag"].items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        i["vec"] = {w: x / size for w, x in v.items()}
    groups = []
    for i in sorted(items, key=lambda x: x["date"], reverse=True):
        best, top = None, 0.24
        for g in groups:
            like = sum(sum(x * o["vec"].get(w, 0) for w, x in i["vec"].items()) for o in g) / len(g)
            if like > top:
                best, top = g, like
        if best is None:
            groups.append([i])
        else:
            best.append(i)
    return groups


def locate(page, title, text):
    table = CR if page == "costa-rica" else PLACES
    for source in (title, text):
        hits = [(m.start(), -len(n), n) for n in table if (m := re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", source))]
        if hits:
            name = min(hits)[2]
            return (name, *table[name]) if page == "costa-rica" else table[name]
    return None


def topic_of(lead, g):
    everything = " ".join(i["title"] + " " + i["text"] for i in g[:4])
    return next((n for text in (lead["title"], everything) for n, p in TOPICS if re.search(p, text, re.I)), "General")


def build(page, now):
    print(page)
    with ThreadPoolExecutor(6) as pool:
        raw = [i for items in pool.map(fetch, FEEDS[page]) for i in items]
    items, urls = [], set()
    for i in raw:
        if i["url"] not in urls and timedelta(hours=-1) < now - i["date"] < timedelta(hours=HOURS[page]):
            urls.add(i["url"])
            items.append(i)
    # How many outlets have any headline about each place: a big crisis is often covered from many angles
    covered = {}
    for i in items:
        spot = locate(page, i["title"], "")
        if spot:
            covered.setdefault(spot[0], set()).add(i["outlet"])
    ranked = []
    for g in group(items):
        newest = max(i["date"] for i in g)
        outlets = {i["outlet"] for i in g}
        weighty = len(set(m.lower() for i in g for m in WEIGHTY.findall(i["title"] + " " + i["text"])))
        score = 3 * (len(outlets) - 1) + 0.25 * min(len(g), 6) + min(weighty, 4) * 0.5 \
            + max(0, 1.5 - min(i["rank"] for i in g) * 0.15) - (now - newest).total_seconds() / 3600 / 14
        # lead with a report that has a description and sits high in its own outlet's feed
        lead = min(g, key=lambda i: (not i["text"], i["rank"]))
        spot = locate(page, lead["title"], lead["text"])
        if page == "world" and spot and topic_of(lead, g) in ("Conflict", "Humanitarian", "Disaster"):
            score += 1.1 * min(len(covered.get(spot[0], ())), 6)
        if page == "costa-rica" and FOREIGN.search(lead["title"]) and not re.search(r"costa rica|tico", lead["title"], re.I):
            score -= 5
        ranked.append((score, g, lead, newest, spot))
    ranked.sort(key=lambda r: r[0], reverse=True)
    # at most two top stories about the same place, so one subject cannot fill the page
    top, rest, used_places = [], [], Counter()
    for r in ranked:
        place = r[4][0] if r[4] and page == "world" else None
        if len(top) < STORIES and (not place or used_places[place] < 2):
            used_places[place] += 1
            top.append(r)
        else:
            rest.append(r)
    ranked = top + rest
    stories = []
    for _, g, lead, newest, spot in ranked[:STORIES + BRIEFS]:
        others, used = [], {lead["outlet"]}
        for i in sorted(g, key=lambda i: i["rank"]):
            if i["outlet"] not in used:
                used.add(i["outlet"])
                others.append({"outlet": i["outlet"], "title": i["title"], "url": i["url"]})
        stories.append({"title": lead["title"], "text": lead["text"], "outlet": lead["outlet"], "url": lead["url"], "date": newest.isoformat(timespec="minutes"),
                        "topic": topic_of(lead, g),
                        "others": others[:4], **({"place": spot[0], "lat": spot[1], "lon": spot[2]} if spot else {})})
    return {"updated": now.isoformat(timespec="minutes"), "outlets": sorted({i["outlet"] for i in items}),
            "stories": stories[:STORIES], "briefs": stories[STORIES:]}


with open(os.path.join(HERE, "countries.json"), encoding="utf-8") as f:
    COUNTRIES = json.load(f)
NICE = {"United States of America": "United States", "S. Sudan": "South Sudan", "Dem. Rep. Congo": "DR Congo", "Central African Rep.": "Central African Republic", "Bosnia and Herz.": "Bosnia"}
PLACES = {}
for name, (lat, lon) in COUNTRIES.items():
    nice = NICE.get(name, name)
    for word in {name, nice, *ALIASES.get(name, []), *ALIASES.get(nice, [])}:
        PLACES[word] = (nice, lat, lon)


def main():
    now = datetime.now(timezone.utc)
    try:
        with open(OUT, encoding="utf-8") as f:
            result = json.load(f)
    except (OSError, ValueError):
        result = {}
    fresh = 0
    for page in FEEDS:
        edition = build(page, now)
        if len(edition["stories"]) >= 4:  # otherwise keep the previous edition, with its own older time
            result[page] = edition
            fresh += 1
    if not fresh:
        sys.exit("No news source could be reached.")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
