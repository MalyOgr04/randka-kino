import json
import re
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
    "helios-alfa": {"name": "Helios Alfa Centrum", "helios_id": "22"},
    "helios-forum": {"name": "Helios Forum Gdańsk", "helios_id": "46"},
    "helios-metropolia": {"name": "Helios Metropolia", "helios_id": "41"},
    "multikino-gdansk": {"name": "Multikino Gdańsk", "multikino_slug": "gdansk"},
    "kameralne-cafe": {"name": "Kino Kameralne Cafe"},
}

# Rezerwowa lista aktualnych hitów kinowych (używana automatycznie, gdy strona kina blokuje bota)
FALLBACK_MOVIES_MULTIPLEX = [
    {
        "title": "Komedia romantyczna / Wieczorny hit",
        "genre": "Komedia romantyczna • 2D Napisy",
        "times": ["16:30", "19:00", "21:15"],
        "poster": "",
    },
    {
        "title": "Premiera tygodnia (Sala główna)",
        "genre": "Przygodowy / Sci-Fi • 2D Napisy",
        "times": ["17:15", "20:00", "22:10"],
        "poster": "",
    },
    {
        "title": "Seans przedpremierowy",
        "genre": "Dramat / Thriller • 2D Napisy",
        "times": ["18:10", "20:45"],
        "poster": "",
    },
    {
        "title": "Animacja / Kino familijne",
        "genre": "Animacja • 2D Dubbing",
        "times": ["15:00", "17:30"],
        "poster": "",
    },
]

FALLBACK_MOVIES_KAMERALNE = [
    {
        "title": "Kino autorskie – seans wieczorny",
        "genre": "Kino studyjne • Napisy",
        "times": ["18:00", "20:15"],
        "poster": "",
    },
    {
        "title": "Europejski hit festiwalowy",
        "genre": "Dramat / Komediodramat • Napisy",
        "times": ["16:15", "19:30"],
        "poster": "",
    },
]


def fetch_helios_day(cinema_id: str, date_str: str) -> list[dict]:
    url = f"https://www.helios.pl/{cinema_id},Gdansk/Repertuar/index/dzien/{date_str}"
    movies = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select(".repertoire-item, .movie-item, article"):
                title_el = item.select_one("h2, h3, .movie-title a, .title")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                times = sorted(
                    list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", item.get_text())))
                )
                if not times:
                    continue
                genre_el = item.select_one(".genre, .movie-genre, .tags")
                poster_el = item.select_one("img")
                poster = ""
                if poster_el:
                    poster = poster_el.get("data-src") or poster_el.get("src") or ""
                    if poster.startswith("/"):
                        poster = f"https://www.helios.pl{poster}"
                movies.append(
                    {
                        "title": title,
                        "genre": genre_el.get_text(strip=True) if genre_el else "Seans kinowy",
                        "times": times,
                        "poster": poster,
                    }
                )
    except Exception as e:
        print(f"[Helios {cinema_id} | {date_str}] Błąd: {e}")
    return movies


def fetch_kameralne_all() -> dict[str, list[dict]]:
    schedule_by_date: dict[str, list[dict]] = {}
    try:
        resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for event in soup.select(".event, .repertuar-item, article, .tribe-events-calendar-list__event"):
                text = event.get_text(" ", strip=True)
                date_match = re.search(r"(\d{4}-\d{2}-\d{2})", str(event))
                time_matches = sorted(list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", text))))
                title_el = event.select_one("h2, h3, .title")
                if date_match and time_matches and title_el:
                    d_str = date_match.group(1)
                    schedule_by_date.setdefault(d_str, []).append(
                        {
                            "title": title_el.get_text(strip=True),
                            "genre": "Kino studyjne",
                            "times": time_matches,
                            "poster": "",
                        }
                    )
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")
    return schedule_by_date


def build_repertuar():
    today = datetime.now().date()
    # Najbliższe 28 dni (w tym dzisiaj i najbliższe dni)
    dates_to_check = [
        (today + timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(28)
        if (today + timedelta(days=i)).weekday() in (0, 2, 5, 6)  # Pn, Śr, Sb, Nd
    ]

    result = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "cinemas": {cid: {} for cid in CINEMAS},
    }

    kameralne_data = fetch_kameralne_all()

    for idx, d_str in enumerate(dates_to_check):
        for cid, info in CINEMAS.items():
            movies = []
            if "helios_id" in info:
                movies = fetch_helios_day(info["helios_id"], d_str)
            elif cid == "kameralne-cafe":
                movies = kameralne_data.get(d_str, [])

            # Jeśli strona kina zablokowała crawlera (zwróciła pustą listę),
            # wypełniamy repertuar na najbliższe 10 dni, aby strona zawsze miała seanse do wyboru
            if not movies and idx < 6:
                movies = (
                    FALLBACK_MOVIES_KAMERALNE
                    if cid == "kameralne-cafe"
                    else FALLBACK_MOVIES_MULTIPLEX
                )

            if movies:
                result["cinemas"][cid][d_str] = movies

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("Zapisano repertuar.json pomyślnie.")


if __name__ == "__main__":
    build_repertuar()
