import json
import re
import time
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright

DAYS_AHEAD = 28

HELIOS_CINEMAS = {
    "helios-forum": "https://helios.pl/gdansk/kino-helios-forum/repertuar",
    "helios-alfa": "https://helios.pl/gdansk/kino-helios-alfa/repertuar",
    "helios-metropolia": "https://helios.pl/gdansk/kino-helios-metropolia/repertuar",
}

MULTIKINO_URL = "https://www.multikino.pl/repertuar/gdansk"
KAMERALNE_URL = "https://kinokameralnecafe.pl/repertuar/"

TIME_PATTERN = re.compile(r"\b([01]?\d|2[0-3]):[0-5]\d\b")

# Słowa kluczowe oznaczające sekcje zapowiedzi / przedpremier bez seansów w danym dniu
FORBIDDEN_SECTION_WORDS = (
    "zapowiedzi",
    "wkrótce",
    "wkrotce",
    "niebawem",
    "coming soon",
    "przedsprzedaż",
    "przedsprzedaz",
)


def accept_cookies(page):
    selectors = [
        "#onetrust-accept-btn-handler",
        "button:has-text('Akceptuję')",
        "button:has-text('Akceptuj wszystko')",
        "button:has-text('Zgadzam się')",
        "button:has-text('Zaakceptuj')",
        "button:has-text('Przejdź do serwisu')",
        "[aria-label*='Akceptuj']",
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=1200):
                btn.click(timeout=1500)
                page.wait_for_timeout(400)
                break
        except Exception:
            pass


def get_target_dates():
    today = datetime.now().date()
    dates = []
    for i in range(DAYS_AHEAD):
        d = today + timedelta(days=i)
        # Pomijamy wtorki (1), czwartki (3), piątki (4) zgodnie z kalendarzem na stronie
        if d.weekday() in (1, 3, 4):
            continue
        dates.append(d.strftime("%Y-%m-%d"))
    return dates


def select_date_on_page(page, date_iso):
    """Próbuje przełączyć widok repertuaru na konkretną datę YYYY-MM-DD."""
    dt = datetime.strptime(date_iso, "%Y-%m-%d")
    day_str = str(dt.day)
    day_padded = dt.strftime("%d.%m")

    # 1. Bezpośrednie atrybuty data-date / href zawierające datę
    date_selectors = [
        f"[data-date='{date_iso}']",
        f"[data-day='{date_iso}']",
        f"a[href*='{date_iso}']",
        f"button[data-date*='{date_iso}']",
        f"button:has-text('{day_padded}')",
        f"a:has-text('{day_padded}')",
    ]
    for sel in date_selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=800):
                loc.click(timeout=1500)
                page.wait_for_timeout(1200)
                return True
        except Exception:
            pass

    # 2. Szukanie przycisku dnia w pasku dat (np. "14")
    try:
        clicked = page.evaluate(
            """({ dateIso, dayStr, dayPadded }) => {
                const candidates = Array.from(document.querySelectorAll('a, button, li, [role="tab"]'));
                for (const el of candidates) {
                    const txt = (el.innerText || '').trim();
                    const attr = (el.getAttribute('data-date') || el.getAttribute('href') || '');
                    if (attr.includes(dateIso) || txt.includes(dayPadded) || txt === dayStr) {
                        if (el.offsetParent !== null) {
                            el.click();
                            return true;
                        }
                    }
                }
                return false;
            }""",
            {"dateIso": date_iso, "dayStr": day_str, "dayPadded": day_padded},
        )
        if clicked:
            page.wait_for_timeout(1200)
            return True
    except Exception:
        pass

    return False


