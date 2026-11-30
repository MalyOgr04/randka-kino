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


def open_date_in_cinema_ui(page, date_iso):
    """
    Otwiera dokładnie wybrany dzień w interfejsie kina:
    1. Sprawdza pasek dat.
    2. Jeśli data jest dalej (np. za 2 tygodnie), rozwija pełny kalendarz ('Wybierz datę' / ikona kalendarza) lub klika strzałkę 'dalej'.
    """
    dt = datetime.strptime(date_iso, "%Y-%m-%d")
    day_num = str(dt.day)
    day_padded = dt.strftime("%d.%m")
    month_name = MONTHS_PL_GEN[dt.month]

    # Krok A: Próba kliknięcia daty bezpośrednio w pasku lub w rozwiniętym kalendarzu
    def try_click_target():
        return page.evaluate(
            """({ dateIso, dayNum, dayPadded, monthName }) => {
                // 1. Atrybuty ISO / data-date / href
                const exact = document.querySelector(
                    `[data-date="${dateIso}"], [data-day="${dateIso}"], a[href*="${dateIso}"], button[data-date*="${dateIso}"]`
                );
                if (exact && exact.offsetParent !== null && !exact.disabled) {
                    exact.click();
                    return true;
                }

                // 2. Przyciski w pasku dat z formatem "14.12" lub "14 grudnia"
                const candidates = Array.from(document.querySelectorAll('a, button, li, [role="tab"], [role="gridcell"]'));
                for (const el of candidates) {
                    if (el.offsetParent === null) continue;
                    const cls = (el.className || '').toString().toLowerCase();
                    if (el.disabled || cls.includes('disabled') || el.getAttribute('aria-disabled') === 'true') continue;

                    const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                    const aria = (el.getAttribute('aria-label') || '').toLowerCase();
                    if (txt.length > 40) continue;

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

    if try_click_target():
        page.wait_for_timeout(1500)
        return True

    # Krok B: Próba otwarcia pełnego kalendarza (przycisk "Wybierz datę", "Kalendarz", strzałka następnego tygodnia)
    calendar_triggers = [
        "button:has-text('Wybierz datę')",
        "button:has-text('Kalendarz')",
        "button:has-text('Więcej dat')",
        "[class*='calendar'] button",
        "[aria-label*='kalendarz' i]",
        "[aria-label*='następny' i]",
        "button:has-text('›')",
        "button:has-text('>')",
    ]
    for _ in range(3):
        for trig in calendar_triggers:
            try:
                loc = page.locator(trig).first
                if loc.is_visible(timeout=600):
                    loc.click(timeout=1000)
                    page.wait_for_timeout(700)
                    if try_click_target():
                        page.wait_for_timeout(1500)
                        return True
            except Exception:
                pass

    return False


def parse_json_payload(data, target_date_iso):
    """
    Rekurencyjnie przeszukuje przechwycony JSON z API Heliosa/Multikina
    w poszukiwaniu filmów i seansów dla dokładnie podanej daty.
    """
    found = {}

    def walk(node):
        if isinstance(node, dict):
            # Wzorzec obiektu seansu / filmu z API
            title = (
                node.get("title")
                or node.get("movieTitle")
                or node.get("filmTitle")
                or node.get("name")
            )
            screenings = (
                node.get("screenings")
                or node.get("showtimes")
                or node.get("seances")
                or node.get("sessions")
                or node.get("times")
            )
            if isinstance(title, str) and isinstance(screenings, list) and screenings:
                valid_times = []
                for s in screenings:
                    if isinstance(s, str) and re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", s.strip()):
                        valid_times.append(s.strip())
                    elif isinstance(s, dict):
                        s_date = str(
                            s.get("date")
                            or s.get("startDate")
                            or s.get("screeningDate")
                            or s.get("startsAt")
                            or s.get("time")
                            or ""
                        )
                        # Jeśli obiekt seansu zawiera datę, musi pasować do target_date_iso!
                        if re.search(r"\d{4}-\d{2}-\d{2}", s_date) and target_date_iso not in s_date:
                            continue
                        t_raw = str(s.get("time") or s.get("startTime") or s.get("hour") or s_date)
                        m = re.search(r"\b([01]?\d|2[0-3]):[0-5]\d\b", t_raw)
                        if m:
                            valid_times.append(m.group(0))

                if valid_times:
                    clean_title = title.strip()
                    key = clean_title.lower()
                    if key not in found:
                        found[key] = {
                            "title": clean_title,
                            "genre": str(node.get("genre") or node.get("category") or ""),
                            "poster": str(node.get("poster") or node.get("posterUrl") or node.get("image") or ""),
                            "times": sorted(set(valid_times)),
                        }
                    else:
                        found[key]["times"] = sorted(set(found[key]["times"] + valid_times))

            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    return list(found.values())


def extract_movies_from_dom(page):
    """Wyciąga filmy mające aktywne godziny seansów w aktualnie wyświetlonym dniu."""
    return page.evaluate(
        """() => {
            const timeRegex = /^([01]?\\d|2[0-3]):[0-5]\\d$/;
            const forbidden = ['zapowiedzi', 'wkrótce', 'wkrotce', 'niebawem', 'coming soon', 'przedsprzedaż', 'w kinach od'];
            const results = [];
            const seen = new Set();

            const cards = Array.from(document.querySelectorAll(
                '.repertoire-item, .movie-item, .film-item, [class*="repertoire"] article, [class*="movie-card"], [class*="film-card"], article'
            )).filter(el => el.offsetParent !== null);

            for (const card of cards) {
                const txt = (card.innerText || '').toLowerCase();
                if (forbidden.some(w => txt.includes(w))) continue;

                const timesSet = new Set();
                for (const el of card.querySelectorAll('a, button, span')) {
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
                if (seen.has(key)) continue;
                seen.add(key);

                const genreEl = card.querySelector('.genre, [class*="genre"], [class*="category"]');
                const genre = genreEl ? (genreEl.innerText || '').trim().split('\\n')[0].slice(0, 60) : '';
                const imgEl = card.querySelector('img');
                let poster = imgEl ? (imgEl.getAttribute('src') || imgEl.getAttribute('data-src') || '') : '';
                if (poster.startsWith('/')) poster = window.location.origin + poster;

                results.push({ title, genre, poster, times });
            }
            return results;
        }"""
    ) or []


def scrape_cinema_with_network_capture(page, url, target_dates):
    schedule = {}
    captured_json_responses = []

    def handle_response(response):
        try:
            ct = response.headers.get("content-type", "")
            if "application/json" in ct and response.status == 200:
                body = response.json()
                captured_json_responses.append(body)
        except Exception:
            pass

    page.on("response", handle_response)

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        accept_cookies(page)
        page.wait_for_timeout(2000)
    except Exception as e:
        print(f"[{url}] Błąd otwarcia: {e}")
        page.remove_listener("response", handle_response)
        return schedule

    for date_iso in target_dates:
        try:
            captured_json_responses.clear()
            switched = open_date_in_cinema_ui(page, date_iso)
            if not switched:
                continue

            page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            page.wait_for_timeout(700)

            # 1. Priorytet: czyste dane z przechwyconego JSON API dla dokładnie tej daty
            api_movies = []
            for payload in captured_json_responses:
                parsed = parse_json_payload(payload, date_iso)
                if parsed:
                    api_movies.extend(parsed)

            if api_movies:
                dedup = {}
                for m in api_movies:
                    k = m["title"].lower()
                    if k not in dedup:
                        dedup[k] = m
                    else:
                        dedup[k]["times"] = sorted(set(dedup[k]["times"] + m["times"]))
                schedule[date_iso] = list(dedup.values())
            else:
                # 2. Fallback: DOM aktywnej zakładki wybranego dnia
                dom_movies = extract_movies_from_dom(page)
                if dom_movies:
                    schedule[date_iso] = dom_movies
        except Exception as e:
            print(f"[{url} | {date_iso}] Błąd: {e}")

    page.remove_listener("response", handle_response)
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
            output["cinemas"][cinema_id] = scrape_cinema_with_network_capture(page, url, target_dates)

        print("Pobieram repertuar dla: multikino-gdansk...")
        output["cinemas"]["multikino-gdansk"] = scrape_cinema_with_network_capture(page, MULTIKINO_URL, target_dates)

        print("Pobieram repertuar dla: kameralne-cafe...")
        output["cinemas"]["kameralne-cafe"] = scrape_kameralne(page, target_dates)

        browser.close()

    with open("repertuar.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("Zapisano repertuar.json pomyślnie.")


if __name__ == "__main__":
    main()
