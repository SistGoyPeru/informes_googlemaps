import base64
import hashlib
import os
import re
import struct
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

# En Render el directorio /opt/render/.cache no se incluye en el artifact del
# build. Guardamos los navegadores dentro del proyecto para que sí persistan.
if os.environ.get("RENDER"):
    os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH",
        str(Path(__file__).resolve().parents[1] / ".playwright"),
    )

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright


def _browser_channel():
    """Elige el navegador disponible: Chrome del sistema o Chromium de Playwright.

    En Render no hay Chrome, y el *headless shell* de Playwright a veces no se
    instala; el binario completo de Chromium sí. El canal "chromium" obliga a
    usar ese binario en modo headless nuevo.
    """
    channel = os.environ.get("PLAYWRIGHT_CHANNEL", "").strip()
    if channel:
        return channel
    system_chrome = (
        Path("/opt/google/chrome/chrome"),
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe",
    )
    if any(candidate.exists() for candidate in system_chrome):
        return "chrome"
    return "chromium"


FEATURE_ID_RE = re.compile(r"!1s(0x[0-9a-f]{1,16}):(0x[0-9a-f]{1,16})", re.IGNORECASE)
FTID_RE = re.compile(r"[?&]ftid=(0x[0-9a-f]{1,16}):(0x[0-9a-f]{1,16})", re.IGNORECASE)
POSTAL_CODE_RE = re.compile(r"\s+\d{4,6}(?:-\d{4})?\s*$")
CARD_SELECTOR = "div.jftiEf[data-review-id]"
AUTHOR_SELECTORS = ("[class*='TSUbDb']", "[class*='d4r55']")
DATE_SELECTORS = ("[class*='rsqaWe']", "[class*='Ing6Fd']")
RESPONSE_SELECTORS = ("div.CDe7pd .wiI7pd",)
HELPFUL_SELECTORS = ("[aria-label*='Útil']", "[aria-label*='util']", "[aria-label*='Me gusta']")
MORE_SELECTORS = (
    "button[jsaction*='reviewChart.moreReviews']",
    "button:has-text('Más reseñas')",
    "[role='button']:has-text('Más reseñas')",
    "button:has-text('Ver todas las reseñas')",
)
SORT_CONTROL_SELECTORS = (
    "button[aria-label*='Ordenar']",
    "button:has-text('Más relevantes')",
    "[role='button']:has-text('Más relevantes')",
    "button:has-text('Ordenar por')",
)
RECENT_OPTION_SELECTORS = (
    "[role='menuitem']:has-text('Más recientes')",
    "[role='option']:has-text('Más recientes')",
    "li:has-text('Más recientes')",
    "text=Más recientes",
)
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
REVIEW_CARD_JS = r"""() => [...document.querySelectorAll('div.jftiEf[data-review-id]')].map(card => {
  const clean = value => (value || '').replace(/\s+/g, ' ').trim();
  const firstText = selectors => {
    for (const selector of selectors) {
      const node = card.querySelector(selector);
      if (node) {
        const text = clean(node.innerText || node.textContent);
        if (text) return text;
      }
    }
    return '';
  };
  const lines = clean(card.innerText).split('\n').filter(Boolean);
  const ratingNode = card.querySelector("[role='img'][aria-label*='estrella']");
  const texts = [...card.querySelectorAll('.wiI7pd')].map(node => clean(node.innerText)).filter(Boolean);
  const response = firstText(["div.CDe7pd .wiI7pd"]);
  const body = texts.slice();
  if (response && body.length > 1 && response === body[body.length - 1]) body.pop();
  const link = card.querySelector("a[href*='review']");
  let href = link ? (link.getAttribute('href') || '') : '';
  if (href.startsWith('/')) href = 'https://www.google.com' + href;
  const photoButtons = [...card.querySelectorAll('button')].filter(button => {
    const label = (button.getAttribute('aria-label') || '').toLowerCase();
    return String(button.className || '').includes('Tya61d')
      || /foto\s+\d+\s+de\s+la\s+reseña/.test(label)
      || /ver\s+\d+\s*fotos?\s*más/.test(label);
  });
  let photoCount = 0;
  for (const button of photoButtons) {
    const label = (button.getAttribute('aria-label') || '').toLowerCase();
    const match = label.match(/(\d+)\s*fotos?\s*más/);
    photoCount += match ? parseInt(match[1], 10) : 1;
  }
  return {
    review_id: card.getAttribute('data-review-id'),
    author: firstText(["[class*='TSUbDb']", "[class*='d4r55']"]) || lines[0] || 'Cliente',
    rating_label: ratingNode ? (ratingNode.getAttribute('aria-label') || '') : '',
    date_text: firstText(["[class*='rsqaWe']", "[class*='Ing6Fd']"]) || lines[1] || '',
    text: body[0] || '',
    owner_response: response,
    helpful_label: firstText(["[aria-label*='Útil']", "[aria-label*='util']", "[aria-label*='Me gusta']"]),
    photo_count: photoCount,
    review_url: href.slice(0, 500)
  };
})"""
PHOTO_COUNT_JS = r"""() => [...document.querySelectorAll('div.jftiEf[data-review-id]')].map(card => {
  const buttons = [...card.querySelectorAll('button')].filter(button => {
    const label = (button.getAttribute('aria-label') || '').toLowerCase();
    return String(button.className || '').includes('Tya61d')
      || /foto\s+\d+\s+de\s+la\s+reseña/.test(label)
      || /ver\s+\d+\s*fotos?\s*más/.test(label);
  });
  let count = 0;
  for (const button of buttons) {
    const label = (button.getAttribute('aria-label') || '').toLowerCase();
    const match = label.match(/(\d+)\s*fotos?\s*más/);
    count += match ? parseInt(match[1], 10) : 1;
  }
  return {id: card.getAttribute('data-review-id'), count};
})"""
MAIN_PHOTO_JS = r"""() => {
  const results = [];
  const push = (src, area) => {
    if (!src) return;
    // Solo fotos reales del negocio: los recursos de gstatic (pegman, minimapa,
    // sprites) también son imágenes grandes y antes podían ganar por area.
    if (!/googleusercontent\.com/.test(src)) return;
    if (/pegman|minimap|sprite/i.test(src)) return;
    results.push({src, area});
  };
  for (const img of document.querySelectorAll('img')) {
    const rect = img.getBoundingClientRect();
    push(img.currentSrc || img.src || '', rect.width * rect.height);
  }
  for (const el of document.querySelectorAll('*')) {
    const bg = getComputedStyle(el).backgroundImage || '';
    const match = bg.match(/url\(["']?(https?:[^"')]+)["']?\)/);
    if (!match) continue;
    const rect = el.getBoundingClientRect();
    push(match[1], rect.width * rect.height);
  }
  results.sort((a, b) => b.area - a.area);
  return results.length ? results[0].src : '';
}"""
PROFILE_DIR = Path(__file__).resolve().parent.parent / "data" / "chrome_profile"
STEALTH_ARGS = ["--disable-blink-features=AutomationControlled", "--disable-infobars"]


