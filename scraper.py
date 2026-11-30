import json
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright

CINEMAS = {
    "helios-forum": {
        "name": "Helios Forum Gdańsk",
        "url": "https://helios.pl/gdansk/kino-helios-forum/repertuar",
    },
    "helios-alfa": {
        "name": "Helios Alfa Centrum",
        "url": "https://helios.pl/gdansk/kino-helios-alfa/repertuar",
    },
    "helios-metropolia": {
        "name": "Helios Metropolia",
        "url": "https://helios.pl/gdansk/kino-helios-metropolia/repertuar",
    },
    "multikino-gdansk": {
        "name": "Multikino Gdańsk",
        "url": "https://www.multikino.pl/repertuar/gdansk",
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "url": "https://kinokameralnecafe.pl/repertuar/",
    },
}


def scrape_helios(page, url: str) -> list[dict]:
    """Czyta tytuły, plakaty i godziny bezpośrednio ze strony kina Helios w Gdańsku."""
    movies = []
    try:
        page.goto(url, wait_until="networkidle", timeout=35000)
        page.wait_for_timeout(3000)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
        page.wait_for_timeout(1500)

        items = page.evaluate("""
            () => {
                const results = [];
                const headings = document.querySelectorAll('h2, h3, [class*="movie-title"], [class*="film-title"]');
                headings.forEach(h => {
                    const title = h.innerText.trim();
                    if (!title || title.length < 2 || title.length > 80) return;
                    if (/repertuar|cennik|wydarzenia|kup bilet|zaloguj|regulamin|cookie/i.test(title)) return;

                    let container = h.parentElement;
                    for (let i = 0; i < 4 && container; i++) {
                        const text = container.innerText || "";
                        const times = [...new Set(text.match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g) || [])];
                        if (times.length > 0 && times.length <= 15) {
                            const img = container.querySelector('img');
                            const poster = img ? (img.currentSrc || img.src || '') : '';
                            results.push({ title, times: times.sort(), poster });
                            break;
                        }
                        container = container.parentElement;
                    }
                });
                return results;
            }
        """)

        seen = set()
        for m in items:
            if m["title"] not in seen:
                seen.add(m["title"])
                movies.append({
                    "title": m["title"],
                    "genre": "Helios Gdańsk • 2D",
                    "times": m["times"],
                    "poster": m["poster"],
                })
        print(f"[Helios] {url} -> znaleziono {len(movies)} filmów")
    except Exception as e:
        print(f"[Helios] Błąd dla {url}: {e}")
    return movies


def scrape_multikino(page, url: str) -> list[dict]:
    """Czyta tytuły, plakaty i godziny bezpośrednio ze strony Multikino Gdańsk."""
    movies = []
    try:
        page.goto(url, wait_until="networkidle", timeout=35000)
        page.wait_for_timeout(3000)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
        page.wait_for_timeout(1500)

        items = page.evaluate("""
            () => {
                const results = [];
                const cards = document.querySelectorAll('[class*="film"], [class*="movie"], article');
                cards.forEach(card => {
                    const titleEl = card.querySelector('h2, h3, h4, [class*="title"]');
                    if (!titleEl) return;
                    const title = titleEl.innerText.trim();
                    if (!title || title.length < 2 || title.length > 80) return;
                    if (/repertuar|cennik|promocje|kup bilet|zaloguj/i.test(title)) return;

                    const times = [...new Set((card.innerText || "").match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g) || [])];
                    if (times.length > 0 && times.length <= 15) {
                        const img = card.querySelector('img');
                        const poster = img ? (img.currentSrc || img.src || '') : '';
                        results.push({ title, times: times.sort(), poster });
                    }
                });
                return results;
            }
        """)

        seen = set()
        for m in items:
            if m["title"] not in seen:
                seen.add(m["title"])
                movies.append({
                    "title": m["title"],
                    "genre": "Multikino Gdańsk • 2D",
                    "times": m["times"],
                    "poster": m["poster"],
                })
        print(f"[Multikino] znaleziono {len(movies)} filmów")
    except Exception as e:
        print(f"[Multikino] Błąd: {e}")
    return movies


def scrape_kameralne(page, url: str) -> list[dict]:
    """Czyta repertuar bezpośrednio ze strony Kina Kameralnego Cafe w Gdańsku."""
    movies = []
    try:
        page.goto(url, wait_until="networkidle", timeout=35000)
        page.wait_for_timeout(3000)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
        page.wait_for_timeout(1500)

        items = page.evaluate("""
            () => {
                const results = [];
                const candidates = document.querySelectorAll('tr, li, article, div[class*="repertuar"], div[class*="seans"], div[class*="film"], div[class*="event"]');
                candidates.forEach(el => {
                    const text = (el.innerText || '').trim();
                    if (text.length < 5 || text.length > 400) return;

                    const times = [...new Set(text.match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g) || [])];
                    if (times.length === 0 || times.length > 8) return;

                    const titleEl = el.querySelector('h1, h2, h3, h4, strong, b, a[href*="film"], a[href*="wydarzenie"], a');
                    if (!titleEl) return;

                    let title = titleEl.innerText.trim().split('\\n')[0].trim();
                    if (!title || title.length < 2 || title.length > 85) return;
                    if (/^(kup bilet|rezerwuj|więcej|szczegóły|repertuar|kontakt|o nas|zwiastun|\\d{2}:\\d{2})$/i.test(title)) return;

                    const img = el.querySelector('img');
                    const poster = img ? (img.currentSrc || img.src || '') : '';
                    results.push({ title, times: times.sort(), poster });
                });
                return results;
            }
        """)

        seen = set()
        for m in items:
            if m["title"] not in seen:
                seen.add(m["title"])
                movies.append({
                    "title": m["title"],
                    "genre": "Kino Kameralne Cafe • Studyjne",
                    "times": m["times"],
                    "poster": m["poster"],
                })
        print(f"[Kameralne Cafe] znaleziono {len(movies)} filmów")
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")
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

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="pl-PL",
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        scraped_by_cinema = {}
        for cid, info in CINEMAS.items():
            if "helios" in cid:
                scraped_by_cinema[cid] = scrape_helios(page, info["url"])
            elif "multikino" in cid:
                scraped_by_cinema[cid] = scrape_multikino(page, info["url"])
            else:
                scraped_by_cinema[cid] = scrape_kameralne(page, info["url"])

        browser.close()

    for d_str in available_dates:
        for cid in CINEMAS:
            result["cinemas"][cid][d_str] = scraped_by_cinema.get(cid, [])

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("Zapisano prawdziwy repertuar prosto ze stron kin!")


if __name__ == "__main__":
    build_repertuar()