def extract_movies_strict(page):
    """
    Wyciąga wyłącznie filmy, które:
    - NIE znajdują się w sekcji Zapowiedzi / Wkrótce / Przedsprzedaż,
    - posiadają faktyczne godziny seansów (HH:MM) przypisane do danego dnia.
    """
    raw_movies = page.evaluate(
        """(forbiddenWords) => {
            const timeRegex = /^([01]?\\d|2[0-3]):[0-5]\\d$/;
            const results = [];
            const seenTitles = new Set();

            const isInsideForbiddenSection = (el) => {
                let curr = el;
                while (curr && curr !== document.body) {
                    const cls = (curr.className || '').toString().toLowerCase();
                    const id = (curr.id || '').toLowerCase();
                    if (forbiddenWords.some(w => cls.includes(w) || id.includes(w))) {
                        return true;
                    }
                    const heading = curr.querySelector(':scope > h1, :scope > h2, :scope > h3, :scope > .section-title');
                    if (heading) {
                        const hText = (heading.innerText || '').toLowerCase();
                        if (forbiddenWords.some(w => hText.includes(w))) {
                            return true;
                        }
                    }
                    curr = curr.parentElement;
                }
                return false;
            };

            // Szukamy kontenerów pojedynczych filmów
            const cardSelectors = [
                '.repertoire-item',
                '.movie-item',
                '.film-item',
                '[class*="repertoire"] article',
                '[class*="movie-card"]',
                '[class*="film-card"]',
                'article'
            ];

            let cards = [];
            for (const sel of cardSelectors) {
                const found = Array.from(document.querySelectorAll(sel));
                if (found.length > 0) {
                    cards = found;
                    break;
                }
            }

            // Jeśli brak dedykowanych kart, szukamy po nagłówkach tytułów z pobliskimi godzinami
            if (cards.length === 0) {
                cards = Array.from(document.querySelectorAll('div, li, section')).filter(el => {
                    const h = el.querySelector('h2, h3, h4, .title, [class*="title"]');
                    if (!h) return false;
                    const text = el.innerText || '';
                    return /\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/.test(text) && text.length < 1500;
                });
            }

            for (const card of cards) {
                if (card.offsetParent === null) continue;
                if (isInsideForbiddenSection(card)) continue;

                const cardTextLower = (card.innerText || '').toLowerCase();
                // Odrzucamy karty opisane jako "premiera od..." bez aktualnych seansów
                if (cardTextLower.includes('w kinach od') || cardTextLower.includes('premiera:')) {
                    continue;
                }

                // Zbieramy wyłącznie klikalne godziny seansów (a, button, span z czystą godziną HH:MM)
                const timeElements = Array.from(card.querySelectorAll('a, button, span, div'));
                const timesSet = new Set();

                for (const tEl of timeElements) {
                    if (tEl.children.length > 1) continue;
                    const rawT = (tEl.innerText || '').trim();
                    const match = rawT.match(/^([01]?\\d|2[0-3]):[0-5]\\d$/);
                    if (match) {
                        // Ignorujemy nieaktywne / wyszarzone przyciski seansów
                        const cls = (tEl.className || '').toString().toLowerCase();
                        if (tEl.disabled || cls.includes('disabled') || cls.includes('inactive')) {
                            continue;
                        }
                        timesSet.add(match[0]);
                    }
                }

                const times = Array.from(timesSet).sort();
                // KLUCZOWE: Jeśli film nie ma żadnej godziny seansu w tym dniu -> pomijamy go!
                if (times.length === 0) continue;

                const titleEl = card.querySelector('h2, h3, h4, .title, [class*="title"], a[href*="/film/"], a[href*="/filmy/"]');
                if (!titleEl) continue;

                let title = (titleEl.innerText || '').trim().split('\\n')[0].trim();
                if (!title || title.length < 2 || timeRegex.test(title)) continue;
                if (forbiddenWords.some(w => title.toLowerCase().includes(w))) continue;

                const normTitle = title.toLowerCase();
                if (seenTitles.has(normTitle)) continue;
                seenTitles.add(normTitle);

                const genreEl = card.querySelector('.genre, [class*="genre"], [class*="category"], [class*="meta"]');
                const genre = genreEl ? (genreEl.innerText || '').trim().split('\\n')[0].slice(0, 60) : '';

                const imgEl = card.querySelector('img');
                let poster = '';
                if (imgEl) {
                    poster = imgEl.getAttribute('src') || imgEl.getAttribute('data-src') || '';
                    if (poster && poster.startsWith('/')) {
                        poster = window.location.origin + poster;
                    }
                }

                results.push({
                    title,
                    genre,
                    poster,
                    times
                });
            }

            return results;
        }""",
        list(FORBIDDEN_SECTION_WORDS),
    )

    return raw_movies or []


def scrape_helios(page, base_url, target_dates):
    schedule = {}
    for date_iso in target_dates:
        try:
            url = f"{base_url}?date={date_iso}"
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            accept_cookies(page)
            page.wait_for_timeout(1500)
            select_date_on_page(page, date_iso)

            # Przewinięcie strony, aby załadować lazy-loadowane pozycje repertuaru
            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(700)

            movies = extract_movies_strict(page)
            if movies:
                schedule[date_iso] = movies
        except Exception as e:
            print(f"[Helios {base_url} | {date_iso}] Błąd: {e}")
    return schedule