def close_stale_chrome(user_data_dir):
    profile = str(Path(user_data_dir).resolve())
    script = (
        "$procs = Get-CimInstance Win32_Process -Filter \"name = 'chrome.exe'\"; "
        f"$procs | Where-Object {{ $_.CommandLine -like '*{profile}*' }} | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        pass
ACTION_WORDS = {
    "vista general", "información", "cómo llegar", "guardar", "cercano",
    "enviar al teléfono", "compartir", "pedir online", "ver fotos",
    "escribir una reseña", "ver más", "descargar aplicación",
}
COUNTRY_ALIASES = {
    "España": ("españa", "espana", "spain"),
    "Perú": ("perú", "peru"),
    "México": ("méxico", "mexico"),
    "Argentina": ("argentina",),
    "Colombia": ("colombia",),
    "Chile": ("chile",),
    "Portugal": ("portugal",),
    "Estados Unidos": ("estados unidos", "united states", "eeuu"),
}
CITY_COUNTRY = {
    "barcelona": "España", "madrid": "España", "valencia": "España", "sevilla": "España",
    "bilbao": "España", "malaga": "España", "málaga": "España", "zaragoza": "España",
    "lima": "Perú", "miraflores": "Perú", "callao": "Perú", "arequipa": "Perú",
    "ciudad de méxico": "México", "guadalajara": "México", "monterrey": "México",
    "buenos aires": "Argentina", "bogotá": "Colombia", "bogota": "Colombia",
    "santiago": "Chile", "lisboa": "Portugal", "london": "Reino Unido",
}


def clean(value):
    return re.sub(r"\s+", " ", value or "").strip()


def normalize_zone(value):
    text = re.sub(r"^\d{4,6}\s*", "", clean(value))
    text = POSTAL_CODE_RE.sub("", text)
    return text.strip(" .,-") or "Sin zona"


def normalize_url(value):
    url = (value or "").strip()
    if not url:
        raise ValueError("Pega una URL de Google Maps.")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    if not (("google." in host and "maps" in path) or host.endswith(".goo.gl") or host == "goo.gl"):
        raise ValueError("La URL debe ser de Google Maps.")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.setdefault("hl", "es")
    return urlunparse(parsed._replace(query=urlencode(query)))


def resolve_short_url(url):
    host = urlparse(url or "").netloc.lower()
    if not (host == "goo.gl" or host.endswith(".goo.gl")):
        return url
    try:
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=20) as response:
            return response.geturl() or url
    except Exception:
        return url


