import json
import re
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
        if d.weekday() in (1, 3, 4):
            continue
        dates.append(d.strftime("%Y-%m-%d"))
    return dates


def click_and_verify_date(page, date_iso):
    """
    Klika przycisk daty w kalendarzu kina i zwraca True TYLKO wtedy,
    gdy dany dzień faktycznie istnieje w kalendarzu kina i został aktywowany.
    Jeśli kino nie ma jeszcze opublikowanego repertuaru na ten dzień -> zwraca False.
    """
    dt = datetime.strptime(date_iso, "%Y-%m-%d")
    day_str = str(dt.day)
    day_padded = dt.strftime("%d.%m")
    day_slash = dt.strftime("%d/%m")

    result = page.evaluate(
        """({ dateIso, dayStr, dayPadded, daySlash }) => {
            // Szukamy wyłącznie elementów w pasku wyboru daty / kalendarzu
            const dateContainers = Array.from(document.querySelectorAll(
                '[class*="calendar"], [class*="date"], [class*="day"], [role="tablist"], nav, ul'
            ));

            let matchedBtn = null;

            // 1. Najpierw szukamy dokładnego dopasowania po atrybucie data-date / href
            const exactAttr = document.querySelector(
                `[data-date="${dateIso}"], [data-day="${dateIso}"], a[href*="${dateIso}"], button[data-date*="${dateIso}"]`
            );
            if (exactAttr && exactAttr.offsetParent !== null) {
                matchedBtn = exactAttr;
            }

            // 2. Jeśli brak atrybutu ISO, szukamy przycisku z datą "14.12" (nie samej cyfry "14", żeby nie mylić miesięcy!)
            if (!matchedBtn) {
                const allBtns = Array.from(document.querySelectorAll('a, button, li, [role="tab"]'));
                for (const el of allBtns) {
                    if (el.offsetParent === null) continue;
                    const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (txt.length > 35) continue;
                    if (txt.includes(dayPadded) || txt.includes(daySlash)) {
                        matchedBtn = el;
                        break;
                    }
                }
            }

            if (!matchedBtn) {
                return { found: false };
            }

            // Sprawdzamy, czy przycisk nie jest zablokowany (disabled)
            const cls = (matchedBtn.className || '').toString().toLowerCase();
            if (matchedBtn.disabled || cls.includes('disabled') || matchedBtn.getAttribute('aria-disabled') === 'true') {
                return { found: false };
            }

            matchedBtn.click();
            return { found: true, text: (matchedBtn.innerText || '').trim() };
        }""",
        {
            "dateIso": date_iso,
            "dayStr": day_str,
            "dayPadded": day_padded,
            "daySlash": day_slash,
        },
    )

    if not result or not result.get("found"):
        return False

    page.wait_for_timeout(1600)
    return True