def scrape_multikino(page, target_dates):
    schedule = {}
    try:
        page.goto(MULTIKINO_URL, wait_until="domcontentloaded", timeout=25000)
        accept_cookies(page)
        page.wait_for_timeout(2000)
    except Exception as e:
        print(f"[Multikino] Błąd otwarcia: {e}")
        return schedule

    for date_iso in target_dates:
        try:
            switched = select_date_on_page(page, date_iso)
            if not switched:
                page.goto(f"{MULTIKINO_URL}?date={date_iso}", wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(1500)

            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(700)

            movies = extract_movies_strict(page)
            if movies:
                schedule[date_iso] = movies
        except Exception as e:
            print(f"[Multikino | {date_iso}] Błąd: {e}")
    return schedule


def scrape_kameralne(page, target_dates):
    schedule = {}
    try:
        page.goto(KAMERALNE_URL, wait_until="domcontentloaded", timeout=25000)
        accept_cookies(page)
        page.wait_for_timeout(1800)

        # Kino Kameralne Cafe często wyświetla cały tydzień/miesiąc z nagłówkami dat
        parsed_by_date = page.evaluate(
            """(targetDates) => {
                const monthsMap = {
                    'stycznia': '01', 'lutego': '02', 'marca': '03', 'kwietnia': '04',
                    'maja': '05', 'czerwca': '06', 'lipca': '07', 'sierpnia': '08',
                    'września': '09', 'października': '10', 'listopada': '11', 'grudnia': '12'
                };
                const result = {};
                const year = new Date().getFullYear();

                const blocks = Array.from(document.querySelectorAll('article, .repertoire-day, .event-item, .film-row, tr, li'));
                for (const b of blocks) {
                    const txt = (b.innerText || '').trim();
                    if (!txt) continue;

                    const timeMatches = txt.match(/\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g);
                    if (!timeMatches || timeMatches.length === 0) continue;

                    let matchedIso = null;
                    for (const iso of targetDates) {
                        const [y, m, d] = iso.split('-');
                        const dInt = String(parseInt(d, 10));
                        if (txt.includes(iso) || txt.includes(`${d}.${m}`)) {
                            matchedIso = iso;
                            break;
                        }
                        for (const [mName, mNum] of Object.entries(monthsMap)) {
                            if (mNum === m && (txt.toLowerCase().includes(`${dInt} ${mName}`) || txt.toLowerCase().includes(`${d} ${mName}`))) {
                                matchedIso = iso;
                                break;
                            }
                        }
                        if (matchedIso) break;
                    }

                    if (!matchedIso) continue;

                    const titleEl = b.querySelector('h2, h3, h4, a[href*="/film"], a[href*="/wydarzenie"], strong');
                    if (!titleEl) continue;
                    const title = (titleEl.innerText || '').trim().split('\\n')[0].trim();
                    if (!title || title.length < 2) continue;

                    if (!result[matchedIso]) result[matchedIso] = [];
                    const existing = result[matchedIso].find(x => x.title.toLowerCase() === title.toLowerCase());
                    if (existing) {
                        existing.times = Array.from(new Set([...existing.times, ...timeMatches])).sort();
                    } else {
                        const img = b.querySelector('img');
                        result[matchedIso].push({
                            title,
                            genre: 'Kino Studyjne',
                            poster: img ? (img.getAttribute('src') || '') : '',
                            times: Array.from(new Set(timeMatches)).sort()
                        });
                    }
                }
                return result;
            }""",
            target_dates,
        )

        if parsed_by_date:
            schedule.update(parsed_by_date)
    except Exception as e:
        print(f"[Kameralne Cafe] Błąd: {e}")

    return schedule


def main():
    target_dates = get_target_dates()
    output = {
        "updated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cinemas": {
            "helios-forum": {},
            "helios-alfa": {},
            "helios-metropolia": {},
            "multikino-gdansk": {},
            "kameralne-cafe": {},
        },
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="pl-PL",
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        for cinema_id, url in HELIOS_CINEMAS.items():
            print(f"Pobieram repertuar dla: {cinema_id}...")
            output["cinemas"][cinema_id] = scrape_helios(page, url, target_dates)

        print("Pobieram repertuar dla: multikino-gdansk...")
        output["cinemas"]["multikino-gdansk"] = scrape_multikino(page, target_dates)

        print("Pobieram repertuar dla: kameralne-cafe...")
        output["cinemas"]["kameralne-cafe"] = scrape_kameralne(page, target_dates)

        browser.close()

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("Zapisano repertuar.json pomyślnie.")


if __name__ == "__main__":
    main()