def place_id_from_url(url):
    match = FEATURE_ID_RE.search(url or "") or FTID_RE.search(url or "")
    if not match:
        return "url-" + hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:20]
    high = int(match.group(1), 16)
    low = int(match.group(2), 16)
    payload = b"\x0a\x12\x09" + struct.pack("<Q", high) + b"\x11" + struct.pack("<Q", low)
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def parse_rating(value):
    match = re.search(r"(\d+(?:[.,]\d+)?)", value or "")
    return float(match.group(1).replace(",", ".")) if match else None


CATEGORY_SKIP = {
    "abierto",
    "cerrado",
    "abierto ahora",
    "cerrado ahora",
    "local guide",
    "guía local",
    "guia local",
    "abre",
    "abre pronto",
    "cierra",
    "cierra pronto",
    "cerrado temporalmente",
}
CATEGORY_SKIP_RE = re.compile(
    r"^(?:\d+\s+)?(?:rese(?:ña|ñas)|fotos?|opiniones?|estrellas?|valoraciones?)\b",
    re.IGNORECASE,
)
ATTRIBUTE_KEYWORDS = (
    "accesible", "silla de ruedas", "tarjetas", "tarjeta", "baño", "bano",
    "unisex", "reserva", "reservas", "wifi", "wi-fi", "terraza", "mascotas",
    "aparcamiento", "estacionamiento", "a domicilio", "recogida", "entrega",
    "para llevar", "servicio a mesa", "ambiente tranquilo", "música", "musica",
    "aire acondicionado", "calefacción", "calefaccion", "ascensor", "apto para niños",
)
PROFILE_DETAILS_JS = r"""() => {
  const clean = value => (value || '').replace(/\s+/g, ' ').trim();
  const labels = [...document.querySelectorAll('[aria-label]')]
    .map(e => e.getAttribute('aria-label') || '').filter(Boolean);
  const sections = [...document.querySelectorAll('div,section')]
    .map(e => clean(e.innerText || ''))
    .filter(text => /^(Acerca de|Novedades|Sobre el negocio|About|Updates)/i.test(text) && text.length < 4000);
  return {labels, sections: sections.slice(0, 4)};
}"""


def categories_from_body(body, name):
    found = []
    for line in (body or "").splitlines():
        text = clean(line)
        match = re.match(r"^([A-Za-zÁÉÍÓÚáéíóúÑñ0-9 /&.\-]{3,60})\s*·", text)
        if not match:
            continue
        category = match.group(1).strip()
        if category.lower() in CATEGORY_SKIP:
            continue
        if re.match(r"^\d", category) or CATEGORY_SKIP_RE.match(category):
            continue
        if category.lower() == (name or "").strip().lower():
            continue
        if category not in found:
            found.append(category)
    return found


