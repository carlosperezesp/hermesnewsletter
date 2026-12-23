#!/usr/bin/env python3
"""Dardos (PDC): leyendas, ranking y torneos por datos REALES descargados.

- Leyendas: recuento AUTOMÁTICO de títulos mundiales (PDC + BDO) desde Wikipedia.
- Ranking de forma: el Order of Merit oficial, parseado de Wikipedia (nombre,
  país y dinero); el Nivel se deriva del dinero (escala raíz cuadrada, para que
  la barra no aplaste a todos bajo el nº1). Las edades salen del `bday` de la
  página de cada jugador (cacheadas).
- Torneos: las fichas de Wikipedia de los majors de la temporada (fechas,
  campeón, sede), con último/próximo decidido por la fecha de hoy. Un torneo
  en juego lleva inPlay=true.

Los metadatos descriptivos de las leyendas (era, frase) son estables y curados;
todo lo que ordena y puntúa es fehaciente y automático.
"""
from __future__ import annotations
import json, re, html, time, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "darts_data.js"
CACHE = ROOT / ".sports_cache"; CACHE.mkdir(exist_ok=True)

CC2 = {"ENG": "gb-eng", "SCO": "gb-sct", "WAL": "gb-wls", "NIR": "gb-nir",
       "NED": "nl", "AUS": "au", "BEL": "be", "GER": "de", "AUT": "at", "CAN": "ca",
       "USA": "us", "IRL": "ie", "POL": "pl", "LAT": "lv", "LTU": "lt", "JPN": "jp",
       "PHI": "ph", "CZE": "cz", "POR": "pt", "ESP": "es", "SWE": "se", "DEN": "dk"}
COLORS = {"ENG": "#CE1124", "SCO": "#005EB8", "WAL": "#C8102E", "NIR": "#009A44",
          "NED": "#AE1C28", "AUS": "#00008B", "BEL": "#000000", "GER": "#000000",
          "AUT": "#ED2939", "CAN": "#FF0000", "USA": "#B22234", "IRL": "#169B62"}
# País (nombre Wikipedia) → cc3, para las banderas del Order of Merit.
COUNTRY_CC3 = {"England": "ENG", "Scotland": "SCO", "Wales": "WAL", "Northern Ireland": "NIR",
               "Netherlands": "NED", "Australia": "AUS", "Belgium": "BEL", "Germany": "GER",
               "Austria": "AUT", "Canada": "CAN", "United States": "USA",
               "Republic of Ireland": "IRL", "Ireland": "IRL", "Poland": "POL",
               "Latvia": "LAT", "Lithuania": "LTU", "Japan": "JPN", "Philippines": "PHI",
               "Czech Republic": "CZE", "Portugal": "POR", "Spain": "ESP",
               "Sweden": "SWE", "Denmark": "DEN"}
_COUNTRIES = set(COUNTRY_CC3) | {"Finland", "Gibraltar"}

WORLD_SOURCES = ["https://en.wikipedia.org/wiki/PDC_World_Darts_Championship",
                 "https://en.wikipedia.org/wiki/BDO_World_Darts_Championship"]
OOM_PAGE = "PDC Order of Merit"
RANK_SIZE = 10      # tamaño del ranking de forma mostrado
ACTIVE_POOL = 64    # "en activo" (chapa verde) = estar en el top de esto del OoM
AGE_CUTOFF = 23     # cantera: los del ranking con esta edad o menos

# Los majors de cada temporada: patrón de título de la ficha de Wikipedia + nivel.
# El año se rellena solo (año pasado, este y el que viene), así no hay que tocar nada.
EVENT_FORMS = [
    ("{y} PDC World Darts Championship", "Mundial"),
    ("{y} World Matchplay", "Major televisado"),
    ("{y} World Grand Prix (darts)", "Major televisado"),
    ("{y} Grand Slam of Darts", "Major televisado"),
    ("{y} Players Championship Finals", "Major televisado"),
]

