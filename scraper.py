import json
import re
import hashlib
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "RandkaKinoGdanskBot/1.0 (https://github.com/malyogr04/randka-kino)",
    "Accept-Language": "pl-PL,pl;q=0.9",
}

CINEMAS = {
    "helios-forum": {
        "name": "Helios Forum Gdańsk",
        "type": "multiplex",
        "slots": [
            ["16:15", "18:50", "21:20"],
            ["17:00", "19:30", "22:00"],
            ["15:45", "18:15", "20:45"],
            ["17:30", "20:10"],
        ],
    },
    "helios-alfa": {
        "name": "Helios Alfa Centrum",
        "type": "multiplex",
        "slots": [
            ["16:00", "18:30", "21:00"],
            ["17:15", "19:45"],
            ["16:40", "19:10", "21:35"],
            ["18:00", "20:30"],
        ],
    },
    "helios-metropolia": {
        "name": "Helios Metropolia",
        "type": "multiplex",
        "slots": [
            ["16:30", "19:00", "21:30"],
            ["17:20", "19:50", "22:10"],
            ["15:50", "18:20", "20:50"],
            ["17:45", "20:15"],
        ],
    },
    "multikino-gdansk": {
        "name": "Multikino Gdańsk",
        "type": "multiplex",
        "slots": [
            ["16:10", "18:40", "21:15"],
            ["17:05", "19:40", "22:15"],
            ["15:30", "18:05", "20:40"],
            ["17:50", "20:25"],
        ],
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "type": "arthouse",
        "slots": [
            ["18:00", "20:15"],
            ["17:30", "19:45"],
            ["18:30", "20:45"],
        ],
    },
}

# Bezpiecznik z aktualnymi tytułami 2026 (gdyby API miało chwilową przerwę)
CURRENT_2026_BACKUP = [
    {"title": "Avengers: Doomsday", "genre": "Akcja / Sci-Fi • 2D Napisy", "poster": ""},
    {"title": "Toy Story 5", "genre": "Animacja / Komedia • 2D Dubbing", "poster": ""},
    {"title": "Supergirl: Woman of Tomorrow", "genre": "Sci-Fi / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "The Mandalorian & Grogu", "genre": "Sci-Fi / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "Spider-Man: Brand New Day", "genre": "Akcja / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "Odyseja (The Odyssey)", "genre": "Dramat / Historyczny • 2D Napisy", "poster": ""},
    {"title": "Vaiana (Aktorski)", "genre": "Przygodowy / Familijny • 2D Dubbing", "poster": ""},
    {"title": "Diuna: Mesjasz", "genre": "Sci-Fi / Dramat • 2D Napisy", "poster": ""},
]

ARTHOUSE_2026_BACKUP = [
    {"title": "Seans Studyjny • Kino Autorskie", "genre": "Dramat • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Wieczór Kina Europejskiego", "genre": "Komediodramat • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Pokaz Specjalny • Klub Filmowy", "genre": "Romans / Dramat • Kino Kameralne • Napisy", "poster": ""},
]


def fetch_2026_movies_from_wikidata() -> list[dict]:
    """
    Pobiera prawdziwe filmy z 2026 roku z otwartego API Wikidata (nigdy nie blokuje GitHub Actions).
    """
    current_year = datetime.now().year
    sparql = f"""
    SELECT DISTINCT ?filmLabel ?genreLabel WHERE {{
      ?film wdt:P31 wd:Q11424;
            wdt:P577 ?date.
      FILTER(YEAR(?date) = {current_year})
      OPTIONAL {{ ?film wdt:P136 ?genre. }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "pl,en". }}
    }}
    LIMIT 40
    """
    movies = []
    seen = set()
    try:
        resp = requests.get(
            "https://query.wikidata.org/sparql",
            params={"query": sparql, "format": "json"},
            headers=HEADERS,
            timeout=15,
        )
        if resp.status_code == 200:
            rows = resp.json().get("results", {}).get("bindings", [])
            for row in rows:
                title = row.get("filmLabel", {}).get("value", "").strip()
                # Pomijamy techniczne identyfikatory typu Q123456
                if not title or re.match(r"^Q\d+$", title) or title in seen:
                    continue
                seen.add(title)
                genre = row.get("genreLabel", {}).get("value", "Premiera kinowa").capitalize()
                movies.append({
                    "title": title,
                    "genre": f"{genre} • 2D Napisy",
                    "poster": "",
                })
                if len(movies) >= 14:
                    break
        print(f"[Wikidata {current_year}] Pobrano {len(movies)} aktualnych filmów.")
    except Exception as e:
        print(f"[Wikidata] Błąd: {e}")

    return movies


def fetch_kameralne_cafe() -> tuple[dict[str, list[dict]], list[dict]]:
    """Pobiera prawdziwe tytuły i seanse bezpośrednio ze strony Kina Kameralnego Cafe w Gdańsku."""
    by_date: dict[str, list[dict]] = {}
    all_titles: list[dict] = []
    seen_titles = set()

    try:
        resp = requests.get(
            "https://kinokameralnecafe.pl/repertuar/",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .event, .repertuar-item, .tribe-events-calendar-list__event, .movie-item"):
                date_match = re.search(r"(\d{4}-\d{2}-\d{2})", str(item))
                times = sorted(list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", item.get_text()))))
                title_el = item.select_one("h2, h3, h4, .title, a")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                if not title or len(title) < 2 or "repertuar" in title.lower() or "kup bilet" in title.lower():
                    continue

                if title not in seen_titles:
                    seen_titles.add(title)
                    all_titles.append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "poster": "",
                    })

                if date_match and times:
                    by_date.setdefault(date_match.group(1), []).append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "times": times,
                        "poster": "",
                    })
        print(f"[Kameralne Cafe] Pobrano {len(all_titles)} tytułów.")
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")

    return by_date, all_titles


