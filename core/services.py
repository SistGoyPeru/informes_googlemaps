import os
import subprocess
import time
from contextlib import contextmanager

from django.db.models import Q
from django.utils import timezone

from . import maps, website
from .models import Client, Review

LOCK_PATH = maps.PROFILE_DIR.parent / "scrape.lock"


def _pid_alive(pid):
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}"],
                capture_output=True,
                text=True,
                check=False,
            )
            return str(pid) in result.stdout
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


@contextmanager
def scrape_lock():
    if LOCK_PATH.exists():
        content = LOCK_PATH.read_text().strip()
        pid = int(content.split(":", 1)[-1]) if content else 0
        if pid and _pid_alive(pid):
            raise RuntimeError("Ya hay una actualización en curso. Espera a que termine y vuelve a intentarlo.")
        LOCK_PATH.unlink(missing_ok=True)
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(f"{time.time()}:{os.getpid()}")
    try:
        yield
    finally:
        LOCK_PATH.unlink(missing_ok=True)


def profile_dir():
    return str(maps.PROFILE_DIR) if maps.PROFILE_DIR.exists() else None


CATEGORY_HINTS = (
    ("cevicher", "Cevichería"),
    ("hamburgues", "Hamburguesería"),
    ("burger", "Hamburguesería"),
    ("pizzer", "Pizzería"),
    ("restaurante", "Restaurante"),
    ("cafeter", "Cafetería"),
    ("dentist", "Clínica dental"),
    ("clínica", "Clínica"),
    ("clinica", "Clínica"),
    ("farmacia", "Farmacia"),
    ("peluquer", "Peluquería"),
    ("gimnasio", "Gimnasio"),
    ("bar", "Bar"),
    ("hotel", "Hotel"),
    ("tienda", "Tienda"),
    ("abogad", "Despacho de abogados"),
)


def infer_category(name):
    """Deduce una categoría del nombre cuando Google Maps no la devuelve."""
    text = (name or "").casefold()
    for hint, category in CATEGORY_HINTS:
        if hint in text:
            return category
    return ""


def validate_place(place, allow_empty_reviews=False):
    name = (place.get("name") or "").strip().lower()
    if name in {"google maps", "negocio sin nombre", ""}:
        raise ValueError("Google devolvió una página genérica; se conservan los datos guardados.")
    if (
        not place.get("place_id")
        or (not allow_empty_reviews and not place.get("reviews"))
        or place.get("rating") is None
    ):
        raise ValueError("Google no devolvió datos válidos del negocio; se conservan los datos guardados.")


def ingest(url, headless=True, user_data_dir=None, client=None, full=False):
    with scrape_lock():
        return _ingest(
            url,
            headless=headless,
            user_data_dir=user_data_dir,
            client=client,
            full=full,
        )


def _ingest(url, headless=True, user_data_dir=None, client=None, full=False):
    normalized = maps.normalize_url(url)
    existing = client or Client.objects.filter(
        Q(source_url=normalized) | Q(resolved_url=normalized)
    ).first()
    known_ids = set(existing.reviews.values_list("review_id", flat=True)) if existing else None
    first_search = existing is None
    place = maps.scrape_place(
        maps.resolve_short_url(normalized),
        headless=headless,
        user_data_dir=user_data_dir,
        known_review_ids=known_ids,
        fallback_total=existing.review_total if existing else 0,
        stop_at_known=not full,
        full=full,
    )
    validate_place(place, allow_empty_reviews=known_ids is not None)
    if not (place.get("category") or "").strip():
        place["category"] = infer_category(
            place.get("name") or (existing.name if existing else "")
        )
    photo_updates = place.pop("photo_updates", {})
    snapshot = dict(place)
    post_date = snapshot.get("last_post_date")
    if hasattr(post_date, "isoformat"):
        snapshot["last_post_date"] = post_date.isoformat()
    merged = {}
    for row in (existing.raw_data.get("reviews") if existing else None) or []:
        merged[row.get("review_id") or hashlib_key(row)] = row
    fresh_rows = []
    for row in place["reviews"]:
        review_id = row.get("review_id") or hashlib_key(row)
        merged[review_id] = {
            **row,
            "date": row["date"].isoformat() if row.get("date") else None,
        }
        fresh_rows.append((review_id, row))
    snapshot["reviews"] = list(merged.values())
    client, _ = Client.objects.update_or_create(
        place_id=place["place_id"],
        defaults={
            "source_url": place["source_url"],
            "resolved_url": place["resolved_url"],
            "name": place["name"],
            "address": place["address"],
            "country": place.get("country", ""),
            "category": place["category"] or (existing.category if existing else ""),
            "categories": place.get("categories")
            or (existing.categories if existing else None)
            or ([place["category"]] if place["category"] else []),
            "description": place.get("description")
            or (existing.description if existing else ""),
            "attributes": place.get("attributes")
            or (existing.attributes if existing else []),
            "last_post_date": place.get("last_post_date")
            or (existing.last_post_date if existing else None),
            "website_url": (existing.website_url if existing else "")
            or place.get("website_url", ""),
            "zone": place["zone"],
            "hours": place["hours"],
            "phone": place["phone"],
            "rating": place["rating"],
            "review_total": place["review_total"],
            "rating_counts": place.get("rating_counts")
            or (existing.rating_counts if existing else {}),
            "photo_total": place.get("photo_total") or (existing.photo_total if existing else 0),
            "main_photo_url": place.get("main_photo_url") or (existing.main_photo_url if existing else ""),
            "reviews_available": bool(place["reviews"]) or bool(merged),
            "limited_view": bool(place.get("limited")),
            "raw_data": snapshot,
        },
    )
    new_reviews = [
        Review(
            client=client,
            review_id=review_id,
            author=row.get("author", ""),
            rating=row.get("rating"),
            date=row.get("date"),
            date_text=row.get("date_text", ""),
            text=row.get("text", ""),
            owner_response=row.get("owner_response", ""),
            helpful_count=row.get("helpful_count", 0) or 0,
            photo_count=row.get("photo_count", 0) or 0,
            review_url=row.get("review_url", ""),
            scraped_at=timezone.now(),
        )
        for review_id, row in fresh_rows
        if known_ids is None or review_id not in known_ids
    ]
    if new_reviews:
        Review.objects.bulk_create(new_reviews, ignore_conflicts=True)
    if photo_updates:
        saved = {
            review.review_id: review
            for review in Review.objects.filter(client=client, review_id__in=photo_updates)
        }
        for review_id, review in saved.items():
            review.photo_count = photo_updates.get(review_id, 0) or 0
        Review.objects.bulk_update(saved.values(), ["photo_count"])
    if first_search or full:
        refresh_external_signals(client, user_data_dir=user_data_dir)
    client.new_reviews_added = len(new_reviews)
    return client


def refresh_external_signals(client, user_data_dir=None):
    updates = {}
    if client.website_url:
        updates["website_check"] = website.inspect_website(
            client.website_url, client.name, client.address, client.phone
        )
    if client.competitor_url:
        try:
            category = maps.scrape_competitor_category(
                client.competitor_url, user_data_dir=user_data_dir
            )
            if category:
                updates["competitor_category"] = category
        except Exception:
            pass
    if updates:
        for field, value in updates.items():
            setattr(client, field, value)
        client.save(update_fields=list(updates))


def hashlib_key(row):
    from hashlib import sha1

    raw = f"{row.get('author', '')}|{row.get('date', '')}|{row.get('text', '')}"
    return "r-" + sha1(raw.encode("utf-8")).hexdigest()[:24]