def category_from_body(body, name):
    return next(iter(categories_from_body(body, name)), "")


def profile_details(page, body, name):
    details = {
        "categories": categories_from_body(body, name),
        "description": "",
        "attributes": [],
        "last_post_date": None,
        "website_url": "",
    }
    try:
        raw = page.evaluate(PROFILE_DETAILS_JS) or {}
    except PlaywrightError:
        raw = {}
    labels = [clean(label) for label in raw.get("labels", [])]
    sections = [clean(section) for section in raw.get("sections", [])]
    for label in labels:
        match = re.match(r"^(?:Categorías?|Categories?):\s*(.+)$", label, re.IGNORECASE)
        if match:
            for category in re.split(r"[,;]", match.group(1)):
                category = clean(category)
                if category and not CATEGORY_SKIP_RE.match(category) and category not in details["categories"]:
                    details["categories"].append(category)
        match = re.match(r"^Sitio web:\s*(.+)$", label, re.IGNORECASE)
        if match and not details["website_url"]:
            url = clean(match.group(1))
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            details["website_url"] = url[:500]
    lines = []
    for section in sections:
        lines.extend(clean(line) for line in section.splitlines() if clean(line))
    for line in lines:
        lower = line.lower()
        if 40 <= len(line) <= 1200 and "·" not in line and "reseña" not in lower:
            if not details["description"] or len(line) > len(details["description"]):
                details["description"] = line
        for keyword in ATTRIBUTE_KEYWORDS:
            attribute = clean(line[:80])
            if keyword in lower and attribute and attribute not in details["attributes"]:
                details["attributes"].append(attribute)
        if re.match(r"^(hace\s+|[0-9]{1,2}\s+de\s+)", lower):
            date = parse_review_date(line)
            if date and (not details["last_post_date"] or date > details["last_post_date"]):
                details["last_post_date"] = date
    return details


def zone_from_address(address):
    parts = [clean(part) for part in (address or "").split(",") if clean(part)]
    for part in parts:
        match = re.match(r"^\d{5}(?:-\d{4})?\s+(.+)$", part)
        if match:
            return normalize_zone(match.group(1))
    aliases = tuple(alias for values in COUNTRY_ALIASES.values() for alias in values)
    for part in reversed(parts):
        if any(word in part.lower() for word in aliases):
            continue
        return normalize_zone(part)
    return "Sin zona"


def country_from_address(address):
    text = (address or "").lower()
    for country, aliases in COUNTRY_ALIASES.items():
        if any(alias in text for alias in aliases):
            return country
    for city, country in CITY_COUNTRY.items():
        if city in text:
            return country
    return "Sin país"


def parse_review_date(value):
    text = clean(value).lower()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        pass
    match = re.search(r"hace\s+(\d+|un|una)\s*(d[ií]a|semana|mes|a[nñ]o|hora)", text)
    if not match:
        return None
    amount = 1 if match.group(1) in ("un", "una") else int(match.group(1))
    days = {
        "día": amount,
        "dia": amount,
        "semana": amount * 7,
        "mes": amount * 30,
        "año": amount * 365,
        "ano": amount * 365,
        "hora": max(amount / 24, 0),
    }[match.group(2)]
    return (datetime.now() - timedelta(days=days)).date()


def first_text(root, selectors):
    for selector in selectors:
        locator = root.locator(selector)
        if locator.count():
            text = clean(locator.first.inner_text())
            if text:
                return text
    return ""


