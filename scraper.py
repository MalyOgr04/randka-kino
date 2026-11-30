import json
import os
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

MONTHS_PL_GEN = {
    1: "stycznia", 2: "lutego", 3: "marca", 4: "kwietnia",
    5: "maja", 6: "czerwca", 7: "lipca", 8: "sierpnia",
    9: "września", 10: "października", 11: "listopada", 12: "grudnia",
}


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
            if btn.is_visible(timeout=1000):
                btn.click(timeout=1200)
                page.wait_for_timeout(300)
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


def ensure_date_selected(page, date_iso):
    """
    Przełącza kalendarz kina na dokładnie wskazany dzień (date_iso)
    i weryfikuje, czy strona faktycznie wyświetla ten dzień.
    """
    dt = datetime.strptime(date_iso, "%Y-%m-%d")
    day_num = str(dt.day)
    day_padded = dt.strftime("%d.%m")
    month_name = MONTHS_PL_GEN[dt.month]

    # Próbujemy kliknąć przycisk konkretnej daty w UI kina
    clicked = page.evaluate(
        """({ dateIso, dayNum, dayPadded, monthName }) => {
            const exact = document.querySelector(
                `[data-date="${dateIso}"], [data-day="${dateIso}"], a[href*="${dateIso}"], button[data-date*="${dateIso}"]`
            );
            if (exact && exact.offsetParent !== null && !exact.disabled) {
                exact.click();
                return true;
            }

            const elements = Array.from(document.querySelectorAll('a, button, li, [role="tab"], [role="gridcell"]'));
            for (const el of elements) {
                if (el.offsetParent === null) continue;
                const cls = (el.className || '').toString().toLowerCase();
                if (el.disabled || cls.includes('disabled') || el.getAttribute('aria-disabled') === 'true') continue;

                const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                const aria = (el.getAttribute('aria-label') || '').toLowerCase();
                if (txt.length > 45) continue;

                if (
                    txt.includes(dayPadded) ||
                    txt.includes(`${dayNum} ${monthName}`) ||
                    aria.includes(`${dayNum} ${monthName}`) ||
                    aria.includes(dateIso)
                ) {
                    el.click();
                    return true;
                }
            }
            return false;
        }""",
        {
            "dateIso": date_iso,
            "dayNum": day_num,
            "dayPadded": day_padded,
            "monthName": month_name,
        },
    )

    if clicked:
        page.wait_for_timeout(1400)

    # Weryfikacja: sprawdzamy, czy na stronie w aktywnym elemencie lub URL widnieje wybrana data
    is_active_date = page.evaluate(
        """({ dateIso, dayPadded, dayNum, monthName }) => {
            if (window.location.href.includes(dateIso)) return true;

            const activeEls = Array.from(document.querySelectorAll(
                '.active, [aria-selected="true"], [aria-current="date"], [class*="active"], [class*="selected"]'
            ));
            for (const el of activeEls) {
                const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                const attr = (el.getAttribute('data-date') || el.getAttribute('href') || '').toLowerCase();
                if (
                    attr.includes(dateIso) ||
                    txt.includes(dayPadded) ||
                    txt.includes(`${dayNum} ${monthName}`)
                ) {
                    return true;
                }
            }
            return false;
        }""",
        {
            "dateIso": date_iso,
            "dayPadded": day_padded,
            "dayNum": day_num,
            "monthName": month_name,
        },
    )

    return bool(clicked or is_active_date)


def extract_movies_strict(page):
    """
    Pobiera wyłącznie filmy z aktualnie wybranego dnia, które posiadają
    klikalne godziny seansów (HH:MM) i nie są zapowiedziami/przedpremierami bez seansów.
    """
    return page.evaluate(
        """() => {
            const timeRegex = /^([01]?\\d|2[0-3]):[0-5]\\d$/;
            const forbiddenWords = [
                'zapowiedzi', 'wkrótce', 'wkrotce', 'niebawem',
                'coming soon', 'przedsprzedaż', 'w kinach od'
            ];
            const results = [];
            const seenTitles = new Set();

            const isInsideForbidden = (el) => {
                let curr = el;
                while (curr && curr !== document.body) {
                    const cls = (curr.className || '').toString().toLowerCase();
                    const id = (curr.id || '').toLowerCase();
                    if (forbiddenWords.some(w => cls.includes(w) || id.includes(w))) return true;
                    const heading = curr.querySelector(':scope > h1, :scope > h2, :scope > h3');
                    if (heading) {
                        const hTxt = (heading.innerText || '').toLowerCase();
                        if (forbiddenWords.some(w => hTxt.includes(w))) return true;
                    }
                    curr = curr.parentElement;
                }
                return false;
            };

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
                const found = Array.from(document.querySelectorAll(sel)).filter(el => el.offsetParent !== null);
                if (found.length > 0) {
                    cards = found;
                    break;
                }
            }

            for (const card of cards) {
                if (isInsideForbidden(card)) continue;

                const cardText = (card.innerText || '').toLowerCase();
                if (forbiddenWords.some(w => cardText.includes(w))) continue;

                // Zbieramy wyłącznie aktywne godziny seansów
                const timeEls = Array.from(card.querySelectorAll('a, button, span'));
                const timesSet = new Set();

                for (const el of timeEls) {
                    if (el.children.length > 1) continue;
                    const t = (el.innerText || '').trim();
                    if (timeRegex.test(t)) {
                        const cls = (el.className || '').toString().toLowerCase();
                        if (!el.disabled && !cls.includes('disabled') && !cls.includes('inactive')) {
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
                let poster = imgEl ? (imgEl.getAttribute('src') || imgEl.getAttribute('data-src') || '') : '';
                if (poster.startsWith('/')) {
                    poster = window.location.origin + poster;
                }

                results.push({ title, genre, poster, times });
            }

            return results;
        }"""
    ) or []


def scrape_cinema_by_dates(page, base_url, target_dates):
    schedule = {}
    for date_iso in target_dates:
        try:
            # Wchodzimy bezpośrednio na adres z datą
            target_url = f"{base_url}?date={date_iso}"
            page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
            accept_cookies(page)
            page.wait_for_timeout(1500)

            # Upewniamy się, że kalendarz na stronie przełączył się na date_iso
            if not ensure_date_selected(page, date_iso):
                continue

            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(600)

            movies = extract_movies_strict(page)
            if movies:
                schedule[date_iso] = movies
        except Exception as e:
            print(f"[{base_url} | {date_iso}] Błąd: {e}")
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
            output["cinemas"][cinema_id] = scrape_cinema_by_dates(page, url, target_dates)

        print("Pobieram repertuar dla: multikino-gdansk...")
        output["cinemas"]["multikino-gdansk"] = scrape_cinema_by_dates(page, MULTIKINO_URL, target_dates)

        print("Pobieram repertuar dla: kameralne-cafe...")
        output["cinemas"]["kameralne-cafe"] = scrape_kameralne(page, target_dates)

        browser.close()

    total_entries = sum(len(days) for days in output["cinemas"].values())
    if total_entries == 0 and os.path.exists("repertuar.json"):
        print("Ostrzeżenie: brak nowych danych, zachowuję istniejący plik repertuar.json.")
        return

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Zapisano repertuar.json pomyślnie (dni z repertuarem: {total_entries}).")


if __name__ == "__main__":
    main()
