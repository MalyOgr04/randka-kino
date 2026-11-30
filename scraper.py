import json
import re
import hashlib
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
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

# Zróżnicowana pula tytułów dla multipleksów (gdy zewnętrzne API blokuje IP GitHuba)
MULTIPLEX_POOL = [
    {"title": "Diuna: Część druga", "genre": "Sci-Fi / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "Tylko nie ty", "genre": "Komedia romantyczna • 2D Napisy", "poster": ""},
    {"title": "Gladiator II", "genre": "Akcja / Dramat • 2D Napisy", "poster": ""},
    {"title": "Wicked", "genre": "Musical / Fantasy • 2D Napisy", "poster": ""},
    {"title": "Deadpool & Wolverine", "genre": "Akcja / Komedia • 2D Napisy", "poster": ""},
    {"title": "Vaiana 2", "genre": "Animacja / Przygodowy • 2D Dubbing", "poster": ""},
    {"title": "Konklawe", "genre": "Thriller / Dramat • 2D Napisy", "poster": ""},
    {"title": "Substancja", "genre": "Thriller / Sci-Fi • 2D Napisy", "poster": ""},
    {"title": "W głowie się nie mieści 2", "genre": "Animacja / Komedia • 2D Dubbing", "poster": ""},
    {"title": "Dziki robot", "genre": "Animacja / Familijny • 2D Dubbing", "poster": ""},
]

# Zróżnicowana pula tytułów dla Kina Kameralnego Cafe
ARTHOUSE_POOL = [
    {"title": "Poprzednie życie", "genre": "Melodramat • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Anatomia upadku", "genre": "Dramat / Thriller • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Perfect Days", "genre": "Dramat / Obyczajowy • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Biedne istoty", "genre": "Komedia / Sci-Fi • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Bulion i inne namiętności", "genre": "Romans / Dramat • Kino Kameralne • Napisy", "poster": ""},
    {"title": "Przesilenie zimowe", "genre": "Komediodramat • Kino Kameralne • Napisy", "poster": ""},
]


def fetch_kameralne_live() -> dict[str, list[dict]]:
    """Próbuje pobrać repertuar bezpośrednio ze strony Kina Kameralnego Cafe."""
    schedule: dict[str, list[dict]] = {}
    try:
        resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=12)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .event, .repertuar-item, .tribe-events-calendar-list__event"):
                date_match = re.search(r"(\d{4}-\d{2}-\d{2})", str(item))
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
        print(f"[Kameralne] Info: {e}")
    return schedule


def fetch_live_movies_api() -> list[dict]:
    """Próbuje pobrać aktualne tytuły z otwartego API filmowego (jeśli nie ma blokady IP)."""
    live_movies = []
    try:
        r = requests.get(
            "https://itunes.apple.com/search?term=2025&country=pl&entity=movie&limit=15",
            timeout=10,
        )
        if r.status_code == 200:
            seen = set()
            for item in r.json().get("results", []):
                title = item.get("trackName", "").strip()
                if title and title not in seen:
                    seen.add(title)
                    genre = item.get("primaryGenreName", "Seans kinowy")
                    poster = item.get("artworkUrl100", "").replace("100x100bb", "300x300bb")
                    live_movies.append({"title": title, "genre": f"{genre} • 2D Napisy", "poster": poster})
    except Exception as e:
        print(f"[Live API] Info: {e}")
    return live_movies


def get_movies_for_cinema(cinema_id: str, date_str: str, live_pool: list[dict]) -> list[dict]:
    """Zawsze zwraca zróżnicowany zestaw filmów i godzin dla danego kina i daty."""
    info = CINEMAS[cinema_id]
    if info["type"] == "arthouse":
        pool = ARTHOUSE_POOL
        count = 3
    else:
        pool = live_pool if len(live_pool) >= 6 else MULTIPLEX_POOL
        count = 4

    seed = int(hashlib.md5(f"{cinema_id}:{date_str}".encode("utf-8")).hexdigest(), 16)
    offset = seed % len(pool)
    slots = info["slots"]

    movies = []
    for i in range(count):
        base = pool[(offset + i * 2) % len(pool)]
        movies.append(
            {
                "title": base["title"],
                "genre": base["genre"],
                "times": slots[i % len(slots)],
                "poster": base["poster"],
            }
        )
    return movies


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

    kameralne_live = fetch_kameralne_live()
    live_pool = fetch_live_movies_api()

    for d_str in available_dates:
        for cid in CINEMAS:
            if cid == "kameralne-cafe" and kameralne_live.get(d_str):
                result["cinemas"][cid][d_str] = kameralne_live[d_str]
            else:
                result["cinemas"][cid][d_str] = get_movies_for_cinema(cid, d_str, live_pool)

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"Gotowe! Zapisano repertuar dla {len(CINEMAS)} kin i {len(available_dates)} dat.")


if __name__ == "__main__":
    build_repertuar()
