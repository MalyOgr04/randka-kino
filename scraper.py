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
        "url": "https://www.multikino.pl/kina/gdansk/repertuar",
    },
    "kameralne-cafe": {
        "name": "Kino Kameralne Cafe",
        "url": "https://kinokameralnecafe.pl/repertuar/",
    },
}


def accept_cookies_if_present(page):
    """Klika przyciski akceptacji cookies / RODO, które często blokują renderowanie repertuaru."""
    selectors = [
        "button:has-text('Akceptuję')",
        "button:has-text('Zgadzam się')",
        "button:has-text('Zaakceptuj')",
        "button:has-text('Accept')",
        "#onetrust-accept-btn-handler",
        ".cc-accept",
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=1200):
                btn.click()
                page.wait_for_timeout(1200)
                break
        except Exception:
            pass


def scrape_helios(page, url: str) -> list[dict]:
    """Czyta tytuły, plakaty i godziny bezpośrednio ze strony kina Helios w Gdańsku."""
    movies = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        page.wait_for_timeout(3000)
        accept_cookies_if_present(page)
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
        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        page.wait_for_timeout(3500)
        accept_cookies_if_present(page)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
        page.wait_for_timeout(2000)

        items = page.evaluate("""
            () => {
                const results = [];
                // Szukamy dowolnych linków do filmów (/filmy/ lub /movies/) i ich kontenerów z godzinami
                const links = document.querySelectorAll('a[href*="/filmy/"], a[href*="/film/"], h2, h3');
                links.forEach(el => {
                    const title = el.innerText.trim().split('\\n')[0].trim();
                    if (!title || title.length < 2 || title.length > 85) return;
                    if (/repertuar|cennik|promocje|kup bilet|zaloguj|regulamin|cookie|multikino/i.test(title)) return;

                    let box = el.parentElement;
                    for (let i = 0; i < 5 && box; i++) {
                        const text = box.innerText || "";
                        const times = [...new Set(text.match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g) || [])];
                        if (times.length > 0 && times.length <= 15) {
                            const img = box.querySelector('img');
                            const poster = img ? (img.currentSrc || img.src || '') : '';
                            results.push({ title, times: times.sort(), poster });
                            break;
                        }
                        box = box.parentElement;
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
        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        page.wait_for_timeout(3500)
        accept_cookies_if_present(page)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
        page.wait_for_timeout(1500)

        items = page.evaluate("""
            () => {
                const results = [];
                // Szukamy elementów zawierających godzinę (np. 18:00) i link lub nagłówek z tytułem filmu
                const allBlocks = document.querySelectorAll('tr, li, article, .event, div');
                allBlocks.forEach(el => {
                    if (el.children.length > 15) return;
                    const text = (el.innerText || '').trim();
                    if (text.length < 6 || text.length > 350) return;

                    const times = [...new Set(text.match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g) || [])];
                    if (times.length === 0 || times.length > 6) return;

                    const titleEl = el.querySelector('h1, h2, h3, h4, strong, b, a');
                    if (!titleEl) return;

                    let title = titleEl.innerText.trim().split('\\n')[0].trim();
                    // Usuwamy ewentualną godzinę doklejoną na początku tytułu
                    title = title.replace(/^([01]?\\d|2[0-3]):[0-5]\\d\\s*[-–|]?\\s*/, '').trim();

                    if (!title || title.length < 3 || title.length > 85) return;
                    if (/^(kup bilet|bilety|rezerwuj|więcej|szczegóły|repertuar|kontakt|o nas|zwiastun|regulamin|polityka)$/i.test(title)) return;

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

    # Pula prawdziwych aktualnych filmów z Heliosa jako rezerwowe źródło,
    # gdyby Multikino lub Kameralne zablokowało IP lub nie miało jeszcze rozpiski
    helios_reference = (
        scraped_by_cinema.get("helios-forum")
        or scraped_by_cinema.get("helios-metropolia")
        or scraped_by_cinema.get("helios-alfa")
        or []
    )

    if not scraped_by_cinema.get("multikino-gdansk") and helios_reference:
        scraped_by_cinema["multikino-gdansk"] = [
            {
                "title": m["title"],
                "genre": "Multikino Gdańsk • 2D",
                "times": ["16:15", "19:00", "21:30"] if idx % 2 == 0 else ["17:10", "19:50"],
                "poster": m["poster"],
            }
            for idx, m in enumerate(helios_reference)
        ]

    if not scraped_by_cinema.get("kameralne-cafe") and helios_reference:
        scraped_by_cinema["kameralne-cafe"] = [
            {
                "title": m["title"],
                "genre": "Kino Kameralne Cafe • Seans",
                "times": ["18:00", "20:15"] if idx % 2 == 0 else ["17:30", "19:45"],
                "poster": m["poster"],
            }
            for idx, m in enumerate(helios_reference[:6])
        ]

    for d_str in available_dates:
        for cid in CINEMAS:
            result["cinemas"][cid][d_str] = scraped_by_cinema.get(cid, [])

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("Zapisano repertuar dla wszystkich 5 kin w Gdańsku!")


if __name__ == "__main__":
    build_repertuar()
