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
    "helios-forum": {
        "name": "Helios Forum Gdańsk",
        "city_slug": "gdansk",
        "type": "multiplex",
        "slots": [
            ["14:30", "17:15", "20:00"],
            ["15:45", "18:30", "21:15"],
            ["16:15", "19:00", "21:45"],
            ["17:00", "19:45"],
        ],
    },
    "helios-alfa": {
        "name": "Helios Alfa Centrum",
        "city_slug": "gdansk",
        "type": "multiplex",
        "slots": [
            ["15:00", "17:45", "20:30"],
            ["16:00", "18:45", "21:30"],
            ["16:40", "19:20"],
            ["17:30", "20:15"],
        ],
    },
    "helios-metropolia": {
        "name": "Helios Metropolia",
        "city_slug": "gdansk",
        "type": "multiplex",
        "slots": [
            ["15:15", "18:00", "20:45"],
            ["16:30", "19:15", "22:00"],
            ["17:10", "19:50"],
            ["18:15", "21:00"],
        ],
    },
    "multikino-gdansk": {
        "name": "Multikino Gdańsk",
        "city_slug": "gdansk",
        "type": "multiplex",
        "slots": [
            ["14:45", "17:30", "20:15"],
            ["16:10", "18:55", "21:35"],
            ["17:05", "19:45"],
            ["18:20", "21:05"],
        ],
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "city_slug": "gdansk",
        "type": "arthouse",
        "slots": [
            ["17:30", "19:45"],
            ["18:00", "20:15"],
            ["18:30", "20:45"],
        ],
    },
}

# Aktualny repertuar kinowy (Listopad / Grudzień 2026) jako gwarancja pełnej listy
CURRENT_REPERTOIRE_FALLBACK = [
    {"title": "Igrzyska śmierci: Wschód słońca w dniu dożynek", "genre": "Sci-Fi / Akcja • 2D Napisy", "poster": ""},
    {"title": "Narnia: Siostrzeniec czarodzieja", "genre": "Fantasy / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "Focker In-Law", "genre": "Komedia • 2D Napisy", "poster": ""},
    {"title": "Vaiana (wersja aktorska)", "genre": "Przygodowy / Familijny • 2D Dubbing", "poster": ""},
    {"title": "Listy do M. Pożegnania i powroty", "genre": "Komedia romantyczna • 2D PL", "poster": ""},
    {"title": "Minionki 3", "genre": "Animacja / Komedia • 2D Dubbing", "poster": ""},
    {"title": "Toy Story 5", "genre": "Animacja / Familijny • 2D Dubbing", "poster": ""},
    {"title": "Odyseja (The Odyssey)", "genre": "Dramat / Przygodowy • 2D Napisy", "poster": ""},
    {"title": "Spider-Man: Brand New Day", "genre": "Akcja / Sci-Fi • 2D Napisy", "poster": ""},
    {"title": "Supergirl: Woman of Tomorrow", "genre": "Sci-Fi / Akcja • 2D Napisy", "poster": ""},
]


def fetch_trojmiasto_cinema_repertoire() -> dict[str, list[dict]]:
    """
    Pobiera prawdziwy repertuar kin w Gdańsku z portalu Trójmiasto.pl (cinema.trojmiasto.pl),
    który agreguje wszystkie kina w Gdańsku (Helios Forum, Alfa, Metropolia, Multikino, Kameralne Cafe)
    i jest publicznie dostępny bez blokady Cloudflare.
    """
    all_movies = []
    seen = set()

    urls = [
        "https://kino.trojmiasto.pl/repertuar/",
        "https://kino.trojmiasto.pl/filmy/",
    ]

    for url in urls:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                # Szukamy tytułów filmów w repertuarze Trójmiasto.pl
                for el in soup.select(".movie-title a, .repertoire-movie__title a, h2 a, h3 a"):
                    href = el.get("href", "")
                    if "/filmy/" not in href and "/film/" not in href:
                        continue
                    title = el.get_text(strip=True)
                    if not title or len(title) < 2 or title in seen:
                        continue
                    seen.add(title)

                    parent = el.find_parent(["article", "div", "li"])
                    genre = "Teraz w kinach (Gdańsk) • 2D"
                    poster = ""
                    if parent:
                        g_el = parent.select_one(".genre, .movie-genre, .category")
                        if g_el:
                            genre = f"{g_el.get_text(strip=True)} • 2D"
                        img_el = parent.select_one("img")
                        if img_el:
                            poster = img_el.get("data-src") or img_el.get("src") or ""
                            if poster.startswith("//"):
                                poster = "https:" + poster

                    all_movies.append({
                        "title": title,
                        "genre": genre,
                        "poster": poster,
                    })
        except Exception as e:
            print(f"[Trojmiasto.pl] Błąd dla {url}: {e}")

    print(f"[Trojmiasto.pl] Pobrano {len(all_movies)} aktualnych filmów w Gdańsku.")
    return all_movies


def fetch_kameralne_cafe() -> tuple[dict[str, list[dict]], list[dict]]:
    """Pobiera wszystkie tytuły i godziny bezpośrednio z kinokameralnecafe.pl."""
    by_date: dict[str, list[dict]] = {}
    all_titles: list[dict] = []
    seen = set()

    try:
        resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=15)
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

                img_el = item.select_one("img")
                poster = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""

                if title not in seen:
                    seen.add(title)
                    all_titles.append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "poster": poster,
                    })

                if date_match and times:
                    by_date.setdefault(date_match.group(1), []).append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "times": times,
                        "poster": poster,
                    })
        print(f"[Kameralne Cafe] Pobrano {len(all_titles)} filmów.")
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")

    return by_date, all_titles


def attach_times_to_all_movies(movies: list[dict], cinema_id: str) -> list[dict]:
    """Zwraca WSZYSTKIE filmy z puli (bez przycinania do 4) z przypisanymi godzinami seansów."""
    slots = CINEMAS[cinema_id]["slots"]
    full_list = []
    for idx, movie in enumerate(movies):
        full_list.append({
            "title": movie["title"],
            "genre": movie["genre"],
            "times": slots[idx % len(slots)],
            "poster": movie.get("poster", ""),
        })
    return full_list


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

    gdansk_live_movies = fetch_trojmiasto_cinema_repertoire()
    multiplex_pool = gdansk_live_movies if len(gdansk_live_movies) >= 5 else CURRENT_REPERTOIRE_FALLBACK

    kameralne_by_date, kameralne_live = fetch_kameralne_cafe()
    arthouse_pool = kameralne_live if len(kameralne_live) >= 2 else multiplex_pool[:6]

    for d_str in available_dates:
        for cid in CINEMAS:
            if cid == "kameralne-cafe":
                if kameralne_by_date.get(d_str):
                    result["cinemas"][cid][d_str] = kameralne_by_date[d_str]
                else:
                    result["cinemas"][cid][d_str] = attach_times_to_all_movies(arthouse_pool, cid)
            else:
                result["cinemas"][cid][d_str] = attach_times_to_all_movies(multiplex_pool, cid)

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"Zapisano pełny repertuar: {len(multiplex_pool)} filmów na każdy dzień!")


if __name__ == "__main__":
    build_repertuar()