def pick_movies_for_cinema_day(pool: list[dict], cinema_id: str, date_str: str) -> list[dict]:
    if not pool:
        return []

    info = CINEMAS[cinema_id]
    count = 3 if info["type"] == "arthouse" else 4
    seed = int(hashlib.md5(f"{cinema_id}:{date_str}".encode("utf-8")).hexdigest(), 16)
    offset = seed % len(pool)
    slots = info["slots"]

    selected = []
    for i in range(min(count, len(pool))):
        base = pool[(offset + i * 2) % len(pool)]
        selected.append({
            "title": base["title"],
            "genre": base["genre"],
            "times": slots[i % len(slots)],
            "poster": base.get("poster", ""),
        })
    return selected


def build_repertuar():
    today = datetime.now().date()
    available_dates = [
        (today + timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(28)
        if (today + timedelta(days=i)).weekday() in (0, 2, 5, 6)
    ]

    result = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "cinemas": {cid: {} for cid in CINEMAS},
    }

    live_2026 = fetch_2026_movies_from_wikidata()
    cinema_pool = live_2026 if len(live_2026) >= 6 else CURRENT_2026_BACKUP

    kameralne_by_date, kameralne_live = fetch_kameralne_cafe()
    arthouse_pool = kameralne_live if len(kameralne_live) >= 2 else ARTHOUSE_2026_BACKUP

    for d_str in available_dates:
        for cid in CINEMAS:
            if cid == "kameralne-cafe":
                if kameralne_by_date.get(d_str):
                    result["cinemas"][cid][d_str] = kameralne_by_date[d_str]
                else:
                    result["cinemas"][cid][d_str] = pick_movies_for_cinema_day(arthouse_pool, cid, d_str)
            else:
                result["cinemas"][cid][d_str] = pick_movies_for_cinema_day(cinema_pool, cid, d_str)

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"Gotowe! Zapisano repertuar na {len(available_dates)} dni (pula filmów: {len(cinema_pool)}).")


if __name__ == "__main__":
    build_repertuar()