def parse_review_card(card):
    lines = [clean(line) for line in card.inner_text().splitlines() if clean(line)]
    rating_label = ""
    rating_locator = card.locator("[role='img'][aria-label*='estrella']")
    if rating_locator.count():
        rating_label = rating_locator.first.get_attribute("aria-label") or ""
    rating = parse_rating(rating_label)
    if rating is None or not 1 <= rating <= 5:
        rating = None
    texts = [clean(value) for value in card.locator(".wiI7pd").all_inner_texts() if clean(value)]
    response = first_text(card, RESPONSE_SELECTORS)
    if response and texts and response == texts[-1] and len(texts) > 1:
        texts = texts[:-1]
    date_text = first_text(card, DATE_SELECTORS) or (lines[1] if len(lines) > 1 else "")
    helpful_label = first_text(card, HELPFUL_SELECTORS)
    helpful_match = re.search(r"\d+", helpful_label)
    link = card.locator("a[href*='review']")
    href = (link.first.get_attribute("href") or "") if link.count() else ""
    if href.startswith("/"):
        href = "https://www.google.com" + href
    return {
        "author": first_text(card, AUTHOR_SELECTORS) or (lines[0] if lines else "Cliente"),
        "rating": rating,
        "date": parse_review_date(date_text),
        "date_text": date_text[:100],
        "text": texts[0] if texts else "",
        "owner_response": response,
        "helpful_count": int(helpful_match.group(0)) if helpful_match else 0,
        "review_url": href[:500],
    }


def extract_review_cards(page):
    return page.evaluate(REVIEW_CARD_JS) or []


def parse_review_row(raw):
    rating = parse_rating(raw.get("rating_label", ""))
    if rating is None or not 1 <= rating <= 5:
        rating = None
    helpful_match = re.search(r"\d+", raw.get("helpful_label", ""))
    photo_match = re.search(r"\d+", str(raw.get("photo_count", 0)))
    date_text = (raw.get("date_text") or "")[:100]
    return {
        "author": raw.get("author") or "Cliente",
        "rating": rating,
        "date": parse_review_date(date_text),
        "date_text": date_text,
        "text": raw.get("text", ""),
        "owner_response": raw.get("owner_response", ""),
        "helpful_count": int(helpful_match.group(0)) if helpful_match else 0,
        "photo_count": int(photo_match.group(0)) if photo_match else 0,
        "review_url": raw.get("review_url", ""),
    }


def rating_counts_from_page(page):
    labels = page.evaluate("() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label'))") or []
    counts = {}
    for label in labels:
        match = re.match(r"(\d+)\s+estrellas?,\s*(\d+)\s+reseñas", clean(label), re.IGNORECASE)
        if match:
            counts[int(match.group(1))] = int(match.group(2))
    return {str(star): counts.get(star, 0) for star in range(5, 0, -1)}


def click_more_reviews(page):
    for selector in MORE_SELECTORS:
        locator = page.locator(selector)
        for index in range(locator.count()):
            try:
                button = locator.nth(index)
                if button.is_visible(timeout=500):
                    button.click(timeout=1500)
                    return True
            except PlaywrightError:
                continue
    return False


def scroll_review_feed(page):
    page.evaluate(
        "() => { const es=[...document.querySelectorAll('div')].filter(e => e.scrollHeight>e.clientHeight+40); es.forEach(e => e.scrollTop=e.scrollHeight); window.scrollBy(0,1600); }"
    )


def sort_reviews_newest(page):
    opened = False
    for selector in SORT_CONTROL_SELECTORS:
        locator = page.locator(selector)
        for index in range(locator.count()):
            try:
                locator.nth(index).click(timeout=1500)
                opened = True
                break
            except PlaywrightError:
                continue
        if opened:
            page.wait_for_timeout(800)
            break
    for selector in RECENT_OPTION_SELECTORS:
        locator = page.locator(selector)
        for index in range(locator.count()):
            try:
                locator.nth(index).click(timeout=1500)
                return True
            except PlaywrightError:
                continue
    clicked = page.evaluate(
        """() => {
            const items = [...document.querySelectorAll('div,button,li,[role]')]
                .filter(e => e.textContent.trim() === 'Más recientes');
            if (!items.length) return 0;
            items[items.length - 1].click();
            return items.length;
        }"""
    )
    return bool(clicked)


def large_photo_url(url):
    """Conserva la URL exacta de Google Maps.

    Google sirve la foto principal con un sufijo propio (p. ej. ``=w408-h306-k-no``).
    Reemplazarlo por ``=w1200`` devuelve HTTP 400 en varias fotos, así que se guarda
    tal cual viene del DOM para que siempre cargue.
    """
    return url or ""