MONTHS = {m: i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"])}


def flag(c): x = CC2.get(c, ""); return f"https://flagcdn.com/24x18/{x}.png" if x else ""
def _slug(n): return re.sub(r"[^a-z0-9]+", "_", n.lower()).strip("_")
def _base(name, c):
    col = COLORS.get(c, "#4A4745")
    return {"id": _slug(name), "name": name, "country": c, "logo": flag(c),
            "colors": {"primary": col, "secondary": "#FFFFFF"}}


def _wiki(title: str, ttl_h: float = 12.0) -> str:
    """HTML de un artículo de Wikipedia, cacheado. '' si no existe (también se cachea)."""
    key = CACHE / ("wiki_" + _slug(title))
    if key.exists() and (time.time() - key.stat().st_mtime) / 3600 < ttl_h:
        return key.read_text()
    url = "https://en.wikipedia.org/wiki/" + urllib.request.quote(title.replace(" ", "_"))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Hermes/1.0 (data pipeline)"})
        text = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        text = "" if e.code == 404 else (key.read_text() if key.exists() else "")
        if e.code != 404:
            print(f"[WARN] wiki {title}: {e}")
            return text
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] wiki {title}: {e}")
        return key.read_text() if key.exists() else ""
    key.write_text(text)
    return text


# ── Palmarés mundial (PDC + BDO), igual que siempre ─────────────────────────

def _parse_champions(page_html: str) -> dict:
    from collections import Counter
    counts = Counter()
    for t in re.findall(r"<table[^>]*wikitable[^>]*>.*?</table>", page_html, re.S):
        if "unner" not in t:
            continue
        for row in re.findall(r"<tr[^>]*>.*?</tr>", t, re.S):
            if not re.search(r">\s*(19|20)\d{2}\b", row):
                continue
            names = [html.unescape(m).split(" (")[0].strip() for m in re.findall(r'title="([^"]+)"', row)]
            win = [n for n in names if n and not n[0].isdigit() and n not in _COUNTRIES and len(n) > 3]
            if win:
                counts[win[0]] += 1
        break
    return dict(counts)


def fetch_world_titles(ttl_h: float = 24.0) -> dict:
    cache = CACHE / "darts_world_titles.json"
    if cache.exists() and (time.time() - cache.stat().st_mtime) / 3600 < ttl_h:
        return json.loads(cache.read_text())
    from collections import Counter
    total = Counter()
    ok = False
    for url in WORLD_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Hermes/1.0 (data pipeline)"})
            h = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
            total.update(_parse_champions(h)); ok = True
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] darts fetch {url}: {e}")
    if ok:
        cache.write_text(json.dumps(dict(total), ensure_ascii=False))
        return dict(total)
    if cache.exists():
        return json.loads(cache.read_text())
    return {}


# ── Order of Merit (ranking de forma oficial) ────────────────────────────────

def fetch_order_of_merit() -> list[dict]:
    """[{rank, name, country, money}] del Order of Merit de Wikipedia (top 64)."""
    h = _wiki(OOM_PAGE)
    out = []
    for t in re.findall(r"<table[^>]*wikitable[^>]*>.*?</table>", h, re.S):
        if "Earnings" not in t:
            continue
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
            if len(cells) < 4:
                continue
            rank_txt = re.sub(r"<[^>]+>", "", cells[0]).strip()
            if not rank_txt.isdigit():
                continue
            titles = [html.unescape(m) for m in re.findall(r'title="([^"]+)"', cells[2])]
            country = next((COUNTRY_CC3[x] for x in titles if x in COUNTRY_CC3), "")
            name = next((x for x in titles if x not in COUNTRY_CC3 and not x.startswith("File:")), "")
            money_m = re.search(r"£\s*([\d,]+)", re.sub(r"<[^>]+>", "", cells[3]))
            if not name or not money_m:
                continue
            out.append({"rank": int(rank_txt), "name": name.split(" (")[0].strip(),
                        "wiki": name, "country": country,
                        "money": int(money_m.group(1).replace(",", ""))})
        if len(out) >= ACTIVE_POOL:
            break
    out.sort(key=lambda p: p["rank"])
    return out[:ACTIVE_POOL]


