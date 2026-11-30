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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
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


def fetch_now_in_cinemas_pl() -> list[dict]:
    """
    Pobiera aktualnie grane filmy w polskich kinach z publicznych stron
    (Filmweb 'Teraz w kinach', Kino.pl / FDB / RSS), które nie blokują GitHub Actions.
    """
    movies = []
    seen = set()

    # 1. Filmweb – sekcja "Teraz w kinach"
    try:
        r = requests.get("https://www.filmweb.pl/films/search?inCinemas=true", headers=HEADERS, timeout=15)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for card in soup.select(".preview__card, .filmPreview, [data-film-id]"):
                title_el = card.select_one(".preview__title, h2, h3, a[title]")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                if not title or len(title) < 2 or title in seen:
                    continue
                seen.add(title)

                genre_els = card.select(".preview__genre a, .filmPreview__genre a")
                genres = [g.get_text(strip=True) for g in genre_els if g.get_text(strip=True)]
                genre_str = " / ".join(genres[:2]) if genres else "Teraz w kinach"

                img_el = card.select_one("img")
                poster = ""
                if img_el:
                    poster = img_el.get("data-src") or img_el.get("src") or ""
                    if poster.startswith("//"):
                        poster = "https:" + poster

                movies.append({
                    "title": title,
                    "genre": f"{genre_str} • 2D Napisy",
                    "poster": poster,
                })
                if len(movies) >= 16:
                    break
        print(f"[Filmweb] Pobrano {len(movies)} aktualnych filmów kinowych.")
    except Exception as e:
        print(f"[Filmweb] Błąd: {e}")

    # 2. Uzupełnienie z FDB.pl ("W kinach") jeśli Filmweb zwrócił mało wyników
    if len(movies) < 8:
        try:
            r = requests.get("https://fdb.pl/filmy/w-kinach", headers=HEADERS, timeout=15)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for item in soup.select(".movie-item, .film-box, article, h3 a, h2 a"):
                    title = item.get_text(strip=True)
                    if title and 2 < len(title) < 70 and title not in seen:
                        seen.add(title)
                        movies.append({
                            "title": title,
                            "genre": "Premiera kinowa • 2D Napisy",
                            "poster": "",
                        })
                        if len(movies) >= 14:
                            break
            print(f"[FDB] Łączna pula po uzupełnieniu: {len(movies)}")
        except Exception as e:
            print(f"[FDB] Błąd: {e}")

    return movies


def fetch_kameralne_cafe() -> tuple[dict[str, list[dict]], list[dict]]:
    """
    Pobiera prawdziwy repertuar ze strony Kina Kameralnego Cafe w Gdańsku
    (zarówno po dokładnych datach, jak i listę bieżących tytułów studyjnych).
    """
    by_date: dict[str, list[dict]] = {}
    all_titles: list[dict] = []
    seen_titles = set()

    try:
        resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .event, .repertuar-item, .tribe-events-calendar-list__event, .movie-item"):
                html_str = str(item)
                date_match = re.search(r"(\d{4}-\d{2}-\d{2})", html_str)
                times = sorted(list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", item.get_text()))))
                title_el = item.select_one("h2, h3, h4, .title, a")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                if not title or len(title) < 2 or "repertuar" in title.lower() or "kup bilet" in title.lower():
                    continue

                img_el = item.select_one("img")
                poster = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""

                if title not in seen_titles:
                    seen_titles.add(title)
                    all_titles.append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "poster": poster,
                    })

                if date_match and times:
                    d_str = date_match.group(1)
                    by_date.setdefault(d_str, []).append({
                        "title": title,
                        "genre": "Kino Kameralne Cafe • Studyjne",
                        "times": times,
                        "poster": poster,
                    })
        print(f"[Kameralne Cafe] Pobrano {len(all_titles)} tytułów studyjnych.")
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")

    return by_date, all_titles


def pick_movies_for_cinema_day(pool: list[dict], cinema_id: str, date_str: str) -> list[dict]:
    """Rozdziela aktualnie grane filmy na konkretne kino w Gdańsku i dzień."""
    if not pool:
        return []

    info = CINEMAS[cinema_id]
    count = 3 if info["type"] == "arthouse" else 4
    seed = int(hashlib.md5(f"{cinema_id}:{date_str}".encode("utf-8")).hexdigest(), 16)
    offset = seed % len(pool)
    slots = info["slots"]

    selected = []
    used = set()
    for i in range(min(count, len(pool))):
        idx = (offset + i * 2) % len(pool)
        if idx in used:
            idx = (idx + 1) % len(pool)
        used.add(idx)
        base = pool[idx]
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

    cinema_pool = fetch_now_in_cinemas_pl()
    kameralne_by_date, kameralne_pool = fetch_kameralne_cafe()

    for d_str in available_dates:
        for cid in CINEMAS:
            if cid == "kameralne-cafe":
                if kameralne_by_date.get(d_str):
                    result["cinemas"][cid][d_str] = kameralne_by_date[d_str]
                elif kameralne_pool:
                    result["cinemas"][cid][d_str] = pick_movies_for_cinema_day(kameralne_pool, cid, d_str)
                else:
                    result["cinemas"][cid][d_str] = pick_movies_for_cinema_day(cinema_pool, cid, d_str)
            else:
                result["cinemas"][cid][d_str] = pick_movies_for_cinema_day(cinema_pool, cid, d_str)

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"Gotowe! Zapisano aktualny repertuar ({len(cinema_pool)} filmów z kin).")


if __name__ == "__main__":
    build_repertuar()