def extract_main_photo(page):
    """Devuelve la foto principal del negocio (la de mayor área en la ficha).

    Se descartan los recursos de la interfaz de Maps (pegman, minimapa, sprites):
    antes se elegían por tener un área mayor y sobrescribían la foto real al
    pulsar "ACTUALIZAR DATOS".
    """
    try:
        url = clean(page.evaluate(MAIN_PHOTO_JS))
    except PlaywrightError:
        return ""
    if not url or "googleusercontent.com" not in url:
        return ""
    if re.search(r"pegman|minimap|sprite", url, re.IGNORECASE):
        return ""
    return large_photo_url(url)


def count_gallery_photos(page):
    """Cuenta las fotos de la galería de la ficha.

    Google cambió las etiquetas: antes venían como ``Foto 1 de 30`` y ahora como
    ``Foto 1``, ``Foto 2``… en cada miniatura. Se aceptan ambos formatos y se
    buscan varios botones de apertura porque "Ver fotos" ya no siempre existe.
    """
    try:
        for selector in (
            "[aria-label*='Fotos de']",
            "[aria-label*='Ver fotos']",
            "button:has-text('Ver fotos')",
        ):
            locator = page.locator(selector)
            opened = False
            for index in range(locator.count()):
                try:
                    locator.nth(index).click(timeout=3000)
                    page.wait_for_timeout(3000)
                    opened = True
                    break
                except PlaywrightError:
                    continue
            if opened:
                break
        page.evaluate(
            "() => { const es=[...document.querySelectorAll('div')].filter(e => e.scrollHeight>e.clientHeight+40); es.forEach(e => e.scrollTop=e.scrollHeight); }"
        )
        page.wait_for_timeout(1500)
        labels = page.evaluate(
            "() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label') || '')"
        ) or []
        numbers = []
        for label in labels:
            text = clean(label)
            match = re.search(r"Foto\s+\d+\s+de\s+(\d+)", text, re.IGNORECASE)
            if match:
                numbers.append(int(match.group(1)))
                continue
            match = re.match(r"Foto\s+(\d+)\b", text, re.IGNORECASE)
            if match:
                numbers.append(int(match.group(1)))
        return max(numbers, default=0)
    except PlaywrightError:
        return 0


def collect_reviews(page, max_passes=400, stale_limit=12, known_ids=None, stop_at_known=True, photo_updates=None):
    collected = {}
    known_ids = known_ids or set()
    rating = page.locator("[role='img'][aria-label*='estrella']").first
    try:
        if rating.count():
            rating.click(timeout=5000)
            page.wait_for_timeout(2500)
    except PlaywrightError:
        pass
    try:
        sort_reviews_newest(page)
        page.wait_for_timeout(2500)
    except PlaywrightError:
        pass
    stale = 0
    last_visible_count = 0
    try:
        for _ in range(max_passes):
            raw_rows = extract_review_cards(page)
            ids = [raw.get("review_id") for raw in raw_rows]
            for raw in raw_rows:
                review_id = raw.get("review_id")
                if not review_id:
                    continue
                row = parse_review_row(raw)
                if photo_updates is not None:
                    photo_updates[review_id] = row.get("photo_count", 0)
                if review_id in collected or review_id in known_ids:
                    continue
                if row["text"] or row["author"] or row["rating"]:
                    row["review_id"] = review_id
                    collected[review_id] = row
            visible = [review_id for review_id in ids if review_id]
            if len(visible) > last_visible_count:
                stale = 0
            else:
                stale += 1
            last_visible_count = len(visible)
            reached_saved = (
                stop_at_known
                and bool(known_ids)
                and any(review_id in known_ids for review_id in visible)
                and all(review_id in known_ids or review_id in collected for review_id in visible)
            )
            if reached_saved:
                break
            try:
                clicked = click_more_reviews(page)
                scroll_review_feed(page)
            except PlaywrightError:
                clicked = False
            page.wait_for_timeout(650 if clicked else 900)
            if stale >= stale_limit and not clicked:
                break
    except PlaywrightError:
        pass
    return list(collected.values())