def extract_movies_from_active_day(page):
    """
    Pobiera wyłącznie filmy z aktywnej listy seansów bieżącego dnia.
    Ignoruje sekcje 'Wkrótce', 'Zapowiedzi' oraz pozycje bez klikalnych godzin.
    """
    movies = page.evaluate(
        """() => {
            const timeRegex = /^([01]?\\d|2[0-3]):[0-5]\\d$/;
            const forbiddenWords = ['zapowiedzi', 'wkrótce', 'wkrotce', 'niebawem', 'coming soon', 'przedsprzedaż', 'w kinach od'];
            const results = [];
            const seenTitles = new Set();

            const isForbidden = (el) => {
                let curr = el;
                while (curr && curr !== document.body) {
                    const cls = (curr.className || '').toString().toLowerCase();
                    const id = (curr.id || '').toLowerCase();
                    if (forbiddenWords.some(w => cls.includes(w) || id.includes(w))) return true;
                    const prev = curr.previousElementSibling;
                    if (prev && /^H[1-4]$/.test(prev.tagName)) {
                        const prevTxt = (prev.innerText || '').toLowerCase();
                        if (forbiddenWords.some(w => prevTxt.includes(w))) return true;
                    }
                    curr = curr.parentElement;
                }
                return false;
            };

            // Szukamy wyłącznie konkretnych kart filmów w repertuarze
            const selectors = [
                '.repertoire-item',
                '.movie-item',
                '.film-item',
                '[class*="repertoire-list"] > div',
                '[class*="repertoire"] article',
                '[class*="movie-card"]',
                '[class*="film-card"]',
                'article'
            ];

            let cards = [];
            for (const sel of selectors) {
                const found = Array.from(document.querySelectorAll(sel)).filter(el => el.offsetParent !== null);
                if (found.length > 0) {
                    cards = found;
                    break;
                }
            }

            for (const card of cards) {
                if (isForbidden(card)) continue;

                const fullText = (card.innerText || '').toLowerCase();
                if (forbiddenWords.some(w => fullText.includes(w))) continue;

                // Zbieramy wyłącznie godziny seansów (elementy klikalne lub badge z godziną HH:MM)
                const timeNodes = Array.from(card.querySelectorAll('a, button, span'));
                const timesSet = new Set();

                for (const node of timeNodes) {
                    if (node.children.length > 1) continue;
                    const t = (node.innerText || '').trim();
                    if (timeRegex.test(t)) {
                        const cls = (node.className || '').toString().toLowerCase();
                        if (!node.disabled && !cls.includes('disabled') && !cls.includes('inactive')) {
                            timesSet.add(t);
                        }
                    }
                }

                const times = Array.from(timesSet).sort();
                if (times.length === 0) continue;

                const titleEl = card.querySelector('h2, h3, h4, .title, [class*="title"], a[href*="/film/"], a[href*="/filmy/"]');
                if (!titleEl) continue;

                const title = (titleEl.innerText || '').trim().split('\\n')[0].trim();
                if (!title || title.length < 2 || timeRegex.test(title)) continue;

                const key = title.toLowerCase();
                if (seenTitles.has(key)) continue;
                seenTitles.add(key);

                const genreEl = card.querySelector('.genre, [class*="genre"], [class*="category"]');
                const genre = genreEl ? (genreEl.innerText || '').trim().split('\\n')[0].slice(0, 60) : '';

                const imgEl = card.querySelector('img');
                let poster = '';
                if (imgEl) {
                    poster = imgEl.getAttribute('src') || imgEl.getAttribute('data-src') || '';
                    if (poster && poster.startsWith('/')) {
                        poster = window.location.origin + poster;
                    }
                }

                results.push({ title, genre, poster, times });
            }

            return results;
        }"""
    )
    return movies or []


def scrape_helios(page, base_url, target_dates):
    schedule = {}
    try:
        page.goto(base_url, wait_until="domcontentloaded", timeout=25000)
        accept_cookies(page)
        page.wait_for_timeout(1800)
    except Exception as e:
        print(f"[Helios {base_url}] Błąd otwarcia: {e}")
        return schedule

    for date_iso in target_dates:
        try:
            # Jeśli tej daty nie ma jeszcze w kalendarzu Heliosa -> pomijamy (nie kopiujemy dzisiejszych filmów!)
            if not click_and_verify_date(page, date_iso):
                continue

            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(600)

            movies = extract_movies_from_active_day(page)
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
            # Jeśli Multikino nie ma jeszcze tej daty w kalendarzu -> pomijamy!
            if not click_and_verify_date(page, date_iso):
                continue

            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(600)

            movies = extract_movies_from_active_day(page)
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

        parsed_by_date = page.evaluate(
            """(targetDates) => {
                const monthsMap = {
                    'stycznia': '01', 'lutego': '02', 'marca': '03', 'kwietnia': '04',
                    'maja': '05', 'czerwca': '06', 'lipca': '07', 'sierpnia': '08',
                    'września': '09', 'października': '10', 'listopada': '11', 'grudnia': '12'
                };
                const result = {};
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