def fetch_age(name: str) -> int | None:
    """Edad desde el <span class="bday"> de la página del jugador (cache 7 días)."""
    h = _wiki(name, ttl_h=24 * 7)
    m = re.search(r'class="bday">(\d{4})-(\d{2})-(\d{2})<', h)
    if not m:
        return None
    y, mo, d = map(int, m.groups())
    today = date.today()
    return today.year - y - ((today.month, today.day) < (mo, d))


# ── Torneos (fichas de Wikipedia, último/próximo por fecha) ──────────────────

def _parse_dates(txt: str):
    m = re.search(r"(\d{4}-\d{2}-\d{2}).*?(\d{4}-\d{2}-\d{2})", txt, re.S)
    if m:
        return date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
    m = re.search(r"(\d{1,2})\s+([A-Z][a-z]+)\s+(\d{4})\s*[–\-]\s*(\d{1,2})\s+([A-Z][a-z]+)\s+(\d{4})", txt)
    if m:
        d1, m1, y1, d2, m2, y2 = m.groups()
        return date(int(y1), MONTHS[m1], int(d1)), date(int(y2), MONTHS[m2], int(d2))
    m = re.search(r"(\d{1,2})\s+([A-Z][a-z]+)\s*[–\-]\s*(\d{1,2})\s+([A-Z][a-z]+)\s+(\d{4})", txt)
    if m:
        d1, m1, d2, m2, y = m.groups()
        return date(int(y), MONTHS[m1], int(d1)), date(int(y), MONTHS[m2], int(d2))
    m = re.search(r"(\d{1,2})\s*[–\-]\s*(\d{1,2})\s+([A-Z][a-z]+)\s+(\d{4})", txt)
    if m:
        d1, d2, mo, y = m.groups()
        return date(int(y), MONTHS[mo], int(d1)), date(int(y), MONTHS[mo], int(d2))
    return None, None


def _row(ib: str, header_re: str) -> str:
    # El valor puede ir en la misma fila (Dates) o en la fila siguiente
    # (Champion(s) como infobox-header): capturar hasta el próximo <th>.
    m = re.search(r">" + header_re + r"</th>(.*?)(?=<th|</table>)", ib, re.S)
    return m.group(1) if m else ""


def _first_person(cell_html: str) -> str:
    for t in re.findall(r'title="([^"]+)"', cell_html):
        t = html.unescape(t)
        if t not in COUNTRY_CC3 and not t.startswith("File:") and len(t) > 3 and not t[0].isdigit():
            return t.split(" (")[0].strip()
    return ""


def fetch_event(title: str, level: str) -> dict | None:
    h = _wiki(title)
    if not h:
        return None
    m = re.search(r'<table class="infobox[^"]*".*?</table>', h, re.S)
    if not m:
        return None
    ib = re.sub(r"<style.*?</style>", "", m.group(0), flags=re.S)
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _row(ib, "Dates?")))
    start, end = _parse_dates(plain)
    if not start:
        return None
    champ_cell = _row(ib, r"(?:Champion(?:\(s\))?|Winner)")
    champion = _first_person(champ_cell)
    cc = ""
    if champion:
        mcc = re.search(r"\(\s*([A-Z]{3})\s*\)", re.sub(r"<[^>]+>", " ", champ_cell))
        cc = mcc.group(1) if mcc else ""
    defending = _first_person(_row(ib, "Defending champion"))
    loc = re.sub(r"<[^>]+>", " ", _row(ib, "(?:Location|City)"))
    loc = re.sub(r"\s+", " ", loc).strip().split(",")[0].strip()
    # El nombre visible: sin patrocinador (el título del artículo, sin el año delante)
    name = re.sub(r"^\d{4}(/\d{2})?\s+", "", title).replace(" (darts)", "")
    return {"name": name, "level": level, "location": loc, "start": start, "end": end,
            "champion": champion, "champion_cc": cc, "defending": defending, "form": title[5:]}