def collect_photo_counts(page, known_ids=None, max_passes=400, stale_limit=12):
    target = set(known_ids) if known_ids else None
    counts = {}
    stale = 0
    last_visible = 0
    try:
        for _ in range(max_passes):
            rows = page.evaluate(PHOTO_COUNT_JS) or []
            for row in rows:
                review_id = row.get("id")
                if review_id:
                    counts[review_id] = max(counts.get(review_id, 0), row.get("count", 0))
            visible = [row.get("id") for row in rows if row.get("id")]
            if target and target.issubset(counts):
                break
            if len(visible) > last_visible:
                stale = 0
            else:
                stale += 1
            last_visible = len(visible)
            try:
                clicked = click_more_reviews(page)
                scroll_review_feed(page)
            except PlaywrightError:
                clicked = False
            page.wait_for_timeout(650 if clicked else 900)
            if stale >= stale_limit and not clicked:
                break
    except PlaywrightError:
        pass
    return counts


def scrape_photo_counts(url, headless=True, user_data_dir=None, known_ids=None):
    normalized = normalize_url(url)
    known_ids = set(known_ids) if known_ids else None
    with sync_playwright() as playwright:
        if user_data_dir:
            close_stale_chrome(user_data_dir)
            Path(user_data_dir).mkdir(parents=True, exist_ok=True)
            context = playwright.chromium.launch_persistent_context(
                str(user_data_dir), channel=_browser_channel(), headless=not bool(user_data_dir),
                args=STEALTH_ARGS, locale="es-ES", viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT, ignore_https_errors=True,
            )
            browser = None
        else:
            browser = playwright.chromium.launch(channel=_browser_channel(), headless=headless, args=STEALTH_ARGS)
            context = browser.new_context(
                locale="es-ES", viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT, ignore_https_errors=True,
            )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(normalized, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3500)
            for name in ("Aceptar todo", "Rechazar todo"):
                button = page.get_by_role("button", name=name)
                if button.count():
                    button.first.click(timeout=10000)
                    page.wait_for_timeout(5000)
                    break
            rating = page.locator("[role='img'][aria-label*='estrella']").first
            try:
                if rating.count():
                    rating.click(timeout=5000)
                    page.wait_for_timeout(2000)
            except PlaywrightError:
                pass
            try:
                sort_reviews_newest(page)
                page.wait_for_timeout(2000)
            except PlaywrightError:
                pass
            return collect_photo_counts(page, known_ids=known_ids)
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass
            if browser:
                try:
                    browser.close()
                except PlaywrightError:
                    pass


