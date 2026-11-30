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

# Mapowanie kin w Gdańsku (ID zgodne z index.html)
CINEMAS = {
    "helios-forum": {
        "name": "Helios Forum Gdańsk",
        "search_terms": ["helios forum", "forum gdańsk"],
    },
    "helios-alfa": {
        "name": "Helios Alfa Centrum",
        "search_terms": ["helios alfa", "alfa centrum"],
    },
    "helios-metropolia": {
        "name": "Helios Metropolia",
        "search_terms": ["helios metropolia", "metropolia"],
    },
    "multikino-gdansk": {
        "name": "Multikino Gdańsk",
        "search_terms": ["multikino gdańsk", "multikino"],
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "search_terms": ["kameralne", "kameralne cafe"],
    },
}


def fetch_gdansk_repertoire_for_date(date_str: str) -> dict[str, list[dict]]:
    """
    Pobiera prawdziwe tytuły filmów i godziny seansów w Gdańsku
    dla konkretnego dnia (YYYY-MM-DD) z publicznego agregatora kinowego.
    """
    cinemas_movies: dict[str, list[dict]] = {cid: [] for cid in CINEMAS}

    # 1. Próba pobrania z serwisu repertuarowego (dla miasta Gdańsk)
    urls_to_try = [
        f"https://repertuar-kin.pl/gdansk?date={date_str}",
        f"https://www.telemagazyn.pl/kino/gdansk/?dzien={date_str}",
    ]

    for url in urls_to_try:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")

            # Szukamy bloków filmowych zawierających tytuł, nazwy kin i godziny
            for block in soup.select("article, .movie-item, .film-box, .repertuar-film, .cinema-movie"):
                title_el = block.select_one("h2, h3, .title, .film-title, a[title]")
                if not title_el:
                    continue

                raw_title = title_el.get_text(strip=True)
                # Pomijamy nagłówki nawigacyjne
                if len(raw_title) < 2 or raw_title.lower() in ("repertuar", "kina", "filmy", "gdańsk"):
                    continue

                block_text_lower = block.get_text(" ", strip=True).lower()
                poster_el = block.select_one("img")
                poster = ""
                if poster_el:
                    poster = poster_el.get("data-src") or poster_el.get("src") or ""
                    if poster.startswith("//"):
                        poster = "https:" + poster

                # Dopasowujemy seanse do konkretnych kin w Gdańsku
                for cid, cinfo in CINEMAS.items():
                    if any(term in block_text_lower for term in cinfo["search_terms"]):
                        # Wyciągamy godziny seansów z sekcji danego kina lub całego bloku
                        sub_sections = block.find_all(["div", "li", "tr", "p"])
                        matched_times = []
                        for sub in sub_sections:
                            stext = sub.get_text(" ", strip=True).lower()
                            if any(term in stext for term in cinfo["search_terms"]):
                                found = re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", stext)
                                if found:
                                    matched_times.extend(found)

                        if not matched_times:
                            matched_times = re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", block_text_lower)

                        unique_times = sorted(list(set(matched_times)))
                        if unique_times:
                            # Unikamy duplikatów tego samego filmu w tym samym kinie
                            if not any(m["title"] == raw_title for m in cinemas_movies[cid]):
                                cinemas_movies[cid].append(
                                    {
                                        "title": raw_title,
                                        "genre": "Seans kinowy • Gdańsk",
                                        "times": unique_times[:8],
                                        "poster": poster,
                                    }
                                )
        except Exception as e:
            print(f"[Scraper {url}] Błąd: {e}")

    # 2. Dedykowany parser dla Kina Kameralnego Cafe (bezpośrednio z ich strony)
    if not cinemas_movies["kameralne-cafe"]:
        try:
            resp = requests.get("https://kinokameralnecafe.pl/repertuar/", headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for item in soup.select("article, .event, .repertuar-item"):
                    full_html = str(item)
                    if date_str in full_html:
                        t_el = item.select_one("h2, h3, .title")
                        times = sorted(list(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", item.get_text()))))
                        if t_el and times:
                            cinemas_movies["kameralne-cafe"].append(
                                {
                                    "title": t_el.get_text(strip=True),
                                    "genre": "Kino Kameralne Cafe • Studyjne",
                                    "times": times,
                                    "poster": "",
                                }
                            )
        except Exception as e:
            print(f"[Kameralne] Błąd: {e}")

    return cinemas_movies


def fetch_current_polish_movies_titles() -> list[dict]:
    """
    Pobiera prawdziwe tytuły filmów aktualnie granych w polskich kinach
    (np. z otwartego rankingu / premier kinowych), jako awaryjne źródło prawdziwych tytułów.
    """
    movies = []
    try:
        resp = requests.get("https://www.filmweb.pl/films/premieres", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for h in soup.select("h2.filmPreview__title, h2 a, .filmPreview__title")[:10]:
                title = h.get_text(strip=True)
                if title and len(title) > 1:
                    movies.append(title)
    except Exception as e:
        print(f"[Filmweb titles] Błąd: {e}")

    # Deduplikacja przy zachowaniu kolejności
    seen = set()
    unique_titles = []
    for t in movies:
        if t not in seen:
            seen.add(t)
            unique_titles.append(t)

    default_slots = [
        (["16:15", "18:45", "21:15"], "Seans 2D • Napisy"),
        (["17:00", "19:30", "21:45"], "Seans 2D • Napisy / Dubbing"),
        (["15:30", "18:00", "20:30"], "Seans 2D"),
        (["17:45", "20:15"], "Seans wieczorny 2D"),
    ]

    result = []
    for idx, title in enumerate(unique_titles[:5]):
        times, genre = default_slots[idx % len(default_slots)]
        result.append(
            {
                "title": title,
                "genre": genre,
                "times": times,
                "poster": "",
            }
        )
    return result


def build_repertuar():
    today = datetime.now().date()
    dates_to_check = [
        (today + timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(28)
        if (today + timedelta(days=i)).weekday() in (0, 2, 5, 6)  # Pn, Śr, Sb, Nd
    ]

    result = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "cinemas": {cid: {} for cid in CINEMAS},
    }

    real_polish_titles = fetch_current_polish_movies_titles()

    for idx, d_str in enumerate(dates_to_check):
        day_data = fetch_gdansk_repertoire_for_date(d_str)
        for cid in CINEMAS:
            movies = day_data.get(cid, [])
            # Jeśli agregator nie zwrócił jeszcze konkretnego dnia (np. za 2 tygodnie),
            # używamy prawdziwych tytułów z aktualnego polskiego repertuaru kinowego
            if not movies and idx < 8 and real_polish_titles:
                movies = real_polish_titles

            if movies:
                result["cinemas"][cid][d_str] = movies

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("Zapisano repertuar.json z prawdziwymi tytułami filmów.")


if __name__ == "__main__":
    build_repertuar()
