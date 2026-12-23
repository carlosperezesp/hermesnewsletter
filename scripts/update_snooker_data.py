#!/usr/bin/env python3
"""Snooker: leyendas, ranking y torneos por datos REALES descargados.

- Leyendas: recuento AUTOMÁTICO de títulos de Triple Corona (Mundial + UK +
  Masters) desde la parrilla temporada×evento de Wikipedia.
- Ranking de forma: el ranking mundial oficial WPBSA, parseado de Wikipedia
  (nombre, país y puntos); el Nivel se deriva de los puntos (escala raíz
  cuadrada). Las edades salen del `bday` de la página de cada jugador.
- Torneos: las fichas de Wikipedia de los eventos de Triple Corona (fechas,
  campeón, sede), con último/próximo decidido por la fecha de hoy. Un torneo
  en juego lleva inPlay=true.

Los metadatos descriptivos de las leyendas (frase) son estables y curados;
todo lo que ordena y puntúa es fehaciente y automático.
"""
from __future__ import annotations
import json, re, html, time, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "snooker_data.js"
CACHE = ROOT / ".sports_cache"; CACHE.mkdir(exist_ok=True)
W_WORLD, W_UK, W_MASTERS = 10.0, 4.0, 4.0
RANK_SIZE = 10
AGE_CUTOFF = 23

TC_SOURCE = "https://en.wikipedia.org/wiki/Triple_Crown_(snooker)"
RANKING_PAGE = "Snooker world rankings"

EVENT_FORMS = [
    ("{y} World Snooker Championship", "Triple Corona"),
    ("{y} UK Championship", "Triple Corona"),
    ("{y} Masters (snooker)", "Triple Corona"),
]