def scrape_place(url, headless=True, user_data_dir=None, known_review_ids=None, fallback_total=0, stop_at_known=True, full=False):
    normalized = normalize_url(url)
    with sync_playwright() as playwright:
        browser = None
        if user_data_dir:
            close_stale_chrome(user_data_dir)
            Path(user_data_dir).mkdir(parents=True, exist_ok=True)
            context = playwright.chromium.launch_persistent_context(
                str(user_data_dir),
                channel=_browser_channel(),
                headless=not bool(user_data_dir),
                args=STEALTH_ARGS,
                locale="es-ES",
                viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT,
                ignore_https_errors=True,
            )
        else:
            browser = playwright.chromium.launch(channel=_browser_channel(), headless=headless, args=STEALTH_ARGS)
            context = browser.new_context(
                locale="es-ES",
                viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT,
                ignore_https_errors=True,
            )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(normalized, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3000)
            accept = page.get_by_role("button", name="Aceptar todo")
            reject = page.get_by_role("button", name="Rechazar todo")
            if accept.count() or "consent.google" in page.url:
                if accept.count():
                    accept.first.click(timeout=10000)
                elif reject.count():
                    reject.first.click(timeout=10000)
                page.wait_for_timeout(6000)
            elif reject.count():
                reject.first.click(timeout=10000)
                page.wait_for_timeout(6000)
            page.wait_for_timeout(3000)

            resolved_url = page.url
            title = clean(page.title()).replace(" - Google Maps", "").strip()
            body = page.locator("body").inner_text()
            details = profile_details(page, body, title)

            address = ""
            phone = ""
            hours = ""
            for label in page.evaluate("() => [...document.querySelectorAll('button[aria-label]')].map(e => e.getAttribute('aria-label'))"):
                text = clean(label)
                if not address and text.startswith("Dirección:"):
                    address = text.split(":", 1)[1].strip()
                elif not phone and text.startswith("Teléfono:"):
                    phone = text.split(":", 1)[1].strip()
                elif not hours and "Copiar el horario" in text:
                    hours = text.replace(", Copiar el horario", "").strip()

            rating_label = ""
            rating_locator = page.locator("[role='img'][aria-label*='estrella']")
            if rating_locator.count():
                rating_label = clean(rating_locator.first.get_attribute("aria-label"))
            total_match = re.search(r"(\d+)\s+reseñas", rating_label + " " + body)
            photo_updates = {}
            reviews = collect_reviews(
                page,
                known_ids=known_review_ids,
                stop_at_known=stop_at_known,
                photo_updates=photo_updates,
            )
            try:
                rating_counts = rating_counts_from_page(page)
            except PlaywrightError:
                rating_counts = {}
            gallery_photos = count_gallery_photos(page) if full or not known_review_ids else 0
            main_photo = extract_main_photo(page)

            return {
                "source_url": normalized,
                "resolved_url": resolved_url,
                "place_id": place_id_from_url(resolved_url or normalized),
                "name": title or "Negocio sin nombre",
                "address": address,
                "country": country_from_address(address),
                "category": details["categories"][0] if details["categories"] else "",
                "categories": details["categories"],
                "description": details["description"],
                "attributes": details["attributes"],
                "last_post_date": details["last_post_date"],
                "website_url": details["website_url"],
                "zone": zone_from_address(address),
                "hours": hours,
                "phone": phone,
                "rating": parse_rating(rating_label),
                "review_total": int(total_match.group(1)) if total_match else fallback_total or len(reviews),
                "rating_counts": rating_counts,
                "reviews": reviews,
                "photo_total": gallery_photos,
                "photo_updates": photo_updates,
                "main_photo_url": main_photo,
                "limited": "vista limitada" in body.lower(),
            }
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass
            if browser:
                try:
                    browser.close()
                except PlaywrightError:
                    pass


def scrape_competitor_category(url, headless=True, user_data_dir=None):
    normalized = normalize_url(url)
    with sync_playwright() as playwright:
        if user_data_dir:
            close_stale_chrome(user_data_dir)
            Path(user_data_dir).mkdir(parents=True, exist_ok=True)
            context = playwright.chromium.launch_persistent_context(
                str(user_data_dir), channel=_browser_channel(), headless=not bool(user_data_dir),
                args=STEALTH_ARGS, locale="es-ES", viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT, ignore_https_errors=True,
            )
            browser = None
        else:
            browser = playwright.chromium.launch(channel=_browser_channel(), headless=headless, args=STEALTH_ARGS)
            context = browser.new_context(
                locale="es-ES", viewport={"width": 1400, "height": 1000},
                user_agent=USER_AGENT, ignore_https_errors=True,
            )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(normalized, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3500)
            title = clean(page.title()).replace(" - Google Maps", "").strip()
            body = page.locator("body").inner_text()
            details = profile_details(page, body, title)
            return details["categories"][0] if details["categories"] else ""
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass
            if browser:
                try:
                    browser.close()
                except PlaywrightError:
                    pass


def login_to_maps(url=None, user_data_dir=None, wait_seconds=900, done_file=None):
    profile = Path(user_data_dir or PROFILE_DIR)
    close_stale_chrome(profile)
    profile.mkdir(parents=True, exist_ok=True)
    marker = Path(done_file) if done_file else None
    if marker and marker.exists():
        marker.unlink()
    target = normalize_url(url or "https://www.google.com/maps")
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile),
            channel=_browser_channel(),
            headless=False,
            args=STEALTH_ARGS,
            locale="es-ES",
            viewport={"width": 1400, "height": 1000},
            user_agent=USER_AGENT,
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(target, wait_until="domcontentloaded", timeout=60000)
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
                if marker and marker.exists():
                    break
                page.wait_for_timeout(2000)
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass
    return profile
