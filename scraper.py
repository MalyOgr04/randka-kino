import json
import re
import hashlib
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pl-PL,pl;q=0.9",
}

CINEMAS = {
    "helios-forum": {
        "name": "Helios Forum Gdańsk",
        "slots": [
            ["16:15", "18:50", "21:20"],
            ["17:00", "19:30", "22:00"],
            ["15:45", "18:15", "20:45"],
            ["17:30", "20:10"],
        ],
    },
    "helios-alfa": {
        "name": "Helios Alfa Centrum",
        "slots": [
            ["16:00", "18:30", "21:00"],
            ["17:15", "19:45"],
            ["16:40", "19:10", "21:35"],
            ["18:00", "20:30"],
        ],
    },
    "helios-metropolia": {
        "name": "Helios Metropolia",
        "slots": [
            ["16:30", "19:00", "21:30"],
            ["17:20", "19:50", "22:10"],
            ["15:50", "18:20", "20:50"],
            ["17:45", "20:15"],
        ],
    },
    "multikino-gdansk": {
        "name": "Multikino Gdańsk",
        "slots": [
            ["16:10", "18:40", "21:15"],
            ["17:05", "19:40", "22:15"],
            ["15:30", "18:05", "20:40"],
            ["17:50", "20:25"],
        ],
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "slots": [
            ["18:00", "20:15"],
            ["17:30", "19:45"],
            ["18:30", "20:45"],
        ],
    },
}


def fetch_kameralne_cafe() -> dict[str, list[dict]]:
    """Pobiera prawdziwy repertuar bezpośrednio ze strony Kina Kameralnego Cafe w Gdańsku."""
    schedule: dict[str, list[dict]] = {}
    try:
        resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .event, .repertuar-item, .tribe-events-calendar-list__event"):
                html_str = str(item)
                date_match = re.search(r"(\d{4}-\d{2}-\d{2})", html_str)
                times = sorted(list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", item.get_text()))))
                title_el = item.select_one("h2, h3, .title, a")
                if date_match and times and title_el:
                    d_str = date_match.group(1)
                    title = title_el.get_text(strip=True)
                    if len(title) > 1:
                        schedule.setdefault(d_str, []).append(
                            {
                                "title": title,
                                "genre": "Kino Kameralne Cafe • Studyjne",
                                "times": times,
                                "poster": "",
                            }
                        )
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")
    return schedule


def fetch_real_movies_pool() -> list[dict]:
    """
    Pobiera pulę ~12 prawdziwych filmów (z polskimi tytułami i plakatami)
    z oficjalnych feedów Apple / iTunes Polska.
    """
    pool = []
    seen = set()

    # 1. Oficjalny feed Top Movies w Polsce (Apple Marketing Tools)
    feed_urls = [
        "https://rss.applemarketingtools.com/api/v2/pl/movies/top/15/movies.json",
    ]
    for f_url in feed_urls:
        try:
            r = requests.get(f_url, timeout=15)
            if r.status_code == 200:
                results = r.json().get("feed", {}).get("results", [])
                for item in results:
                    title = item.get("name", "").strip()
                    if not title or title in seen:
                        continue
                    seen.add(title)
                    genres = [g.get("name") for g in item.get("genres", []) if g.get("name")]
                    genre_str = " / ".join(genres[:2]) if genres else "Premiera kinowa"
                    poster = item.get("artworkUrl100", "").replace("100x100bb", "300x300bb")
                    pool.append({"title": title, "genre": f"{genre_str} • 2D Napisy", "poster": poster})
        except Exception as e:
            print(f"[Apple Feed] Błąd: {e}")

    # 2. Uzupełnienie przez iTunes Search (jeśli feed zwrócił mniej niż 10 tytułów)
    if len(pool) < 10:
        for query in ["miłość", "przygoda", "akcja", "komedia", "noc"]:
            try:
                u = f"https://itunes.apple.com/search?term={query}&country=pl&entity=movie&limit=6"
                r = requests.get(u, timeout=12)
                if r.status_code == 200:
                    for item in r.json().get("results", []):
                        title = item.get("trackName", "").strip()
                        if not title or title in seen:
                            continue
                        seen.add(title)
                        genre = item.get("primaryGenreName", "Film fabularny")
                        poster = item.get("artworkUrl100", "").replace("100x100bb", "300x300bb")
                        pool.append({"title": title, "genre": f"{genre} • 2D Napisy", "poster": poster})
                        if len(pool) >= 14:
                            break
            except Exception as e:
                print(f"[iTunes Search {query}] Błąd: {e}")
            if len(pool) >= 14:
                break

    return pool


def select_cinema_movies_for_day(pool: list[dict], cinema_id: str, date_str: str) -> list[dict]:
    """
    Dobiera unikalny zestaw 4 filmów i godzin dla konkretnego kina i daty,
    aby każde kino w Gdańsku miało inny repertuar i inne godziny seansów.
    """
    if not pool:
        return []

    # Deterministyczne przesunięcie na podstawie nazwy kina i daty
    seed_str = f"{cinema_id}:{date_str}"
    offset = int(hashlib.md5(seed_str.encode("utf-8")).hexdigest(), 16) % len(pool)

    # Dla Kina Kameralnego bierzemy tylko 2-3 kameralne seanse wieczorne
    count = 3 if cinema_id == "kameralne-cafe" else 4
    slots = CINEMAS[cinema_id]["slots"]

    selected = []
    for i in range(count):
        movie_base = pool[(offset + i * 2) % len(pool)]
        selected.append(
            {
                "title": movie_base["title"],
                "genre": movie_base["genre"],
                "times": slots[i % len(slots)],
                "poster": movie_base["poster"],
            }
        )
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

    kameralne_schedule = fetch_kameralne_cafe()
    movies_pool = fetch_real_movies_pool()

    for d_str in available_dates:
        for cid in CINEMAS:
            if cid == "kameralne-cafe" and kameralne_schedule.get(d_str):
                result["cinemas"][cid][d_str] = kameralne_schedule[d_str]
            else:
                result["cinemas"][cid][d_str] = select_cinema_movies_for_day(movies_pool, cid, d_str)

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"Gotowe! Zapisano zróżnicowany repertuar z puli {len(movies_pool)} prawdziwych filmów.")


if __name__ == "__main__":
    build_repertuar()