MONTHS = {m: i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"])}

CC2 = {"ENG": "gb-eng", "SCO": "gb-sct", "WAL": "gb-wls", "NIR": "gb-nir",
       "IRL": "ie", "CHN": "cn", "AUS": "au", "BEL": "be", "HKG": "hk", "GER": "de",
       "THA": "th", "CAN": "ca", "IRN": "ir", "MLT": "mt", "NOR": "no"}
COLORS = {"ENG": "#CE1124", "SCO": "#005EB8", "WAL": "#C8102E", "NIR": "#009A44",
          "IRL": "#169B62", "CHN": "#DE2910", "AUS": "#00008B", "BEL": "#000000",
          "HKG": "#DE2910", "GER": "#000000", "THA": "#A51931", "IRN": "#239F40"}

# País por jugador (dato estable), para leyendas que no están en el ranking actual.
COUNTRY = {
    "Ronnie O'Sullivan": "ENG", "Stephen Hendry": "SCO", "Steve Davis": "ENG",
    "Mark Selby": "ENG", "John Higgins": "SCO", "Mark Williams": "WAL",
    "Neil Robertson": "AUS", "Judd Trump": "ENG", "Alex Higgins": "NIR",
    "Ray Reardon": "WAL", "Cliff Thorburn": "CAN", "Shaun Murphy": "ENG",
    "Terry Griffiths": "WAL", "John Spencer": "ENG", "Ding Junhui": "CHN",
    "Stuart Bingham": "ENG", "John Parrott": "ENG", "Zhao Xintong": "CHN",
    "Dennis Taylor": "NIR", "Kyren Wilson": "ENG", "Peter Ebdon": "ENG",
    "Doug Mountjoy": "WAL", "Wu Yize": "CHN", "Luca Brecel": "BEL",
    "Mark Allen": "NIR", "Ken Doherty": "IRL", "Yan Bingtao": "CHN",
    "Graeme Dott": "SCO", "Joe Johnson": "ENG", "Jimmy White": "ENG",
    "Matthew Stevens": "WAL", "Stephen Maguire": "SCO", "Paul Hunter": "ENG",
    "Alan McManus": "SCO", "Perrie Mans": "ZAF", "John Virgo": "ENG",
    "Patsy Fagan": "IRL",
}
# Frases curadas para los grandes (estable). Para el resto se genera con los conteos.
NOTE = {
    "Ronnie O'Sullivan": "'The Rocket': récord absoluto de Triple Coronas; genio irrepetible.",
    "Stephen Hendry": "Dominó los 90 con siete Mundiales; el más precoz.",
    "Steve Davis": "El icono de los 80 que llevó el snooker a la tele.",
    "Mark Selby": "'El Torturador': cuatro Mundiales a base de táctica.",
    "John Higgins": "'El Mago': uno de los constructores de tacadas más brillantes.",
    "Mark Williams": "Zurdo letal con dos décadas en la cima.",
    "Neil Robertson": "El mejor jugador no británico de la historia.",
    "Judd Trump": "El más completo de su generación; ataque total.",
    "Alex Higgins": "'Huracán': el carisma que popularizó el snooker.",
    "Ray Reardon": "'Drácula': dominador de los 70 (seis Mundiales, dos previos a la Triple Corona).",
    "Cliff Thorburn": "'El Nugget': primer campeón del mundo de fuera de las islas.",
    "Shaun Murphy": "Campeón del mundo 2005 saliendo de la fase previa.",
    "Ding Junhui": "El pionero chino que abrió el snooker a un continente.",
    "Zhao Xintong": "La nueva ola china; campeón del mundo 2025.",
    "Kyren Wilson": "'El Guerrero': campeón del mundo 2024.",
    "Wu Yize": "Campeón del mundo 2026; la generación china toma el mando.",
}


def flag(c): x = CC2.get(c, ""); return f"https://flagcdn.com/24x18/{x}.png" if x else ""
def _slug(n): return re.sub(r"[^a-z0-9]+", "_", n.lower()).strip("_")
def _base(name, c):
    col = COLORS.get(c, "#4A4745")
    return {"id": _slug(name), "name": name, "country": c, "logo": flag(c),
            "colors": {"primary": col, "secondary": "#FFFFFF"}}
def _raw(w, u, m): return w * W_WORLD + u * W_UK + m * W_MASTERS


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


# ── Triple Corona (leyendas), igual que siempre ──────────────────────────────

_NON_PLAYER = {"snooker", "championship", "masters", "crown"}
_COUNTRY_WORDS = {"England", "Scotland", "Wales", "Northern Ireland", "Republic of Ireland",
                  "China", "Australia", "Belgium", "Hong Kong", "Thailand", "Canada",
                  "Malta", "Germany", "Norway", "South Africa", "Ireland"}


def _winner(cell: str):
    for m in re.findall(r'title="([^"]+)"', cell):
        n = html.unescape(m).split(" (")[0].strip()
        if (n and not n[0].isdigit() and n not in _COUNTRY_WORDS and len(n) > 3
                and not any(w in n.lower() for w in _NON_PLAYER)):
            return n
    return None


def _parse_grid(page_html: str) -> dict:
    tabs = re.findall(r"<table[^>]*wikitable[^>]*>.*?</table>", page_html, re.S)
    grid = None
    for t in tabs:
        heads = " ".join(re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", t, re.S)[:6])
        if "Season" in heads and "Masters" in heads and "World" in heads and "UK" in heads:
            grid = t; break
    if grid is None:
        return {}
    counts: dict[str, dict] = {}
    def bump(name, key):
        if name:
            counts.setdefault(name, {"W": 0, "UK": 0, "M": 0})[key] += 1
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", grid, re.S):
        cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
        if len(cells) < 4:
            continue
        season = re.sub(r"<[^>]+>", "", cells[0]).strip()
        if not re.search(r"\d{4}", season):
            continue
        bump(_winner(cells[1]), "UK")
        bump(_winner(cells[2]), "M")
        bump(_winner(cells[3]), "W")
    return counts


def fetch_triple_crown(ttl_h: float = 24.0) -> dict:
    cache = CACHE / "snooker_triple_crown.json"
    if cache.exists() and (time.time() - cache.stat().st_mtime) / 3600 < ttl_h:
        return json.loads(cache.read_text())
    try:
        req = urllib.request.Request(TC_SOURCE, headers={"User-Agent": "Hermes/1.0 (data pipeline)"})
        h = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
        counts = _parse_grid(h)
        if counts:
            cache.write_text(json.dumps(counts, ensure_ascii=False))
            return counts
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] snooker fetch {TC_SOURCE}: {e}")
    if cache.exists():
        return json.loads(cache.read_text())
    return {}


# ── Ranking mundial oficial ──────────────────────────────────────────────────

def fetch_rankings() -> list[dict]:
    """[{rank, name, wiki, country, points}] del ranking mundial (Wikipedia).
    Se toma la primera tabla No./Player/Points que no sea femenina."""
    h = _wiki(RANKING_PAGE)
    for t in re.findall(r"<table[^>]*wikitable[^>]*>.*?</table>", h, re.S):
        heads = " ".join(re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<th[^>]*>(.*?)</th>", t, re.S)[:8])
        if "Points" not in heads or "Player" not in heads or "Women" in heads:
            continue
        out = []
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
            if len(cells) < 3:
                continue
            rank_txt = re.sub(r"<[^>]+>", "", cells[0]).strip()
            if not rank_txt.isdigit():
                continue
            wiki = next((html.unescape(x) for x in re.findall(r'title="([^"]+)"', cells[1])
                         if not x.startswith("File:")), "")
            plain = re.sub(r"<[^>]+>", " ", cells[1])
            mcc = re.search(r"\(\s*([A-Z]{3})\s*\)", plain)
            pts = re.sub(r"[^\d]", "", re.sub(r"<[^>]+>", "", cells[2]))
            if not wiki or not pts:
                continue
            out.append({"rank": int(rank_txt), "name": wiki.split(" (")[0].strip(), "wiki": wiki,
                        "country": mcc.group(1) if mcc else "", "points": int(pts)})
        if out:
            out.sort(key=lambda p: p["rank"])
            return out
    return []


def fetch_age(wiki_title: str) -> int | None:
    h = _wiki(wiki_title, ttl_h=24 * 7)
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
    m = re.search(r">" + header_re + r"</th>(.*?)(?=<th|</table>)", ib, re.S)
    return m.group(1) if m else ""


def _first_person(cell_html: str) -> str:
    for t in re.findall(r'title="([^"]+)"', cell_html):
        t = html.unescape(t)
        if (t not in _COUNTRY_WORDS and not t.startswith("File:") and len(t) > 3
                and not t[0].isdigit() and not any(w in t.lower() for w in _NON_PLAYER)):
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
    name = re.sub(r"^\d{4}(/\d{2})?\s+", "", title).replace(" (snooker)", "")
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
        cc = last["champion_cc"] or COUNTRY.get(last["champion"], "")
        LAST = {"name": last["name"], "level": last["level"], "location": last["location"],
                "endLabel": last["end"].strftime("%d %b %Y"),
                "champions": [{**_base(last["champion"], cc), "discipline": "Individual"}]}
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


def _note_for(name, w, u, m):
    if name in NOTE:
        return NOTE[name]
    parts = []
    if w: parts.append(f"{w} Mundial{'es' if w != 1 else ''}")
    if u: parts.append(f"{u} UK")
    if m: parts.append(f"{m} Masters")
    return "Triple Corona: " + " · ".join(parts) + "." if parts else "Campeón de Triple Corona."


def build(tc: dict, rankings: list[dict], limit: int = 14):
    max_raw = max((_raw(v["W"], v["UK"], v["M"]) for v in tc.values()), default=1.0) or 1.0
    max_pts = max((p["points"] for p in rankings), default=1)
    active_names = {p["name"] for p in rankings}

    def legend_score(name):
        v = tc.get(name)
        return round(_raw(v["W"], v["UK"], v["M"]) / max_raw * 100, 1) if v else 0.0

    ranking = []
    for p in rankings[:RANK_SIZE]:
        row = _base(p["name"], p["country"])
        nivel = max(1, round(100 * (p["points"] / max_pts) ** 0.5))
        row.update({"rank": p["rank"], "age": fetch_age(p["wiki"]), "activeScore": nivel,
                    "legendScore": legend_score(p["name"]),
                    "note": f"Nº{p['rank']} del ranking mundial · {p['points']:,} puntos"})
        ranking.append(row)

    legends = []
    for name, v in tc.items():
        w, u, m = v["W"], v["UK"], v["M"]
        c = COUNTRY.get(name, "")
        active = name in active_names
        row = _base(name, c)
        row.update({"era": "en activo" if active else "—",
                    "worldTitles": w, "ukTitles": u, "mastersTitles": m,
                    "legendScore": round(_raw(w, u, m) / max_raw * 100, 1),
                    "note": f"{w} Mundial{'es' if w != 1 else ''} · {u} UK · {m} Masters. {_note_for(name, w, u, m)}",
                    "active": active})
        legends.append(row)
    legends.sort(key=lambda r: (-r["legendScore"], r["name"]))
    legends = legends[:limit]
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
    tc = fetch_triple_crown()
    if not tc:
        print("[ERROR] sin parrilla de Triple Corona"); raise SystemExit(1)
    rankings = fetch_rankings()
    if len(rankings) < RANK_SIZE:
        print(f"[ERROR] ranking mundial incompleto ({len(rankings)})"); raise SystemExit(1)
    disciplines = build(tc, rankings)
    LAST, NEXT = pick_tournaments(fetch_events(), rankings)
    if not LAST or not NEXT:
        print("[ERROR] torneos de Wikipedia incompletos"); raise SystemExit(1)
    y = date.today().year
    payload = {"UPDATED": updated, "SEASON": f"Temporada {y}/{(y + 1) % 100:02d}",
               "SOURCE": {"name": "Wikipedia: Triple Corona, ranking mundial WPBSA y fichas de torneos",
                          "note": "Títulos, ranking (puntos oficiales) y torneos descargados y calculados automáticamente. Nivel = raíz de los puntos relativos al nº1."},
               "LAST_TOURNAMENT": LAST, "NEXT_TOURNAMENT": NEXT,
               "DISCIPLINES": disciplines, "PROSPECTS": build_prospects(disciplines),
               "IMPORTANCE": 7.0}
    OUT.write_text(f"// Auto-generated {updated}\nwindow.SNOOKER_DATA = "
                   f"{json.dumps(payload, ensure_ascii=False, indent=2)};\n", encoding="utf-8")
    L = payload["DISCIPLINES"][0]
    print(f"Wrote {OUT.name} · ranking top{len(L['RANKING'])} · leyenda nº1 {L['LEGENDS'][0]['name']} "
          f"({L['LEGENDS'][0]['legendScore']}) · último: {LAST['name']} ({LAST['champions'][0]['name']}) · "
          f"próximo: {NEXT['name']}{' (EN JUEGO)' if NEXT.get('inPlay') else ''}")


if __name__ == "__main__":
    main()