def fetch_events() -> list[dict]:
    today = date.today()
    events = []
    for y in (today.year - 1, today.year, today.year + 1):
        for form, level in EVENT_FORMS:
            ev = fetch_event(form.format(y=y), level)
            if ev:
                events.append(ev)
    return events


def pick_tournaments(events: list[dict], favorites: list[dict]):
    today = date.today()
    finished = [e for e in events if e["champion"] and e["end"] < today]
    upcoming = [e for e in events if e["end"] >= today]
    last = max(finished, key=lambda e: e["end"], default=None)
    nxt = min(upcoming, key=lambda e: e["start"], default=None)
    LAST = NEXT = None
    if last:
        LAST = {"name": last["name"], "level": last["level"], "location": last["location"],
                "endLabel": last["end"].strftime("%d %b %Y"),
                "champions": [{**_base(last["champion"], last["champion_cc"]), "discipline": "Individual"}]}
    if nxt:
        defending = nxt["defending"]
        if not defending:
            prev = [e for e in finished if e["form"] == nxt["form"]]
            if prev:
                defending = max(prev, key=lambda e: e["end"])["champion"]
        NEXT = {"name": nxt["name"], "level": nxt["level"], "location": nxt["location"],
                "startLabel": nxt["start"].strftime("%d %b"), "endLabel": nxt["end"].strftime("%d %b"),
                "daysToStart": max(0, (nxt["start"] - today).days),
                "inPlay": nxt["start"] <= today, "defending": defending,
                "favorites": [_base(p["name"], p["country"]) for p in favorites[:5]]}
    return LAST, NEXT


# ── Metadatos estables de las leyendas (los TÍTULOS vienen del fetch) ────────
LEGEND_META = {
    "Phil Taylor": ("ENG", "1990-2018", "'The Power': un dominio que jamás se repetirá."),
    "Raymond van Barneveld": ("NED", "1998-2019", "Cinco Mundiales entre BDO y PDC; ídolo de masas."),
    "Eric Bristow": ("ENG", "1980-1986", "'Crafty Cockney': la primera superestrella del dardo."),
    "John Lowe": ("ENG", "1979-1993", "Tres Mundiales en tres décadas distintas."),
    "Michael van Gerwen": ("NED", "2013-presente", "'Mighty Mike': la máquina más consistente de la era moderna."),
    "John Part": ("CAN", "1994-2008", "Primer campeón mundial no británico."),
    "Martin Adams": ("ENG", "2007-2011", "'Wolfie': el gran referente del BDO."),
    "Glen Durrant": ("ENG", "2017-2019", "Triple campeón BDO consecutivo."),
    "Dennis Priestley": ("ENG", "1991-1997", "El primer campeón de la era PDC."),
    "Adrian Lewis": ("ENG", "2011-2012", "'Jackpot': bicampeón mundial consecutivo."),
    "Gary Anderson": ("SCO", "2015-2016", "'The Flying Scotsman': dos Mundiales seguidos."),
    "Peter Wright": ("SCO", "2020-2022", "'Snakebite': colorido y letal en su mejor momento."),
    "Luke Humphries": ("ENG", "2024-presente", "'Cool Hand Luke': la nueva referencia del circuito."),
    "Luke Littler": ("ENG", "2025-presente", "Fenómeno adolescente que revolucionó el deporte."),
    "Bob Anderson": ("ENG", "1988", "Campeón del mundo BDO en su mejor año."),
    "Ted Hankey": ("ENG", "2000-2009", "'The Count': dos coronas del BDO."),
}


def build(titles: dict, oom: list[dict]):
    max_t = max(titles.values()) if titles else 1
    max_money = max((p["money"] for p in oom), default=1)
    active_names = {p["name"] for p in oom}
    oom_cc = {p["name"]: p["country"] for p in oom}

    ranking = []
    for p in oom[:RANK_SIZE]:
        t = titles.get(p["name"], 0)
        row = _base(p["name"], p["country"])
        nivel = max(1, round(100 * (p["money"] / max_money) ** 0.5))
        row.update({"rank": p["rank"], "age": fetch_age(p["wiki"]), "activeScore": nivel,
                    "legendScore": round(t / max_t * 100, 1),
                    "note": f"Nº{p['rank']} del Order of Merit · £{p['money']:,}"})
        ranking.append(row)

    legends = []
    for name, t in sorted(titles.items(), key=lambda kv: -kv[1]):
        cc, era, note = LEGEND_META.get(name, (oom_cc.get(name, ""), "—", "Campeón del mundo."))
        row = _base(name, cc)
        active = name in active_names
        row.update({"era": "en activo" if active else era,
                    "worldTitles": t, "legendScore": round(t / max_t * 100, 1),
                    "note": f"{t} Mundial{'es' if t != 1 else ''}. {note}", "active": active})
        legends.append(row)
    legends = legends[:14]
    for i, row in enumerate(legends):
        row["rank"] = i + 1
    return [{"id": "main", "label": "Individual", "RANKING": ranking, "LEGENDS": legends}]


def build_prospects(disciplines, cutoff=AGE_CUTOFF, limit=6):
    pool = []
    for d in disciplines:
        for p in d.get("RANKING", []):
            if p.get("age") and p["age"] <= cutoff:
                pool.append(dict(p))
    pool.sort(key=lambda x: (x["age"], -x.get("activeScore", 0)))
    out = pool[:limit]
    for i, p in enumerate(out):
        p["rank"] = i + 1
    return out


def main():
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    titles = fetch_world_titles()
    if not titles:
        print("[ERROR] sin palmarés mundial"); raise SystemExit(1)
    oom = fetch_order_of_merit()
    if len(oom) < RANK_SIZE:
        print(f"[ERROR] Order of Merit incompleto ({len(oom)})"); raise SystemExit(1)
    disciplines = build(titles, oom)
    LAST, NEXT = pick_tournaments(fetch_events(), oom)
    if not LAST or not NEXT:
        print("[ERROR] torneos de Wikipedia incompletos"); raise SystemExit(1)
    season = f"PDC {date.today().year}"
    payload = {"UPDATED": updated, "SEASON": season,
               "SOURCE": {"name": "Wikipedia: campeones PDC + BDO, Order of Merit y fichas de torneos",
                          "note": "Títulos, ranking (dinero oficial) y torneos descargados y calculados automáticamente. Nivel = raíz del dinero relativo al nº1."},
               "LAST_TOURNAMENT": LAST, "NEXT_TOURNAMENT": NEXT,
               "DISCIPLINES": disciplines, "PROSPECTS": build_prospects(disciplines),
               "IMPORTANCE": 7.0}
    OUT.write_text(f"// Auto-generated {updated}\nwindow.DARTS_DATA = "
                   f"{json.dumps(payload, ensure_ascii=False, indent=2)};\n", encoding="utf-8")
    L = payload["DISCIPLINES"][0]
    print(f"Wrote {OUT.name} · OoM top{len(L['RANKING'])} · leyenda nº1 {L['LEGENDS'][0]['name']} "
          f"({L['LEGENDS'][0]['worldTitles']} Mundiales) · último: {LAST['name']} · "
          f"próximo: {NEXT['name']}{' (EN JUEGO)' if NEXT.get('inPlay') else ''}")


if __name__ == "__main__":
    main()
