import calendar
import io
import json
import logging
import math
import re
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

from django.conf import settings
from django.contrib import messages
from django.core.management import call_command
from django.db.models import Avg, Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from .forms import ClientCategoryForm, ClientUrlForm
from .maps import normalize_zone
from .models import Client, Review
from .reports import build_pdf_report
from .services import ingest, profile_dir

MONTHS = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril", 5: "Mayo", 6: "Junio",
    7: "Julio", 8: "Agosto", 9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre",
}
CLIENT_SITE_ROOT = Path(settings.BASE_DIR) / "media" / "web"


def photo_stats(reviews):
    with_photos = [review for review in reviews if (review.photo_count or 0) > 0]
    total = len(reviews)
    return {
        "total": sum(review.photo_count or 0 for review in reviews),
        "reviews": len(with_photos),
        "rate": round(len(with_photos) * 100 / total) if total else 0,
        "without": total - len(with_photos),
    }


def photo_review_breakdown(reviews, limit=30):
    rows = list(reviews)
    selected = rows[:limit]
    peak = max(((row.photo_count or 0) for row in selected), default=0) or 1
    buckets = {"0": 0, "1": 0, "2": 0, "3+": 0}
    for row in rows:
        count = row.photo_count or 0
        buckets["0" if count == 0 else "1" if count == 1 else "2" if count == 2 else "3+"] += 1
    total = len(rows)
    photos = sum(row.photo_count or 0 for row in rows)
    with_photos = buckets["1"] + buckets["2"] + buckets["3+"]
    share = round(with_photos * 100 / total) if total else 0
    average = round(photos / total, 2) if total else 0
    today = timezone.localdate()
    start = today - timedelta(days=29)
    reviews_by_day = {}
    photos_by_day = {}
    for row in rows:
        if not row.date or not start <= row.date <= today:
            continue
        reviews_by_day[row.date] = reviews_by_day.get(row.date, 0) + 1
        photos_by_day[row.date] = photos_by_day.get(row.date, 0) + (row.photo_count or 0)
    daily_peak = max([1, *reviews_by_day.values(), *photos_by_day.values()])
    monthly_groups = {}
    for row in rows:
        if not row.date:
            continue
        key = (row.date.year, row.date.month)
        bucket = monthly_groups.setdefault(key, {"reviews": 0, "photos": 0, "ratings": []})
        bucket["reviews"] += 1
        bucket["photos"] += row.photo_count or 0
        if row.rating is not None:
            bucket["ratings"].append(row.rating)
    monthly = []
    for (year, month), bucket in sorted(monthly_groups.items()):
        ratings = bucket["ratings"]
        monthly.append({
            "label": f"{MONTHS[month][:3].upper()} {str(year)[2:]}",
            "full_label": f"{MONTHS[month]} {year}",
            "reviews": bucket["reviews"],
            "photos": bucket["photos"],
            "avg": round(sum(ratings) / len(ratings), 1) if ratings else 0,
        })
    reviews_peak = max([1, *(row["reviews"] for row in monthly)])
    photos_peak = max([1, *(row["photos"] for row in monthly)])
    for row in monthly:
        row["reviews_height"] = round(row["reviews"] * 100 / reviews_peak)
        row["photos_height"] = round(row["photos"] * 100 / photos_peak)
        row["rating_height"] = round(row["avg"] * 20)
        row["heat_level"] = (
            "high" if row["reviews_height"] >= 60
            else "mid" if row["reviews_height"] >= 25
            else "low"
        )
        row["rating_tone"] = (
            "good" if row["avg"] >= 4.3
            else "warn" if row["avg"] >= 4
            else "bad"
        )
    daily = []
    for offset in range(30):
        day = start + timedelta(days=offset)
        day_reviews = reviews_by_day.get(day, 0)
        day_photos = photos_by_day.get(day, 0)
        if not day_reviews:
            continue
        daily.append({
            "label": day.strftime("%d/%m"),
            "full_label": day.strftime("%d/%m/%Y"),
            "reviews": day_reviews,
            "photos": day_photos,
            "reviews_height": round(day_reviews * 100 / daily_peak),
            "photos_height": round(day_photos * 100 / daily_peak),
        })
    if not total:
        recommendation = "Aún no hay reseñas analizadas. Actualiza la ficha para medir las fotos."
    elif share < 30:
        recommendation = (
            f"Solo el {share}% de tus reseñas tiene foto. Pide 1-2 imágenes por reseña: "
            "es la señal más rápida para subir el score de fotos recientes."
        )
    elif average < 1:
        recommendation = (
            f"Promedio de {average} fotos por reseña. Anima a tus clientes a subir 2-3 "
            "fotos reales del servicio para acercarte al objetivo de 30 fotos en la ficha."
        )
    else:
        recommendation = (
            f"Buen ritmo: {share}% de reseñas con foto y {average} fotos por reseña. "
            "Mantén el ritmo subiendo una foto nueva cada mes."
        )
    return {
        "series": [
            {
                "label": (row.date.strftime("%d/%m") if row.date else (row.author or "—")[:12]),
                "author": row.author or "Cliente",
                "count": row.photo_count or 0,
                "height": round((row.photo_count or 0) * 100 / peak),
                "empty": not row.photo_count,
            }
            for row in selected
        ],
        "buckets": [
            {"label": label, "count": count}
            for label, count in buckets.items()
        ],
        "daily": daily,
        "daily_reviews": sum(reviews_by_day.values()),
        "daily_photos": sum(photos_by_day.values()),
        "monthly": monthly,
        "average": average,
        "share": share,
        "with_photos": with_photos,
        "without": buckets["0"],
        "recommendation": recommendation,
    }


def funnel_series(reviews):
    total = len(reviews)
    answered = sum(1 for review in reviews if (review.owner_response or "").strip())
    negative = [review for review in reviews if review.rating is not None and review.rating <= 2]
    negative_pending = sum(
        1 for review in negative if not (review.owner_response or "").strip()
    )
    return {
        "received": total,
        "answered": answered,
        "pending": total - answered,
        "negative": len(negative),
        "negative_pending": negative_pending,
        "rate": round(answered * 100 / total) if total else 0,
        "answered_height": round(answered * 100 / total) if total else 0,
        "pending_height": round((total - answered) * 100 / total) if total else 0,
    }


def monthly_series(reviews):
    grouped = {}
    for review in reviews:
        if not review.date:
            continue
        grouped.setdefault(
            (review.date.year, review.date.month),
            {"count": 0, "ratings": [], "answered": 0, "low": 0, "mid": 0, "high": 0},
        )
        bucket = grouped[(review.date.year, review.date.month)]
        bucket["count"] += 1
        if review.owner_response.strip():
            bucket["answered"] += 1
        if review.rating is not None:
            bucket["ratings"].append(review.rating)
            if review.rating <= 2:
                bucket["low"] += 1
            elif review.rating == 3:
                bucket["mid"] += 1
            else:
                bucket["high"] += 1
    rows = []
    for (year, month), bucket in sorted(grouped.items()):
        ratings = bucket["ratings"]
        rows.append({
            "label": f"{MONTHS[month][:3].upper()} {str(year)[2:]}",
            "full_label": f"{MONTHS[month]} {year}",
            "count": bucket["count"],
            "answered": bucket["answered"],
            "response_rate": round(bucket["answered"] * 100 / bucket["count"]),
            "avg": round(sum(ratings) / len(ratings), 1) if ratings else 0,
            "low": bucket["low"],
            "mid": bucket["mid"],
            "high": bucket["high"],
            "low_pct": round(bucket["low"] * 100 / bucket["count"]),
            "mid_pct": round(bucket["mid"] * 100 / bucket["count"]),
            "high_pct": round(bucket["high"] * 100 / bucket["count"]),
        })
    peak = max((row["count"] for row in rows), default=0)
    for row in rows:
        row["height"] = round(row["count"] * 100 / peak) if peak else 0
        row["answered_height"] = round(row["answered"] * 100 / peak) if peak else 0
    return rows


def daily_series(reviews, days=30):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    counts = {}
    photos = {}
    for review in reviews:
        if review.date and start <= review.date <= today:
            counts[review.date] = counts.get(review.date, 0) + 1
            photos[review.date] = photos.get(review.date, 0) + (review.photo_count or 0)
    peak = max([1, *counts.values(), *photos.values()])
    average = sum(counts.values()) / days
    rows = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        count = counts.get(day, 0)
        day_photos = photos.get(day, 0)
        rows.append({
            "label": f"{day.day:02d}/{day.month:02d}",
            "full_label": day.strftime("%d/%m/%Y"),
            "count": count,
            "height": round(count * 100 / peak),
            "photos": day_photos,
            "photos_height": round(day_photos * 100 / peak),
            "has_photos": day_photos > 0,
            "empty": count == 0,
            "weekend": day.weekday() >= 5,
            "level": "up" if count > average else "down" if count < average else "flat",
        })
    return rows


def sentiment_split(reviews):
    buckets = {"positive": 0, "neutral": 0, "negative": 0}
    for review in reviews:
        if review.rating is None:
            continue
        if review.rating >= 4:
            buckets["positive"] += 1
        elif review.rating == 3:
            buckets["neutral"] += 1
        else:
            buckets["negative"] += 1
    total = sum(buckets.values())
    labels = {"positive": "Positivas (4-5★)", "neutral": "Neutras (3★)", "negative": "Negativas (1-2★)"}
    return [
        {
            "key": key,
            "label": labels[key],
            "count": count,
            "percent": round(count * 100 / total) if total else 0,
        }
        for key, count in buckets.items()
    ]


MIN_REVIEWS = 10


def radar_series(client, reviews, all_reviews):
    cutoff = timezone.localdate() - timedelta(days=30)
    grouped = {}
    for review in all_reviews:
        grouped.setdefault(review.client_id, []).append(review)
    max_volume = max((len(rows) for rows in grouped.values()), default=0) or 1
    max_photos = max((item.photo_total for item in Client.objects.all()), default=0) or 1

    def values(item, rows):
        total = len(rows)
        answered = sum(1 for row in rows if (row.owner_response or "").strip())
        recent = sum(1 for row in rows if row.date and row.date >= cutoff)
        months = monthly_series(rows)
        spread = max((row["avg"] for row in months), default=0) - min(
            (row["avg"] for row in months), default=0
        )
        return {
            "Estrellas": min(round((item.rating or 0) * 20), 100),
            "Respuesta": round(answered * 100 / total) if total else 0,
            "Volumen": min(round(total * 100 / max_volume), 100),
            "Recencia": min(round(recent * 100 / 30), 100),
            "Fotos": min(round(item.photo_total * 100 / max_photos), 100),
            "Estabilidad": max(0, round(100 - spread * 20)),
        }

    current = values(client, reviews)
    others = [
        values(item, grouped.get(item.pk, []))
        for item in Client.objects.all()
        if item.pk != client.pk
    ]
    portfolio = {
        key: round(sum(item[key] for item in others) / len(others)) if others else value
        for key, value in current.items()
    }
    return [
        {"label": key, "current": value, "portfolio": portfolio[key]}
        for key, value in current.items()
    ]


def radar_geometry(rows, size=190):
    center = size / 2
    radius = size * 0.36
    count = len(rows)

    def point(index, value):
        angle = -math.pi / 2 + 2 * math.pi * index / count
        distance = radius * value / 100
        return center + math.cos(angle) * distance, center + math.sin(angle) * distance

    def polygon(key):
        return " ".join(
            f"{x:.1f},{y:.1f}"
            for index, _ in enumerate(rows)
            for x, y in [point(index, rows[index][key])]
        )

    return {
        "size": size,
        "center": center,
        "rings": [
            " ".join(
                f"{x:.1f},{y:.1f}"
                for index, _ in enumerate(rows)
                for x, y in [point(index, level)]
            )
            for level in (25, 50, 75, 100)
        ],
        "axes": [
            {"x2": f"{point(index, 100)[0]:.1f}", "y2": f"{point(index, 100)[1]:.1f}"}
            for index, _ in enumerate(rows)
        ],
        "current": polygon("current"),
        "portfolio": polygon("portfolio"),
        "labels": [
            {
                "x": f"{point(index, 122)[0]:.1f}",
                "y": f"{point(index, 122)[1]:.1f}",
                "label": row["label"],
                "value": row["current"],
            }
            for index, row in enumerate(rows)
        ],
    }


GENERIC_CATEGORIES = {
    "dentista", "dentistas", "restaurante", "bar", "café", "cafetería", "clínica",
    "clinica", "tienda", "abogado", "hotel", "farmacia", "gimnasio", "peluquería",
}

SEO_TIPS = {
    "1. Categoría principal": "En Google Business Profile cambia 'Restaurante' por la categoría más específica (ej. 'Clínica de implantes dentales'). Guarda también el cambio en el campo Categoría de esta ficha.",
    "2. Categorías secundarias": "En Maps añade de 3 a 9 categorías secundarias reales: servicios, especialidades y tipo de cocina o zona. Se leen al actualizar la ficha.",
    "3. Descripción local": "Escribe 400-750 caracteres en 'Acerca de' con el servicio y la ciudad en las primeras 250 letras.",
    "4. Atributos del negocio": "Marca en Maps los atributos que apliquen: tarjetas, silla de ruedas, baño, reservas, aparcamiento. Objetivo 5-8; se sincronizan al actualizar.",
    "5. Puntuación media": "Pide reseñas a clientes satisfechos justo tras el servicio y responde las negativas para recuperar confianza. Objetivo ≥ 4.3★.",
    "6. Frescura de reseñas": "Consigue 2-4 reseñas nuevas al mes compartiendo el enlace directo de reseñas de Maps tras cada servicio.",
    "7. Respuesta del dueño": "Responde el 100% de las reseñas, sobre todo las de 1-2★. Activa las notificaciones de Google para no dejar ninguna pendiente.",
    "8. Keywords en reseñas": "Pide a los clientes que mencionen de forma natural el servicio y la ciudad: 'implantes dentales en Valencia'.",
    "9. Volumen y frescura de fotos": "Sube al menos 30 fotos a la ficha y una nueva cada mes; pide a los clientes que adjunten fotos en sus reseñas.",
}


def _seo_terms(client):
    return [term for term in re.split(r"\W+", (client.category or "").casefold()) if len(term) > 3]


def _seo_city(client):
    return re.sub(r"\s+", " ", (client.zone or "").strip()).casefold()


def _keyword_stats(client, reviews, city=None, terms=None):
    """Reseñas 5★ que mencionan servicio y ciudad, en porcentaje y recuento."""
    city = _seo_city(client) if city is None else city
    terms = _seo_terms(client) if terms is None else terms
    five_star = [review for review in reviews if review.rating == 5]
    matched = [
        review for review in five_star
        if city and city in (review.text or "").casefold()
        and any(term in (review.text or "").casefold() for term in terms)
    ]
    return {
        "matched": len(matched),
        "total": len(five_star),
        "rate": round(len(matched) * 100 / len(five_star)) if five_star else 0,
    }


def _verdict(kpis, seo, negative_pending, ficha_pending, period="GENERAL"):
    """Veredicto de colores a partir de los semáforos de los KPIs activos."""
    tones = [kpi["tone"] for kpi in kpis if kpi["tone"] in {"green", "yellow", "red"}]
    reds = tones.count("red")
    yellows = tones.count("yellow")
    greens = tones.count("green")

    if seo["score"] < 50 or reds >= 5 or negative_pending > 10:
        tone, label = "red", "CRÍTICO"
        recommendation = (
            f"Responde {negative_pending} reseñas 1-2★ sin contestar y completa "
            f"{ficha_pending} puntos pendientes de la ficha. Es lo que más sube el score ahora."
        )
    elif reds == 0 and yellows <= 3 and seo["score"] >= 75:
        tone, label = "green", "BUENO"
        recommendation = (
            "Mantén el ritmo: 2-4 reseñas nuevas al mes, respuesta diaria y una foto nueva."
        )
    else:
        tone, label = "yellow", "NORMAL"
        recommendation = (
            f"Corrige {reds} indicadores críticos y mejora {yellows} que están en amarillo. "
            "Empieza por la respuesta del dueño y por completar la ficha."
        )

    return {
        "title": f"VEREDICTO {period}",
        "label": label,
        "tone": tone,
        "recommendation": recommendation,
        "reds": reds,
        "yellows": yellows,
        "greens": greens,
    }


def _period_metrics(client, rows, today, label):
    """Métricas de un periodo (año o mes) para los gráficos del hover."""
    stats = _period_stats(rows)
    photos = photo_stats(rows)
    funnel = funnel_series(rows)
    sentiment = {row["key"]: row for row in sentiment_split(rows)}
    dates = [row.date for row in rows if row.date]
    latest = max(dates, default=None)
    keyword = _keyword_stats(client, rows)
    return {
        "label": label,
        "count": stats["count"],
        "avg": stats["avg"],
        "response": stats["response_rate"],
        "negative_pending": funnel["negative_pending"],
        "negative_rate": round(stats["negative"] * 100 / stats["count"]) if stats["count"] else 0,
        "positive_rate": sentiment.get("positive", {}).get("percent", 0),
        "days_since": (today - latest).days if latest else 0,
        "active_days": len(set(dates)),
        "photo_rate": photos["rate"],
        "photos_per_review": round(photos["total"] / stats["count"], 2) if stats["count"] else 0,
        "keyword_rate": keyword["rate"],
    }


def _kpi_sparks(period_rows, gallery, score, unit):
    """Series para el gráfico del hover; `unit` es 'año' o 'mes'."""

    def spark(values, note):
        peak = max((row["raw"] for row in values), default=0) or 1
        points = []
        for index, row in enumerate(values):
            height = max(4, round(row["raw"] * 100 / peak)) if row["raw"] else 3
            points.append({
                "label": row["label"],
                "display": row["display"],
                "height": height,
                "x": round((index + 0.5) * 230 / len(values)),
                "y": 46 - round(height * 44 / 100),
            })
        return {
            "points": points,
            "line": " ".join(f"{point['x']},{point['y']}" for point in points),
            "note": note,
        }

    def column(field, display):
        return [
            {"label": row["label"], "raw": row[field], "display": display(row)}
            for row in period_rows
        ]

    def decimal(value):
        return f"{value:.2f}".replace(".", ",")

    def current(value, note):
        return {
            "points": [{
                "label": "ACT",
                "display": str(value),
                "height": 100,
                "x": 115,
                "y": 2,
            }],
            "line": "",
            "note": note,
        }

    return [
        spark(column("avg", lambda row: f"{row['avg']:.1f}"), f"Media de valoraciones por {unit}"),
        spark(column("count", lambda row: str(row["count"])), f"Reseñas guardadas por {unit}"),
        spark(column("response", lambda row: f"{row['response']}%"), f"% de reseñas respondidas por {unit}"),
        spark(column("negative_pending", lambda row: str(row["negative_pending"])), f"Reseñas 1-2★ sin responder por {unit}"),
        current(gallery, f"Sin histórico por {unit} · la galería es dato actual de la ficha"),
        current(score, f"Sin histórico por {unit} · el score es dato actual de la ficha"),
        spark(column("positive_rate", lambda row: f"{row['positive_rate']}%"), f"% de reseñas 4-5★ por {unit}"),
        spark(column("negative_rate", lambda row: f"{row['negative_rate']}%"), f"% de reseñas 1-2★ por {unit}"),
        spark(column("days_since", lambda row: str(row["days_since"])), f"Días desde la última reseña de cada {unit} (a hoy)"),
        spark(column("active_days", lambda row: str(row["active_days"])), f"Días con al menos una reseña por {unit}"),
        spark(column("photo_rate", lambda row: f"{row['photo_rate']}%"), f"% de reseñas con foto por {unit}"),
        spark(column("photos_per_review", lambda row: decimal(row["photos_per_review"])), f"Fotos aportadas entre reseñas de cada {unit}"),
        spark(column("keyword_rate", lambda row: f"{row['keyword_rate']}%"), f"% de reseñas 5★ con servicio + ciudad por {unit}"),
    ]


def _analysis_charts(client, reviews, today, include_current=True):
    """Ocho gráficos de los últimos 12 meses para analizar la ficha."""
    months = []
    year, month = today.year, today.month
    if not include_current:
        month -= 1
        if month == 0:
            year -= 1
            month = 12
    for _ in range(12):
        months.append((year, month))
        month -= 1
        if month == 0:
            year -= 1
            month = 12
    months.reverse()

    rows = []
    for year, month in months:
        selected = [
            row for row in reviews
            if row.date and row.date.year == year and row.date.month == month
        ]
        stats = _period_stats(selected)
        funnel = funnel_series(selected)
        ratings = [row.rating for row in selected if row.rating is not None]
        count = len(selected)
        five = sum(1 for rating in ratings if rating == 5)
        four = sum(1 for rating in ratings if rating == 4)
        three = sum(1 for rating in ratings if rating == 3)
        low = sum(1 for rating in ratings if rating <= 2)
        photos = photo_stats(selected)
        keyword = _keyword_stats(client, selected)

        texts = [
            re.sub(r"\s+", " ", (row.text or "").strip().casefold())
            for row in selected if len((row.text or "").strip()) >= 10
        ]
        counts = {}
        for text in texts:
            counts[text] = counts.get(text, 0) + 1
        repeated = sum(value - 1 for value in counts.values() if value > 1)
        unique_pct = round((len(texts) - repeated) * 100 / len(texts)) if texts else 100

        positive_words = (
            "bueno", "buena", "excelente", "genial", "recomiendo", "recomendable",
            "gracias", "perfecto", "increíble", "increible",
        )
        low_positive = sum(
            1 for row in selected
            if row.rating is not None and row.rating <= 2
            and any(word in (row.text or "").casefold() for word in positive_words)
        )
        rows.append({
            "label": f"{MONTHS[month][:3].upper()} {str(year)[2:]}",
            "full_label": f"{MONTHS[month]} {year}",
            "count": count,
            "avg": stats["avg"],
            "answered": funnel["answered"],
            "pending": funnel["pending"],
            "negative_pending": funnel["negative_pending"],
            "five": five,
            "five_pct": round(five * 100 / count) if count else 0,
            "four_pct": round(four * 100 / count) if count else 0,
            "mid_pct": round(three * 100 / count) if count else 0,
            "low_pct": round(low * 100 / count) if count else 0,
            "keyword_rate": keyword["rate"],
            "unique_pct": unique_pct,
            "repeat_pct": 100 - unique_pct,
            "positive_low_pct": round(low_positive * 100 / low) if low else 0,
            "photo_rate": photos["rate"],
            "photos_per_review": round(photos["total"] / count, 2) if count else 0,
        })

    peak_count = max((row["count"] for row in rows), default=0) or 1
    peak_negative = max((row["negative_pending"] for row in rows), default=0) or 1
    peak_five = max((row["five"] for row in rows), default=0) or 1
    peak_photos = max((row["photos_per_review"] for row in rows), default=0) or 1

    def line(values, maximum, display, source=None):
        source = rows if source is None else source
        points = []
        for index, (row, value) in enumerate(zip(source, values)):
            points.append({
                "x": round((index + 0.5) * 230 / len(source)),
                "y": max(6, 44 - round(value * 38 / maximum)) if value else 44,
                "display": display(row, value),
            })
        return {
            "line": " ".join(f"{point['x']},{point['y']}" for point in points),
            "points": points,
        }

    rating_line = line(
        [row["avg"] for row in rows], 5,
        lambda row, value: f"{row['full_label']}: {value:.1f}★",
    )
    debt_line = line(
        [row["negative_pending"] for row in rows], peak_negative,
        lambda row, value: f"{row['full_label']}: {value} reseñas 1-2★ sin responder",
    )
    mix_line = line(
        [row["low_pct"] for row in rows], 100,
        lambda row, value: f"{row['full_label']}: {value}% de reseñas 1-2★",
    )
    keyword_line = line(
        [row["five"] for row in rows], peak_five,
        lambda row, value: f"{row['full_label']}: {value} reseñas 5★",
    )
    text_line = line(
        [row["positive_low_pct"] for row in rows], 100,
        lambda row, value: f"{row['full_label']}: {value}% de 1-2★ con texto positivo",
    )
    photo_line = line(
        [row["photos_per_review"] for row in rows], peak_photos,
        lambda row, value: f"{row['full_label']}: {value:.2f} fotos por reseña".replace(".", ","),
    )
    last = rows[-1]

    weekday_rows = []
    for index, name in enumerate(("LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB", "DOM")):
        selected = [row for row in reviews if row.date and row.date.weekday() == index]
        stats = _period_stats(selected)
        weekday_rows.append({
            "label": name,
            "full_label": name,
            "count": stats["count"],
            "avg": stats["avg"],
        })
    peak_weekday = max((row["count"] for row in weekday_rows), default=0) or 1
    weekday_line = line(
        [row["avg"] for row in weekday_rows], 5,
        lambda row, value: f"{row['full_label']}: {value:.1f}★",
        source=weekday_rows,
    )
    best_weekday = max(weekday_rows, key=lambda row: row["count"])

    all_stats = _period_stats(reviews)
    star_rows = []
    cumulative = 0
    for star in range(5, 0, -1):
        count = sum(1 for row in reviews if row.rating == star)
        cumulative += count
        star_rows.append({
            "label": f"{star}★",
            "full_label": f"{star} estrellas",
            "count": count,
            "cumulative": round(cumulative * 100 / len(reviews)) if reviews else 0,
        })
    star_peak = max((row["count"] for row in star_rows), default=0) or 1
    star_line = line(
        [row["cumulative"] for row in star_rows], 100,
        lambda row, value: f"Hasta {row['full_label']}: {value}% acumulado",
        source=star_rows,
    )

    charts = [
        {
            "index": "A1",
            "title": "RITMO Y VALORACIÓN",
            "subtitle": "Reseñas por mes + estrellas medias",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": f"{row['full_label']}: {row['count']} reseñas · {row['avg']:.1f}★",
                    "segments": [{
                        "key": "blue",
                        "height": round(row["count"] * 100 / peak_count),
                    }],
                }
                for row in rows
            ],
            "chart": rating_line,
            "legend": [
                {"key": "blue", "label": "RESEÑAS"},
                {"key": "line", "label": "VALORACIÓN MEDIA"},
            ],
            "note": f"Último mes: {last['count']} reseñas · {last['avg']:.1f}★",
        },
        {
            "index": "A2",
            "title": "DEUDA DE RESPUESTA",
            "subtitle": "Respondidas vs pendientes + negativas sin responder",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['answered']} respondidas · "
                        f"{row['pending']} pendientes · {row['negative_pending']} negativas sin responder"
                    ),
                    "segments": [
                        {"key": "green", "height": round(row["answered"] * 100 / peak_count)},
                        {"key": "red", "height": round(row["pending"] * 100 / peak_count)},
                    ],
                }
                for row in rows
            ],
            "chart": debt_line,
            "legend": [
                {"key": "green", "label": "RESPONDIDAS"},
                {"key": "red", "label": "PENDIENTES"},
                {"key": "line", "label": "1-2★ SIN RESPONDER"},
            ],
            "note": (
                f"Último mes: {last['answered']} respondidas · {last['pending']} pendientes "
                f"· {last['negative_pending']} negativas sin responder"
            ),
        },
        {
            "index": "A3",
            "title": "MEZCLA DE VALORACIONES",
            "subtitle": "Distribución mensual + % de reseñas 1-2★",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['five_pct']}% 5★ · {row['four_pct']}% 4★ "
                        f"· {row['mid_pct']}% 3★ · {row['low_pct']}% 1-2★"
                    ),
                    "segments": [
                        {"key": "red", "height": row["low_pct"]},
                        {"key": "yellow", "height": row["mid_pct"]},
                        {"key": "lime", "height": row["four_pct"]},
                        {"key": "green", "height": row["five_pct"]},
                    ],
                }
                for row in rows
            ],
            "chart": mix_line,
            "legend": [
                {"key": "green", "label": "5★"},
                {"key": "lime", "label": "4★"},
                {"key": "yellow", "label": "3★"},
                {"key": "red", "label": "1-2★"},
                {"key": "line", "label": "% 1-2★"},
            ],
            "note": (
                f"Último mes: {last['five_pct']}% 5★ · {last['low_pct']}% 1-2★"
            ),
        },
        {
            "index": "A4",
            "title": "KEYWORDS LOCALES EN 5★",
            "subtitle": "% de 5★ con servicio + ciudad + nº de reseñas 5★",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['keyword_rate']}% keywords locales "
                        f"· {row['five']} reseñas 5★"
                    ),
                    "segments": [{"key": "blue", "height": row["keyword_rate"]}],
                }
                for row in rows
            ],
            "chart": keyword_line,
            "legend": [
                {"key": "blue", "label": "SERVICIO + CIUDAD"},
                {"key": "line", "label": "RESEÑAS 5★"},
            ],
            "note": f"Último mes: {last['keyword_rate']}% keywords · {last['five']} reseñas 5★",
        },
        {
            "index": "A5",
            "title": "CALIDAD DEL TEXTO",
            "subtitle": "Textos únicos vs repetidos + 1-2★ con texto positivo",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['unique_pct']}% únicos "
                        f"· {row['repeat_pct']}% repetidos "
                        f"· {row['positive_low_pct']}% de 1-2★ positivos"
                    ),
                    "segments": [
                        {"key": "green", "height": row["unique_pct"]},
                        {"key": "red", "height": row["repeat_pct"]},
                    ],
                }
                for row in rows
            ],
            "chart": text_line,
            "legend": [
                {"key": "green", "label": "TEXTO ÚNICO"},
                {"key": "red", "label": "REPETIDO"},
                {"key": "line", "label": "1-2★ POSITIVOS"},
            ],
            "note": (
                f"Último mes: {last['unique_pct']}% únicos · {last['positive_low_pct']}% de 1-2★ positivos"
            ),
        },
        {
            "index": "A6",
            "title": "FOTOS EN RESEÑAS",
            "subtitle": "% de reseñas con foto + fotos por reseña",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['photo_rate']}% con foto "
                        f"· {str(row['photos_per_review']).replace('.', ',')} fotos por reseña"
                    ),
                    "segments": [{"key": "blue", "height": row["photo_rate"]}],
                }
                for row in rows
            ],
            "chart": photo_line,
            "legend": [
                {"key": "blue", "label": "CON FOTO"},
                {"key": "line", "label": "FOTOS POR RESEÑA"},
            ],
            "note": (
                f"Último mes: {last['photo_rate']}% con foto · "
                f"{str(last['photos_per_review']).replace('.', ',')} fotos por reseña"
            ),
        },
        {
            "index": "A7",
            "title": "DÍA DE SEMANA",
            "subtitle": "Cuándo llegan las reseñas + valoración por día",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": f"{row['full_label']}: {row['count']} reseñas · {row['avg']:.1f}★",
                    "segments": [{
                        "key": "blue",
                        "height": round(row["count"] * 100 / peak_weekday),
                    }],
                }
                for row in weekday_rows
            ],
            "chart": weekday_line,
            "legend": [
                {"key": "blue", "label": "RESEÑAS"},
                {"key": "line", "label": "VALORACIÓN"},
            ],
            "note": (
                f"Día más fuerte: {best_weekday['full_label']} "
                f"({best_weekday['count']} reseñas) · media global {all_stats['avg']:.1f}★"
            ),
        },
        {
            "index": "A8",
            "title": "DISTRIBUCIÓN DE ESTRELLAS",
            "subtitle": "De 5★ a 1★ + porcentaje acumulado",
            "columns": [
                {
                    "label": row["label"],
                    "tooltip": (
                        f"{row['full_label']}: {row['count']} reseñas "
                        f"· {row['cumulative']}% acumulado"
                    ),
                    "segments": [{
                        "key": {
                            5: "green", 4: "lime", 3: "yellow", 2: "red", 1: "red",
                        }[int(row["label"][0])],
                        "height": round(row["count"] * 100 / star_peak),
                    }],
                }
                for row in star_rows
            ],
            "chart": star_line,
            "legend": [
                {"key": "green", "label": "5★"},
                {"key": "lime", "label": "4★"},
                {"key": "yellow", "label": "3★"},
                {"key": "red", "label": "1-2★"},
                {"key": "line", "label": "% ACUMULADO"},
            ],
            "note": (
                f"Media {all_stats['avg']:.1f}★ · "
                f"{star_rows[0]['cumulative']}% son 5★"
            ),
        },
    ]

    purposes = {
        "A1": (
            "Relaciona volumen y nota: detecta meses con muchas reseñas pero valoración baja.",
            "Si la línea baja, revisa qué pasó ese mes y pide reseñas nuevas a clientes satisfechos.",
        ),
        "A2": (
            "Mide la deuda de respuesta y cuántas críticas 1-2★ siguen sin contestar.",
            "Responde primero las negativas pendientes y activa avisos para llegar al 100%.",
        ),
        "A3": (
            "Muestra si el problema son críticas reales o solo una mala mezcla de estrellas.",
            "Trabaja las 1-2★; si son pocas, mantén el ritmo y no cambies lo que funciona.",
        ),
        "A4": (
            "Indica si los clientes nombran de forma natural servicio + ciudad en sus 5★.",
            "Pide reseñas con ese lenguaje y cópialo a la descripción y publicaciones.",
        ),
        "A5": (
            "Detecta textos repetidos y valoraciones bajas con palabras positivas, señal de ruido.",
            "Elimina patrones repetidos y pide opiniones concretas: qué servicio, cuándo y en qué zona.",
        ),
        "A6": (
            "Controla las fotos que aportan los clientes, una de las señales más fuertes en Maps.",
            "Pide adjuntar fotos con la reseña y sube una nueva a la ficha cada mes.",
        ),
        "A7": (
            "Revela en qué días aparecen más reseñas y si ese día la nota es mejor o peor.",
            "Pide reseñas justo tras el servicio en tus días fuertes y refuerza los días débiles.",
        ),
        "A8": (
            "Resume el peso real de cada estrella y cuánto aportan las 5★ al total.",
            "Si las 5★ bajan del 80%, prioriza servicio; si ya son altas, protégelo respondiendo todo.",
        ),
    }
    for chart in charts:
        chart["purpose"], chart["action"] = purposes[chart["index"]]
    return charts


KPI_PURPOSES = {
    "RESEÑAS ANALIZADAS": "Cuenta las reseñas del periodo analizado. Marca el tamaño real de la muestra.",
    "FOTOS EN RESEÑAS": "Cuenta imágenes aportadas por clientes en sus reseñas. Aumentan la confianza.",
    "FOTOS POR RESEÑA": "Mide cuántas fotos deja cada cliente. Cuantas más, más prueba social real.",
    "KEYWORDS LOCALES EN 5★": "Comprueba si las reseñas 5★ nombran servicio y ciudad. Ayuda a posicionar búsquedas locales.",
    "VALORACIÓN MEDIA": "Mide la nota global de la ficha. Es lo primero que ve un cliente al buscarte.",
    "RESEÑAS NUEVAS · 30 DÍAS": "Mide si la ficha está viva. Google premia la actividad reciente.",
    "TASA DE RESPUESTA": "Muestra cuántas reseñas reciben respuesta. Responder genera confianza y sube el score.",
    "1-2★ SIN RESPONDER": "Cuenta las críticas graves pendientes. Cada una sin responder es una fuga de clientes.",
    "FOTOS EN LA FICHA": "Controla la galería propia. Más fotos reales aumentan la confianza y el alcance local.",
    "SCORE SEO LOCAL": "Resume en un número el estado SEO de la ficha. Objetivo: 75 o más.",
    "% VALORACIONES POSITIVAS": "Indica qué parte de los clientes está contenta. Objetivo: 85% o más.",
    "% RESEÑAS 1-2★": "Mide el peso de las críticas. Si sube, hay un problema de servicio a corregir.",
    "DÍAS DESDE ÚLTIMA RESEÑA": "Mide la frescura de la ficha. Cuantos menos días, mejor.",
    "DÍAS ACTIVOS": "Cuenta los días con reseñas en el periodo. Muestra constancia, no solo picos.",
    "TASA DE RESPUESTA ·": "Porcentaje de reseñas respondidas en ese año. Mantén 80% o más.",
    "1-2★ SIN RESPONDER ·": "Críticas del año todavía sin contestar. Deben ser cero.",
    "% VALORACIONES POSITIVAS ·": "Clientes contentos en ese año. Objetivo: 85% o más.",
    "% RESEÑAS 1-2★ ·": "Peso de las críticas en ese año. Cuanto más bajo, mejor.",
    "DÍAS DESDE ÚLTIMA RESEÑA ·": "Días sin reseñas hasta el cierre del año. Menos es mejor.",
    "DÍAS ACTIVOS ·": "Días del año con al menos una reseña. Mide constancia.",
}


def _kpi_purpose(label):
    for prefix, text in KPI_PURPOSES.items():
        if label.startswith(prefix):
            return text
    return "Indicador clave del dashboard. Úsalo para seguir la evolución de la ficha."


STOPWORDS = {
    "que", "con", "para", "por", "una", "uno", "los", "las", "del", "la", "el",
    "muy", "más", "mas", "pero", "como", "este", "esta", "esto", "todo", "nada",
    "bien", "mal", "hay", "son", "fue", "han", "has", "sin", "solo", "sobre",
    "tambien", "también", "cuando", "porque", "realmente", "mucho", "mucha",
    "poco", "poca", "casi", "siempre", "nunca", "desde", "hasta", "entre",
}


def _word_topics(reviews):
    """Palabras más repetidas en reseñas 4-5★ y en reseñas 1-2★."""

    def top(subset):
        counts = {}
        for review in subset:
            words = re.findall(r"[a-záéíóúñü]{4,}", (review.text or "").casefold())
            for word in words:
                if word not in STOPWORDS:
                    counts[word] = counts.get(word, 0) + 1
        total = sum(counts.values()) or 1
        return [
            {"word": word, "count": count, "pct": round(count * 100 / total)}
            for word, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
        ]

    return {
        "positive": top([row for row in reviews if row.rating is not None and row.rating >= 4]),
        "negative": top([row for row in reviews if row.rating is not None and row.rating <= 2]),
    }


def _seo_radar(seo):
    """Radar SEO de 5 ejes, dibujado con SVG sin librerías."""
    labels = (
        ("1. Categoría principal", "CATEGORÍA"),
        ("3. Descripción local", "DESCRIPCIÓN"),
        ("4. Atributos del negocio", "ATRIBUTOS"),
        ("7. Respuesta del dueño", "RESPUESTA"),
        ("9. Volumen y frescura de fotos", "FOTOS"),
    )

    def ratio(prefix):
        for item in seo["checks"]:
            if item["label"].startswith(prefix):
                return round(item["points"] * 100 / item["weight"]) if item["weight"] else 0
        return 0

    axes = []
    for index, (prefix, label) in enumerate(labels):
        angle = -math.pi / 2 + index * 2 * math.pi / len(labels)
        value = ratio(prefix)
        radius = 70 * value / 100
        axes.append({
            "label": label,
            "value": value,
            "x": round(100 + radius * math.cos(angle), 1),
            "y": round(100 + radius * math.sin(angle), 1),
            "lx": round(100 + 92 * math.cos(angle), 1),
            "ly": round(100 + 92 * math.sin(angle), 1),
        })

    def polygon(percent):
        points = []
        for index in range(len(axes)):
            angle = -math.pi / 2 + index * 2 * math.pi / len(axes)
            radius = 70 * percent / 100
            points.append(
                f"{round(100 + radius * math.cos(angle), 1)},"
                f"{round(100 + radius * math.sin(angle), 1)}"
            )
        return " ".join(points)

    return {
        "axes": axes,
        "points": " ".join(f"{axis['x']},{axis['y']}" for axis in axes),
        "target": polygon(80),
        "grid": [polygon(percent) for percent in (25, 50, 75, 100)],
    }


def _final_summary(analytics, seo, photos, funnel, ficha_pending, gallery, keyword, verdict):
    """Resumen accionable: bueno, mejorable, cómo Improve y cómo mantenerlo."""
    good = []
    bad = []
    improve = []
    maintain = []

    rating = analytics["satisfaction"] / 20
    response = analytics["response_rate"]
    recent = analytics["recent"]
    photo_rate = photos["rate"]
    keyword_rate = keyword["rate"]

    if rating >= 4.3:
        good.append(f"{rating:.1f}★ de media, por encima del objetivo de 4,3★.")
    else:
        bad.append(f"{rating:.1f}★ de media, por debajo del objetivo de 4,3★.")
    if response >= 80:
        good.append(f"{response}% de respuesta del dueño, en objetivo.")
    else:
        bad.append(f"Solo {response}% de las reseñas tienen respuesta.")
    if 2 <= recent <= 4:
        good.append(f"{recent} reseñas nuevas en 30 días: ritmo saludable.")
    elif recent < 2:
        bad.append(f"Solo {recent} reseñas nuevas en 30 días: la ficha parece parada.")
    else:
        bad.append(f"{recent} reseñas en 30 días: ritmo atípico, revisa su calidad.")
    if photo_rate >= 30:
        good.append(f"{photo_rate}% de reseñas con foto.")
    else:
        bad.append(f"Solo {photo_rate}% de reseñas con foto.")
    if seo["score"] >= 75:
        good.append(f"Score SEO {seo['score']}/100, en zona buena.")
    else:
        bad.append(f"Score SEO {seo['score']}/100, por debajo de 75.")

    if funnel["negative_pending"]:
        bad.append(f"{funnel['negative_pending']} reseñas 1-2★ siguen sin responder.")
        improve.append(
            f"Responde hoy las {funnel['negative_pending']} críticas pendientes, "
            "con empatía y una solución concreta."
        )
    if response < 80:
        improve.append(f"Sube la respuesta del {response}% al 80% y después al 100%.")
    if ficha_pending:
        bad.append(f"{ficha_pending} puntos de la ficha están pendientes.")
        improve.append(f"Completa los {ficha_pending} puntos pendientes de la ficha.")
    if gallery < 30:
        improve.append(f"Sube fotos propias hasta 30 (ahora {gallery}).")
    if keyword_rate < 30:
        improve.append(
            f"Consigue que más clientes mencionen servicio y ciudad: ahora solo {keyword_rate}% en 5★."
        )
    if recent < 2:
        improve.append("Pide 2-4 reseñas nuevas al mes tras cada servicio.")

    if verdict["label"] == "BUENO":
        maintain = [
            "Mantén 2-4 reseñas nuevas cada mes.",
            "Sigue respondiendo el 100%, también las positivas.",
            "Añade una foto nueva a la ficha cada mes.",
            "Revisa cada mes que las reseñas 5★ nombren servicio y ciudad.",
        ]
    else:
        maintain = [
            "Cuando llegues a BUENO, no bajes la guardia: 2-4 reseñas nuevas al mes.",
            "Responde el 100% para que la deuda de respuesta no vuelva a aparecer.",
            "Conserva una foto nueva al mes y actualiza la descripción cada trimestre.",
        ]

    return {
        "tone": verdict["tone"],
        "label": verdict["label"],
        "good": good or ["No hay indicadores en verde todavía; prioriza el plan de mejora."],
        "bad": bad or ["No hay alertas críticas detectadas."],
        "improve": improve or [
            "Mantén el ritmo actual y sigue midiendo respuesta, fotos y keywords."
        ],
        "maintain": maintain,
    }


def seo_checks(client, reviews, photos, funnel, recent, cutoff=None, today=None):
    cutoff = cutoff or timezone.localdate() - timedelta(days=30)
    today = today or timezone.localdate()
    checks = []

    def add(pillar, label, ratio, detail, weight):
        ratio = max(0.0, min(1.0, ratio))
        checks.append({
            "pillar": pillar,
            "label": label,
            "ok": ratio >= 1,
            "level": "ok" if ratio >= 1 else "partial" if ratio > 0 else "bad",
            "detail": detail,
            "tip": SEO_TIPS.get(label, ""),
            "weight": weight,
            "points": round(weight * ratio),
        })

    category = (client.category or "").strip()
    competitor = (client.competitor_category or "").strip()
    if competitor:
        same = category.casefold() == competitor.casefold()
        add(
            "Relevancia", "1. Categoría principal", 1 if same else 0,
            f"{category or 'SIN CATEGORÍA'} vs {competitor}" if same
            else "Tu categoría principal es menos específica que la de tu competencia",
            12,
        )
    else:
        specific = bool(category) and (
            category.casefold() not in GENERIC_CATEGORIES or len(category.split()) > 1
        )
        add(
            "Relevancia", "1. Categoría principal", 1 if specific else 0,
            category or "SIN CATEGORÍA", 12,
        )

    secondary = [item for item in (client.categories or [])[1:] if item]
    add(
        "Relevancia", "2. Categorías secundarias",
        1 if 3 <= len(secondary) <= 9 else 0.5 if secondary else 0,
        f"{len(secondary)} de 9 posibles · objetivo 3-9", 9,
    )

    description = client.description or ""
    first = description[:250].casefold()
    city = _seo_city(client)
    terms = _seo_terms(client)
    has_city = bool(city) and city in first
    has_service = any(term in first for term in terms)
    if len(description) < 200 or not (has_city and has_service):
        description_ratio = 0
        detail = (
            "Descripción demasiado corta, falta relevancia" if len(description) < 200
            else f"{len(description)} caracteres · ciudad {'sí' if has_city else 'no'} · servicio {'sí' if has_service else 'no'}"
        )
    else:
        description_ratio = 1 if 400 <= len(description) <= 750 else 0.5
        detail = f"{len(description)} caracteres · ciudad y servicio en las primeras 250 letras"
    add("Relevancia", "3. Descripción local", description_ratio, detail, 9)

    attributes = client.attributes or []
    add(
        "Relevancia", "4. Atributos del negocio",
        1 if len(attributes) >= 5 else 0.5 if attributes else 0,
        f"{len(attributes)} marcados · objetivo 5-8", 10,
    )

    rating = client.rating or 0
    add(
        "Prominencia", "5. Puntuación media", 1 if rating >= 4.3 else 0.5 if rating >= 4 else 0,
        f"{rating:.1f}★ · objetivo ≥ 4.3", 8,
    )

    add(
        "Prominencia", "6. Frescura de reseñas", 1 if recent >= 2 else 0.5 if recent == 1 else 0,
        f"{recent} en 30 días · objetivo 2-4" if recent else "Riesgo: Tu perfil parece abandonado", 9,
    )

    rate = funnel.get("rate", 0)
    add(
        "Prominencia", "7. Respuesta del dueño", rate / 80,
        f"{rate}% respondido · objetivo > 80%", 8,
    )

    keyword = _keyword_stats(client, reviews, city, terms)
    keyword_rate = keyword["rate"]
    add(
        "Prominencia", "8. Keywords en reseñas", keyword_rate / 30,
        f"{keyword_rate}% de reseñas 5★ mencionan servicio y ciudad · objetivo 30%", 10,
    )

    recent_photo = any(
        (row.photo_count or 0) > 0 and row.date and row.date >= cutoff for row in reviews
    )
    photo_total = client.photo_total or 0
    photo_ratio = (0.5 if photo_total >= 30 else 0.25 if photo_total else 0)
    photo_ratio += 0.5 if recent_photo else 0
    add(
        "Actividad y confianza", "9. Volumen y frescura de fotos", photo_ratio,
        f"{photo_total} fotos · {'1 nueva en 30 días' if recent_photo else 'sin fotos nuevas en 30 días'}", 25,
    )

    score = sum(check["points"] for check in checks)
    state = "good" if score >= 75 else "ok" if score >= 50 else "critical"
    return {"score": score, "state": state, "checks": checks}


def _client_seo_summary(client, today):
    """Score y semáforo de pilares para la tarjeta del cliente del buscador."""
    reviews = list(client.reviews.all())
    photos = photo_stats(reviews)
    funnel = funnel_series(reviews)
    cutoff = today - timedelta(days=30)
    recent = sum(1 for row in reviews if row.date and row.date >= cutoff)
    seo = seo_checks(
        client, reviews, photos, funnel, recent, cutoff=cutoff, today=today
    )
    pillars, _, _ = _report_analysis(seo, _period_stats(reviews), funnel, photos)
    return {
        "score": seo["score"],
        "state": seo["state"],
        "pillars": [
            {
                "glyph": f"P{index}",
                "label": row["label"].upper(),
                "percent": row["percent"],
                "tone": "green" if row["percent"] >= 80 else "yellow" if row["percent"] >= 40 else "red",
                "state": "BUENO" if row["percent"] >= 80 else "MEJORA" if row["percent"] >= 40 else "CRÍTICO",
            }
            for index, row in enumerate(pillars, start=1)
        ],
    }


def ranked_clients(queryset=None):
    stats = {
        row["client_id"]: row["count"]
        for row in Review.objects.values("client_id").annotate(count=Count("id"))
    }
    rows = []
    for client in queryset or Client.objects.all():
        count = stats.get(client.pk, 0)
        rating = client.rating or 0
        if rating < 3.8:
            status, key = "CRÍTICO", "critical"
        elif rating >= 4.3 and count >= MIN_REVIEWS:
            status, key = "RECOMENDADO", "recommended"
        elif count >= MIN_REVIEWS:
            status, key = "OBSERVAR", "watch"
        else:
            status, key = "POCA MUESTRA", "low_sample"
        client.rank_status = status
        client.rank_key = key
        client.rank_rating = round(rating, 2)
        client.rank_count = count
        client.rank_low_sample = count < MIN_REVIEWS
        rows.append(client)
    return rows


def _auto_publish():
    """Tras analizar en local, exporta y sube a GitHub automáticamente."""
    if (
        "test" in sys.argv
        or not settings.AUTO_EXPORT_FIXTURE
        or not settings.AUTO_PUSH_GITHUB
    ):
        return None
    try:
        call_command("publicar", stdout=io.StringIO(), stderr=io.StringIO())
        return True
    except Exception:
        logging.getLogger(__name__).exception("No se pudo publicar en GitHub")
        return False


def _publish_notice(result):
    if result is True:
        return " Datos publicados en GitHub; Render los desplegará automáticamente."
    if result is False:
        return " No se pudo publicar en GitHub; revisa la consola local."
    return ""


def _last_updated_label(value=None):
    value = value or timezone.now()
    return timezone.localtime(value).strftime("%d/%m/%Y")


def _client_site_folder(client):
    base = slugify(client.name) or f"cliente-{client.pk}"
    folder = CLIENT_SITE_ROOT / base
    owner = folder / ".owner"
    if owner.exists() and owner.read_text(encoding="utf-8").strip() != str(client.pk):
        folder = CLIENT_SITE_ROOT / f"{base}-{client.pk}"
    return folder


def _client_site_relative_path(client):
    folder = _client_site_folder(client)
    try:
        return folder.relative_to(settings.BASE_DIR).as_posix()
    except ValueError:
        return str(folder)


def _client_site_context(client):
    payload = build_report_payload(client, "general")
    counts = client.rating_counts or {}
    reviews = [
        {
            "date": review.date.strftime("%d/%m/%Y") if review.date else "—",
            "author": review.author or "Sin nombre",
            "rating": review.rating if review.rating is not None else "—",
            "text": review.text or "",
            "response": review.owner_response or "",
            "photos": review.photo_count or 0,
            "helpful": review.helpful_count or 0,
            "url": review.review_url or "",
        }
        for review in client.reviews.all()
    ]
    fields = [
        ("NOMBRE", client.name),
        ("CATEGORÍA", client.category or "—"),
        ("CATEGORÍAS DE GOOGLE", ", ".join(client.categories or []) or "—"),
        ("DIRECCIÓN", client.address or "—"),
        ("ZONA", normalize_zone(client.zone) or "—"),
        ("PAÍS", client.country or "—"),
        ("TELÉFONO", client.phone or "—"),
        ("SITIO WEB", client.website_url or "—"),
        ("COMPETIDOR", client.competitor_url or "—"),
        ("CATEGORÍA COMPETIDORA", client.competitor_category or "—"),
        ("HORARIO", client.hours or "—"),
        ("ÚLTIMO POST", client.last_post_date.strftime("%d/%m/%Y") if client.last_post_date else "—"),
        ("VALORACIÓN", f"{client.rating:.1f}★" if client.rating is not None else "—"),
        ("RESEÑAS TOTALES DE LA FICHA", client.review_total),
        ("RESEÑAS GUARDADAS", len(reviews)),
        ("FOTOS EN LA FICHA", client.photo_total),
        ("VALORACIONES POR ESTRELLA", ", ".join(
            f"{star}★: {counts.get(str(star), counts.get(star, 0))}"
            for star in range(5, 0, -1)
        )),
        ("RESEÑAS DISPONIBLES", "Sí" if client.reviews_available else "No"),
        ("VISTA LIMITADA", "Sí" if client.limited_view else "No"),
        ("DESCRIPCIÓN", client.description or "—"),
        ("ATRIBUTOS", ", ".join(client.attributes or []) or "—"),
        ("URL DE ORIGEN", client.source_url),
        ("URL RESUELTA", client.resolved_url or "—"),
        ("PLACE ID", client.place_id),
        ("ALTA EN EL SISTEMA", _last_updated_label(client.created_at)),
        ("ÚLTIMA ACTUALIZACIÓN", _last_updated_label(client.updated_at)),
    ]
    return {
        "client": client,
        "payload": payload,
        "fields": fields,
        "reviews": reviews,
        "generated": _last_updated_label(),
        "folder": _client_site_relative_path(client),
        "website_check_json": json.dumps(
            client.website_check or {}, indent=2, ensure_ascii=False, default=str
        ),
        "raw_data_json": json.dumps(
            client.raw_data or {}, indent=2, ensure_ascii=False, default=str
        ),
    }


def _render_client_site_html(client):
    return render_to_string("core/client_site.html", _client_site_context(client))


def _save_client_site(client, html=None):
    if "test" in sys.argv:
        return None
    html = html or _render_client_site_html(client)
    folder = _client_site_folder(client)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".owner").write_text(str(client.pk), encoding="utf-8")
    (folder / "index.html").write_text(html, encoding="utf-8")
    return folder


def _scraping_disabled(request):
    messages.error(
        request,
        "La actualización desde Google Maps está desactivada en Render (plan Free). "
        "Se muestran los datos guardados. Para actualizar, ejecuta "
        "python manage.py sync_reviews y sync_photos en local, o usa un plan de pago.",
    )


def search(request):
    form = ClientUrlForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not settings.ENABLE_SCRAPING:
            _scraping_disabled(request)
            return redirect("search")
        try:
            client = ingest(form.cleaned_data["url"], user_data_dir=profile_dir())
            category = form.cleaned_data.get("category", "").strip()
            if category:
                client.category = category
                client.save(update_fields=["category"])
            _save_client_site(client)
            published = _auto_publish()
            messages.success(
                request,
                f"Análisis de {client.name} completado: "
                f"{getattr(client, 'new_reviews_added', 0)} reseñas guardadas. "
                f"Última actualización: {_last_updated_label(client.updated_at)}."
                + _publish_notice(published),
            )
            return redirect("dashboard", pk=client.pk)
        except Exception as error:
            messages.error(request, f"No se pudo analizar la URL: {error}")
    q = request.GET.get("q", "").strip()
    min_reviews = _safe_int(request.GET.get("min_resenas"), 0)
    min_rating = _safe_int(request.GET.get("min_rating"), 0) / 10
    order = request.GET.get("orden", "reviews")
    clients = ranked_clients()
    today = timezone.localdate()
    for row in clients:
        row.display_zone = normalize_zone(row.zone)
        summary = _client_seo_summary(row, today)
        row.seo_score = summary["score"]
        row.seo_state = summary["state"]
        row.seo_pillars = summary["pillars"]
    if q:
        needle = q.casefold()
        clients = [
            row for row in clients
            if any(
                needle in (value or "").casefold()
                for value in (
                    row.name, row.category, row.address, row.zone, row.country,
                    row.resolved_url or "", row.source_url or "",
                )
            )
        ]
    if min_reviews:
        clients = [row for row in clients if row.rank_count >= min_reviews]
    if min_rating:
        clients = [row for row in clients if (row.rating or 0) >= min_rating]
    status_priority = {
        "recommended": 0,
        "watch": 1,
        "low_sample": 2,
        "critical": 3,
    }

    def group_key(row):
        return (
            (row.country or "").lower(),
            row.display_zone.casefold(),
            (row.category or "").lower(),
        )

    def name_key(row):
        return row.name.lower()

    def status_key(row):
        return status_priority.get(row.rank_key, 4)

    if order == "rating":
        clients.sort(key=lambda row: (*group_key(row), status_key(row), -(row.rating or 0), -row.rank_count, name_key(row)))
    elif order == "reviews":
        clients.sort(key=lambda row: (*group_key(row), status_key(row), -row.rank_count, -(row.rating or 0), name_key(row)))
    else:
        order = "grupo"
        clients.sort(key=lambda row: (*group_key(row), status_key(row), -(row.rating or 0), -row.rank_count, name_key(row)))
    return render(
        request,
        "core/search.html",
        {
            "form": form,
            "q": q,
            "clients": clients,
            "min_reviews": min_reviews,
            "min_rating": min_rating,
            "order": order,
        },
    )


def dashboard(request, pk):
    client = get_object_or_404(Client, pk=pk)
    ranked_client = ranked_clients(Client.objects.filter(pk=pk))[0]
    counts = client.rating_counts or {}
    distribution = []
    for star in range(5, 0, -1):
        count = counts.get(str(star), 0)
        percent = round(count * 100 / client.review_total) if client.review_total else 0
        distribution.append({"star": star, "count": count, "percent": percent})

    reviews = list(client.reviews.all())
    photos = photo_stats(reviews)
    photos["gallery"] = client.photo_total
    funnel = funnel_series(reviews)
    total = len(reviews)
    answered = [review for review in reviews if review.owner_response.strip()]
    negative = [review for review in reviews if review.rating is not None and review.rating <= 2]
    negative_answered = [review for review in negative if review.owner_response.strip()]
    cutoff = timezone.localdate() - timedelta(days=30)
    portfolio_rating = Client.objects.exclude(pk=pk).aggregate(avg=Avg("rating"))["avg"]
    monthly = monthly_series(reviews)
    daily = daily_series(reviews)
    daily_average = sum(row["count"] for row in daily) / len(daily)
    today = timezone.localdate()
    start = today - timedelta(days=len(daily) - 1)
    other_clients = Client.objects.exclude(pk=pk).count()
    portfolio_daily = (
        Review.objects.filter(date__range=(start, today)).exclude(client_id=pk).count()
        / (other_clients * len(daily))
        if other_clients
        else 0
    )
    if portfolio_daily:
        ratio = daily_average / portfolio_daily
        if ratio >= 1.1:
            daily_status = {"key": "good", "label": "BUEN RITMO · POR ENCIMA DEL PROMEDIO"}
        elif ratio >= 0.8:
            daily_status = {"key": "ok", "label": "RITMO NORMAL · EN EL PROMEDIO"}
        else:
            daily_status = {"key": "low", "label": "POR DEBAJO DEL PROMEDIO"}
    else:
        daily_status = {"key": "none", "label": "SIN COMPARATIVA"}

    analytics = {
        "total": total,
        "answered": len(answered),
        "pending": total - len(answered),
        "response_rate": round(len(answered) * 100 / total) if total else 0,
        "negative": len(negative),
        "negative_rate": round(len(negative) * 100 / total) if total else 0,
        "negative_response_rate": round(len(negative_answered) * 100 / len(negative)) if negative else 0,
        "satisfaction": round((client.rating or 0) * 20),
        "recent": sum(1 for review in reviews if review.date and review.date >= cutoff),
        "sentiment": sentiment_split(reviews),
        "best_month": max(monthly, key=lambda row: row["avg"]) if monthly else None,
        "worst_month": min(monthly, key=lambda row: row["avg"]) if monthly else None,
        "portfolio_rating": round(portfolio_rating, 2) if portfolio_rating is not None else None,
        "vs_portfolio": round((client.rating or 0) - portfolio_rating, 2) if portfolio_rating is not None else None,
    }

    seo = seo_checks(client, reviews, photos, funnel, analytics["recent"])
    radar = radar_series(client, reviews, list(Review.objects.all()))

    rating_value = round(client.rating or 0, 1)
    recent_value = analytics["recent"]
    response_value = analytics["response_rate"]
    negative_pending = funnel["negative_pending"]
    gallery_value = photos["gallery"] or 0
    seo_state = {"good": "bueno", "ok": "aceptable", "critical": "crítico"}.get(
        seo["state"], seo["state"]
    )
    recent_foot = (
        "objetivo 2-4 · ritmo correcto" if 2 <= recent_value <= 4
        else "ritmo atípico · revisar calidad" if recent_value > 8
        else "objetivo 2-4 · subir ritmo"
    )
    kpis = [
        {
            "label": "VALORACIÓN MEDIA",
            "value": f"{rating_value:.1f}★",
            "foot": "objetivo ≥ 4,3★",
            "tone": "green" if rating_value >= 4.3 else "yellow" if rating_value >= 4 else "red",
            "glyph": "01",
        },
        {
            "label": "RESEÑAS NUEVAS · 30 DÍAS",
            "value": recent_value,
            "foot": recent_foot,
            "tone": "green" if 2 <= recent_value <= 8 else "yellow" if recent_value else "red",
            "glyph": "02",
        },
        {
            "label": "TASA DE RESPUESTA",
            "value": f"{response_value}%",
            "foot": f"{analytics['answered']}/{total} respondidas · meta ≥ 80%",
            "tone": "green" if response_value >= 80 else "yellow" if response_value >= 40 else "red",
            "glyph": "03",
        },
        {
            "label": "1-2★ SIN RESPONDER",
            "value": negative_pending,
            "foot": f"de {funnel['negative']} negativas · meta 0",
            "tone": "green" if negative_pending == 0 else "yellow" if negative_pending <= 3 else "red",
            "glyph": "04",
        },
        {
            "label": "FOTOS EN LA FICHA",
            "value": gallery_value,
            "foot": "meta ≥ 30 · 1 nueva/mes",
            "tone": "green" if gallery_value >= 30 else "yellow" if gallery_value else "red",
            "glyph": "05",
        },
        {
            "label": "SCORE SEO LOCAL",
            "value": seo["score"],
            "foot": f"estado {seo_state} · meta ≥ 75",
            "tone": "green" if seo["score"] >= 75 else "yellow" if seo["score"] >= 50 else "red",
            "glyph": "06",
        },
    ]

    sentiment_general = {row["key"]: row for row in analytics["sentiment"]}
    positive = sentiment_general.get("positive", {})
    dated_reviews = [row.date for row in reviews if row.date]
    latest_review = max(dated_reviews, default=None)
    days_since_review = (today - latest_review).days if latest_review else None
    active_days_value = sum(1 for row in daily if row["count"])
    photos_per_review = round(photos["total"] / total, 2) if total else 0
    keyword_general = _keyword_stats(client, reviews)
    kpis.extend([
        {
            "label": "% VALORACIONES POSITIVAS",
            "value": f"{positive.get('percent', 0)}%",
            "foot": f"{positive.get('count', 0)} de {total} · objetivo ≥ 85%",
            "tone": "green" if positive.get("percent", 0) >= 85 else "yellow" if positive.get("percent", 0) >= 75 else "red",
            "glyph": "07",
        },
        {
            "label": "% RESEÑAS 1-2★",
            "value": f"{analytics['negative_rate']}%",
            "foot": f"{analytics['negative']} de {total} · objetivo ≤ 5%",
            "tone": "green" if analytics["negative_rate"] <= 5 else "yellow" if analytics["negative_rate"] <= 10 else "red",
            "glyph": "08",
        },
        {
            "label": "DÍAS DESDE ÚLTIMA RESEÑA",
            "value": days_since_review if days_since_review is not None else "—",
            "foot": f"última: {latest_review.strftime('%d/%m/%Y')} · objetivo ≤ 3 días" if latest_review else "sin reseñas con fecha",
            "tone": "green" if days_since_review is not None and days_since_review <= 3 else "yellow" if days_since_review is not None and days_since_review <= 7 else "red",
            "glyph": "09",
        },
        {
            "label": "DÍAS ACTIVOS · 30 DÍAS",
            "value": active_days_value,
            "foot": "de 30 días · objetivo ≥ 10",
            "tone": "green" if active_days_value >= 10 else "yellow" if active_days_value >= 5 else "red",
            "glyph": "10",
        },
        {
            "label": "RESEÑAS CON FOTO",
            "value": f"{photos['rate']}%",
            "foot": f"{photos['reviews']} de {total} · meta ≥ 30%",
            "tone": "green" if photos["rate"] >= 30 else "yellow" if photos["rate"] >= 15 else "red",
            "glyph": "11",
        },
        {
            "label": "FOTOS POR RESEÑA",
            "value": photos_per_review,
            "foot": f"{photos['total']} fotos en reseñas · objetivo ≥ 1",
            "tone": "green" if photos_per_review >= 1 else "yellow" if photos_per_review >= 0.5 else "red",
            "glyph": "12",
        },
        {
            "label": "KEYWORDS LOCALES EN 5★",
            "value": f"{keyword_general['rate']}%",
            "foot": f"{keyword_general['matched']} de {keyword_general['total']} reseñas 5★ · meta 30%",
            "tone": "green" if keyword_general["rate"] >= 30 else "yellow" if keyword_general["rate"] >= 10 else "red",
            "glyph": "13",
        },
    ])

    kpi_tab = "year" if request.GET.get("tab") == "year" else "general"
    years = sorted({row.date.year for row in reviews if row.date}, reverse=True)
    fallback_year = years[0] if years else today.year
    selected_year = _safe_int(request.GET.get("anio"), fallback_year)
    if selected_year not in years:
        selected_year = fallback_year
    year_reviews = [
        row for row in reviews if row.date and row.date.year == selected_year
    ]
    year_stats = _period_stats(year_reviews)
    year_photos = photo_stats(year_reviews)
    year_funnel = funnel_series(year_reviews)
    year_rating = year_stats["avg"]
    year_response = year_stats["response_rate"]
    year_negative_pending = year_funnel["negative_pending"]
    year_kpis = [
        {
            "label": f"VALORACIÓN MEDIA · {selected_year}",
            "value": f"{year_rating:.1f}★",
            "foot": "objetivo ≥ 4,3★",
            "tone": "green" if year_rating >= 4.3 else "yellow" if year_rating >= 4 else "red",
            "glyph": "01",
        },
        {
            "label": f"RESEÑAS EN {selected_year}",
            "value": year_stats["count"],
            "foot": f"de {total} guardadas",
            "tone": "blue",
            "glyph": "02",
        },
        {
            "label": f"TASA DE RESPUESTA · {selected_year}",
            "value": f"{year_response}%",
            "foot": f"{year_stats['answered']}/{year_stats['count']} respondidas · meta ≥ 80%",
            "tone": "green" if year_response >= 80 else "yellow" if year_response >= 40 else "red",
            "glyph": "03",
        },
        {
            "label": f"1-2★ SIN RESPONDER · {selected_year}",
            "value": year_negative_pending,
            "foot": f"de {year_funnel['negative']} negativas · meta 0",
            "tone": "green" if year_negative_pending == 0 else "yellow" if year_negative_pending <= 3 else "red",
            "glyph": "04",
        },
        {
            "label": f"FOTOS EN RESEÑAS · {selected_year}",
            "value": year_photos["reviews"],
            "foot": f"{year_photos['rate']}% de {year_stats['count']} · meta ≥ 30%",
            "tone": "green" if year_photos["rate"] >= 30 else "yellow" if year_photos["rate"] else "red",
            "glyph": "05",
        },
        {
            "label": "SCORE SEO · FICHA ACTUAL",
            "value": seo["score"],
            "foot": f"estado {seo_state} · meta ≥ 75",
            "tone": "green" if seo["score"] >= 75 else "yellow" if seo["score"] >= 50 else "red",
            "glyph": "06",
        },
    ]

    year_sentiment = {row["key"]: row for row in sentiment_split(year_reviews)}
    year_positive = year_sentiment.get("positive", {})
    year_dates = [row.date for row in year_reviews if row.date]
    year_latest = max(year_dates, default=None)
    year_days_since = (today - year_latest).days if year_latest else None
    year_active_days = len(set(year_dates))
    year_days_total = 366 if calendar.isleap(selected_year) else 365
    year_photos_per_review = (
        round(year_photos["total"] / year_stats["count"], 2)
        if year_stats["count"] else 0
    )
    year_keyword = _keyword_stats(client, year_reviews)
    year_negative_rate = (
        round(year_stats["negative"] * 100 / year_stats["count"])
        if year_stats["count"] else 0
    )
    year_kpis.extend([
        {
            "label": f"% VALORACIONES POSITIVAS · {selected_year}",
            "value": f"{year_positive.get('percent', 0)}%",
            "foot": f"{year_positive.get('count', 0)} de {year_stats['count']} · objetivo ≥ 85%",
            "tone": "green" if year_positive.get("percent", 0) >= 85 else "yellow" if year_positive.get("percent", 0) >= 75 else "red",
            "glyph": "07",
        },
        {
            "label": f"% RESEÑAS 1-2★ · {selected_year}",
            "value": f"{year_negative_rate}%",
            "foot": f"{year_stats['negative']} de {year_stats['count']} · objetivo ≤ 5%",
            "tone": "green" if year_negative_rate <= 5 else "yellow" if year_negative_rate <= 10 else "red",
            "glyph": "08",
        },
        {
            "label": f"DÍAS DESDE ÚLTIMA RESEÑA · {selected_year}",
            "value": year_days_since if year_days_since is not None else "—",
            "foot": f"última: {year_latest.strftime('%d/%m/%Y')}" if year_latest else "sin reseñas con fecha",
            "tone": "green" if year_days_since is not None and year_days_since <= 3 else "yellow" if year_days_since is not None and year_days_since <= 7 else "red",
            "glyph": "09",
        },
        {
            "label": f"DÍAS ACTIVOS · {selected_year}",
            "value": year_active_days,
            "foot": f"de {year_days_total} días del año · objetivo ≥ 120",
            "tone": "green" if year_active_days >= 120 else "yellow" if year_active_days >= 60 else "red",
            "glyph": "10",
        },
        {
            "label": f"RESEÑAS CON FOTO · {selected_year}",
            "value": f"{year_photos['rate']}%",
            "foot": f"{year_photos['reviews']} de {year_stats['count']} · meta ≥ 30%",
            "tone": "green" if year_photos["rate"] >= 30 else "yellow" if year_photos["rate"] >= 15 else "red",
            "glyph": "11",
        },
        {
            "label": f"FOTOS POR RESEÑA · {selected_year}",
            "value": year_photos_per_review,
            "foot": f"{year_photos['total']} fotos en reseñas · objetivo ≥ 1",
            "tone": "green" if year_photos_per_review >= 1 else "yellow" if year_photos_per_review >= 0.5 else "red",
            "glyph": "12",
        },
        {
            "label": f"KEYWORDS LOCALES EN 5★ · {selected_year}",
            "value": f"{year_keyword['rate']}%",
            "foot": f"{year_keyword['matched']} de {year_keyword['total']} reseñas 5★ · meta 30%",
            "tone": "green" if year_keyword["rate"] >= 30 else "yellow" if year_keyword["rate"] >= 10 else "red",
            "glyph": "13",
        },
    ])

    year_periods = [
        _period_metrics(
            client,
            [row for row in reviews if row.date and row.date.year == year],
            today,
            str(year)[2:],
        )
        for year in sorted(years)
    ]
    last_month = 12 if selected_year < today.year else today.month
    month_periods = [
        _period_metrics(
            client,
            [
                row for row in reviews
                if row.date and row.date.year == selected_year
                and row.date.month == month
            ],
            today,
            MONTHS[month][:3].upper(),
        )
        for month in range(1, last_month + 1)
    ]

    pillars, _, _ = _report_analysis(seo, analytics, funnel, photos)
    pillars = [
        {
            "label": row["label"].upper(),
            "value": f"{row['percent']}%",
            "foot": f"{row['score']}/{row['max']} pts · {row['diagnosis']}",
            "tone": "green" if row["percent"] >= 80 else "yellow" if row["percent"] >= 40 else "red",
            "state": "BUENO" if row["percent"] >= 80 else "MEJORA" if row["percent"] >= 40 else "CRÍTICO",
            "glyph": f"P{index}",
        }
        for index, row in enumerate(pillars, start=1)
    ]
    secondary_count = len([item for item in (client.categories or [])[1:] if item])
    description_len = len(client.description or "")
    attributes_count = len(client.attributes or [])
    gallery_count = client.photo_total or 0
    ficha_checks = [
        {
            "label": "Descripción local con servicio y ciudad",
            "value": f"{description_len} caracteres · objetivo 400-750",
            "ok": description_len >= 200,
        },
        {
            "label": "Atributos del negocio",
            "value": f"{attributes_count} marcados · objetivo 5-8",
            "ok": attributes_count >= 5,
        },
        {
            "label": "Categorías secundarias",
            "value": f"{secondary_count} de 9 posibles · objetivo 3-9",
            "ok": 3 <= secondary_count <= 9,
        },
        {
            "label": "Teléfono",
            "value": client.phone or "Falta en la ficha",
            "ok": bool(client.phone),
        },
        {
            "label": "Sitio web",
            "value": "Añadido" if client.website_url else "Falta en la ficha",
            "ok": bool(client.website_url),
        },
        {
            "label": "Publicaciones de Google",
            "value": "Con fecha registrada" if client.last_post_date else "Sin publicaciones",
            "ok": bool(client.last_post_date),
        },
        {
            "label": "Galería propia",
            "value": f"{gallery_count} fotos · objetivo 30",
            "ok": gallery_count >= 30,
        },
    ]
    ficha_pending = sum(1 for item in ficha_checks if not item["ok"])
    for kpi, spark in zip(
        kpis, _kpi_sparks(year_periods, gallery_value, seo["score"], "año")
    ):
        kpi["spark"] = spark
    for kpi, spark in zip(
        year_kpis, _kpi_sparks(month_periods, gallery_value, seo["score"], "mes")
    ):
        kpi["spark"] = spark
    active_kpis = year_kpis if kpi_tab == "year" else kpis
    for kpi in active_kpis:
        kpi["purpose"] = _kpi_purpose(kpi["label"])
    report_max_month = today.month if selected_year == today.year else 12
    report_month = min(_safe_int(request.GET.get("mes"), today.month), report_max_month)
    spark_title = "EVOLUCIÓN POR MES" if kpi_tab == "year" else "EVOLUCIÓN POR AÑO"
    verdict = _verdict(
        active_kpis,
        seo,
        year_negative_pending if kpi_tab == "year" else negative_pending,
        ficha_pending,
        str(selected_year) if kpi_tab == "year" else "GENERAL",
    )

    return render(
        request,
        "core/dashboard.html",
        {
            "client": client,
            "ranked_client": ranked_client,
            "category_form": ClientCategoryForm(initial={"category": client.category}),
            "distribution": distribution,
            "total_reviews": total,
            "analytics": analytics,
            "analysis_charts": _analysis_charts(client, reviews, today),
            "word_topics": _word_topics(reviews),
            "seo_radar": _seo_radar(seo),
            "final_summary": _final_summary(
                analytics, seo, photos, funnel, ficha_pending,
                gallery_value, keyword_general, verdict,
            ),
            "kpis": kpis,
            "year_kpis": year_kpis,
            "active_kpis": active_kpis,
            "kpi_tab": kpi_tab,
            "years": years,
            "selected_year": selected_year,
            "report_years": sorted(set(years + [today.year]), reverse=True),
            "report_max_month": report_max_month,
            "report_month": report_month,
            "report_months": [
                {"value": month, "label": MONTHS[month].upper(), "selected": month == report_month}
                for month in range(1, report_max_month + 1)
            ],
            "spark_title": spark_title,
            "verdict": verdict,
            "pillars": pillars,
            "ficha_checks": ficha_checks,
            "ficha_pending": ficha_pending,
            "photos": photos,
            "photo_breakdown": photo_review_breakdown(reviews),
            "funnel": funnel,
            "seo": seo,
            "radar": radar,
            "radar_geo": radar_geometry(radar),
            "monthly": monthly,
            "daily": daily,
            "daily_average": round(daily_average, 1),
            "portfolio_daily": round(portfolio_daily, 1),
            "active_days": active_days_value,
            "daily_status": daily_status,
            "client_site_folder": _client_site_relative_path(client),
        },
    )


def client_site(request, pk):
    client = get_object_or_404(Client, pk=pk)
    html = _render_client_site_html(client)
    _save_client_site(client, html)
    response = HttpResponse(html, content_type="text/html; charset=utf-8")
    if request.GET.get("descargar") == "1":
        filename = f"web_{slugify(client.name) or 'cliente'}.html"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def refresh(request, pk):
    if request.method == "POST":
        if not settings.ENABLE_SCRAPING:
            _scraping_disabled(request)
            return redirect("dashboard", pk=pk)
        client = get_object_or_404(Client, pk=pk)
        try:
            full = request.POST.get("full") == "1"
            updated = ingest(
                client.resolved_url or client.source_url,
                user_data_dir=profile_dir(),
                client=client,
                full=full,
            )
            added = getattr(updated, "new_reviews_added", 0)
            _save_client_site(updated)
            published = _auto_publish()
            messages.success(
                request,
                f"Datos de {updated.name} actualizados: {added} reseñas nuevas · "
                f"{updated.reviews.count()} de {updated.review_total} guardadas. "
                f"Última actualización: {_last_updated_label(updated.updated_at)}."
                + _publish_notice(published),
            )
        except Exception as error:
            messages.error(request, f"No se pudo actualizar: {error}")
        if request.POST.get("next") == reverse("search"):
            return redirect("search")
        return redirect("dashboard", pk=pk)
    return redirect("dashboard", pk=pk)


def set_category(request, pk):
    client = get_object_or_404(Client, pk=pk)
    if request.method == "POST":
        form = ClientCategoryForm(request.POST)
        if form.is_valid():
            client.category = form.cleaned_data["category"].strip()
            client.save(update_fields=["category"])
            _save_client_site(client)
            published = _auto_publish()
            messages.success(
                request,
                f"Categoría de {client.name}: {client.category}."
                + _publish_notice(published),
            )
    return redirect("dashboard", pk=pk)


def delete_client(request, pk):
    if request.method == "POST":
        client = get_object_or_404(Client, pk=pk)
        name = client.name
        client.delete()
        published = _auto_publish()
        messages.success(
            request,
            f"Cliente {name} eliminado." + _publish_notice(published),
        )
    return redirect("search")


def refresh_all(request):
    if request.method == "POST":
        if not settings.ENABLE_SCRAPING:
            _scraping_disabled(request)
            return redirect("search")
        updated = 0
        added = 0
        for client in Client.objects.all():
            try:
                result = ingest(
                    client.resolved_url or client.source_url,
                    user_data_dir=profile_dir(),
                    client=client,
                )
                updated += 1
                added += getattr(result, "new_reviews_added", 0)
                _save_client_site(result)
            except Exception as error:
                messages.error(request, f"{client.name}: {error}")
        published = _auto_publish()
        messages.success(
            request,
            f"{updated} clientes actualizados · {added} reseñas nuevas. "
            f"Última actualización: {_last_updated_label()}."
            + _publish_notice(published),
        )
        return redirect("search")
    return redirect("search")


REPORT_KINDS = {"general", "anual", "mensual"}


def _safe_int(value, fallback):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _period_stats(reviews):
    ratings = [review.rating for review in reviews if review.rating is not None]
    answered = sum(1 for review in reviews if (review.owner_response or "").strip())
    count = len(reviews)
    return {
        "count": count,
        "avg": round(sum(ratings) / len(ratings), 1) if ratings else 0,
        "answered": answered,
        "response_rate": round(answered * 100 / count) if count else 0,
        "photos": sum(review.photo_count or 0 for review in reviews),
        "negative": sum(1 for review in reviews if review.rating is not None and review.rating <= 2),
    }


def _report_analysis(seo, stats, funnel, photos):
    pillars = []
    for name in ("Relevancia", "Prominencia", "Actividad y confianza"):
        checks = [item for item in seo["checks"] if item["pillar"] == name]
        earned = sum(item["points"] for item in checks)
        possible = sum(item["weight"] for item in checks) or 1
        ratio = earned / possible
        diagnosis = (
            "Base sólida; mantener y documentar." if ratio >= 0.8
            else "Zona de mejora con impacto directo en el ranking." if ratio >= 0.4
            else "Prioridad crítica: requiere intervención inmediata."
        )
        pillars.append({
            "label": name,
            "score": earned,
            "max": possible,
            "percent": round(ratio * 100),
            "diagnosis": diagnosis,
        })

    priorities = []
    for item in seo["checks"]:
        ratio = item["points"] / item["weight"] if item["weight"] else 0
        if ratio >= 0.8:
            continue
        priorities.append({
            "priority": "P1" if ratio < 0.4 else "P2",
            "finding": f"{item['label']} · {item['detail']}",
            "action": item["tip"],
            "impact": "ALTO" if item["weight"] >= 10 else "MEDIO",
            "effort": "BAJO" if item["label"] in (
                "1. Categoría principal", "2. Categorías secundarias", "4. Atributos del negocio"
            ) else "MEDIO",
        })
    if funnel["pending"]:
        priorities.insert(0, {
            "priority": "P1",
            "finding": f"{funnel['pending']} reseñas sin respuesta de {funnel['received']} analizadas.",
            "action": "Responde hoy las pendientes, empezando por 1-2★. Activa avisos de Google para no volver a dejar ninguna sin contestar.",
            "impact": "ALTO",
            "effort": "BAJO",
        })
    if funnel["negative_pending"]:
        priorities.insert(1, {
            "priority": "P1",
            "finding": f"{funnel['negative_pending']} reseñas negativas siguen sin respuesta.",
            "action": "Responde con empatía, solución concreta y una invitación a contactar por privado.",
            "impact": "ALTO",
            "effort": "BAJO",
        })

    plan = {
        "30": "Responder reseñas pendientes y negativas; corregir categoría principal; completar descripción local con servicio y ciudad; subir 4 fotos reales.",
        "60": "Añadir 3-5 categorías secundarias y 5 atributos; solicitar 4 reseñas nuevas mencionando servicio y zona; publicar 2 novedades semanales.",
        "90": "Consolidar 4.3★ o más con al menos 10 reseñas nuevas; comparar el informe mensual anterior y ajustar el plan según la evolución.",
    }
    return pillars, priorities[:6], plan


def build_report_payload(client, kind, year=None, month=None):
    today = timezone.localdate()
    all_reviews = list(client.reviews.all())
    photos_all = photo_stats(all_reviews)
    funnel_all = funnel_series(all_reviews)
    recent = sum(1 for review in all_reviews if review.date and review.date >= today - timedelta(days=30))
    seo = seo_checks(client, all_reviews, photos_all, funnel_all, recent)
    cutoff = lambda review: not review.date or review.date <= today

    if kind == "anual":
        year = min(year or today.year, today.year)
        if year == today.year:
            last_day = calendar.monthrange(today.year, today.month)[1]
            last_complete_month = today.month if today.day == last_day else today.month - 1
        else:
            last_complete_month = 12
        reviews = [
            review for review in all_reviews
            if review.date and review.date.year == year
            and review.date.month <= last_complete_month
            and cutoff(review)
        ]
        previous = [
            review for review in all_reviews
            if review.date and review.date.year == year - 1
        ]
        period_label = f"INFORME ANUAL · {year}"
        if year == today.year and 0 < last_complete_month < 12:
            period_label += f" · {MONTHS[1].upper()}-{MONTHS[last_complete_month].upper()}"
        comparison_label = f"frente a {year - 1}"
    elif kind == "mensual":
        year = min(year or today.year, today.year)
        month = month or today.month
        if year == today.year:
            month = min(month, today.month)
        reviews = [
            review for review in all_reviews
            if review.date and review.date.year == year and review.date.month == month
            and cutoff(review)
        ]
        previous_year, previous_month = (year - 1, 12) if month == 1 else (year, month - 1)
        previous = [
            review for review in all_reviews
            if review.date and review.date.year == previous_year and review.date.month == previous_month
        ]
        period_label = f"INFORME MENSUAL · {MONTHS[month].upper()} {year}"
        comparison_label = f"frente a {MONTHS[previous_month]} {previous_year}"
    else:
        reviews = [review for review in all_reviews if cutoff(review)]
        previous = []
        period_label = "INFORME GENERAL · HISTÓRICO COMPLETO"
        comparison_label = "frente a la cartera"

    stats = _period_stats(reviews)
    period_photos = photo_stats(reviews)
    quality_rows = monthly_series(reviews)
    if kind == "general":
        portfolio = Client.objects.exclude(pk=client.pk).aggregate(avg=Avg("rating"))["avg"]
        if portfolio is not None:
            delta = (client.rating or 0) - portfolio
            comparison = (
                f"Tu valoración media está {abs(delta):.2f}★ "
                f"{'por encima' if delta >= 0 else 'por debajo'} de la media de la cartera ({portfolio:.2f}★)."
            )
        else:
            comparison = "Aún no hay otra ficha en la cartera para comparar."
    else:
        previous_stats = _period_stats(previous)
        comparison = (
            f"{stats['count'] - previous_stats['count']:+d} reseñas "
            f"y {stats['avg'] - previous_stats['avg']:+.1f}★ {comparison_label}."
        )

    counts = {star: sum(1 for review in reviews if review.rating == star) for star in range(5, 0, -1)}
    distribution = [
        {
            "label": f"{star}★",
            "value": count,
            "detail": f"{round(count * 100 / stats['count']) if stats['count'] else 0}% del total",
        }
        for star, count in counts.items()
    ]

    if kind == "mensual":
        by_day = {}
        for review in reviews:
            if review.date:
                by_day[review.date.day] = by_day.get(review.date.day, 0) + 1
        last_day = calendar.monthrange(year, month)[1]
        if year == today.year and month == today.month:
            last_day = today.day
        evolution = [
            {"label": f"{day:02d}/{month:02d}", "value": by_day.get(day, 0), "detail": ""}
            for day in range(1, last_day + 1)
        ]
        evolution_title = f"Ritmo diario · {MONTHS[month]} {year}"
    else:
        monthly_rows = monthly_series(reviews)
        if kind == "general":
            monthly_rows = monthly_rows[-12:]
        evolution = [
            {
                "label": row["label"],
                "value": row["count"],
                "detail": f"{row['avg']}★ · {row['response_rate']}% resp.",
            }
            for row in monthly_rows
        ]
        evolution_title = "Evolución mensual de reseñas"

    radar = radar_series(client, all_reviews, list(Review.objects.all()))
    sentiment = sentiment_split(reviews)
    funnel_payload = funnel_series(reviews)
    pillars, priorities, plan = _report_analysis(seo, stats, funnel_payload, photos_all)
    actions = [
        f"{item['priority']} · {item['finding']}: {item['action']}"
        for item in priorities[:4]
    ]

    analytics = {
        "satisfaction": round(stats["avg"] * 20),
        "response_rate": stats["response_rate"],
        "recent": recent,
    }
    keyword_general = _keyword_stats(client, reviews)
    sentiment_general = {row["key"]: row for row in sentiment_split(reviews)}
    positive = sentiment_general.get("positive", {})
    dated_reviews = [row.date for row in reviews if row.date]
    latest_review = max(dated_reviews, default=None)
    days_since_review = (today - latest_review).days if latest_review else None
    active_days_value = len(set(dated_reviews))
    photos_per_review = (
        round(period_photos["total"] / stats["count"], 2) if stats["count"] else 0
    )
    gallery_value = client.photo_total or 0
    negative_rate = (
        round(stats["negative"] * 100 / stats["count"]) if stats["count"] else 0
    )
    seo_state_label = {
        "good": "bueno", "ok": "aceptable", "critical": "crítico",
    }.get(seo["state"], seo["state"])
    ficha_pending = sum(1 for ok in (
        bool((client.description or "").strip()) and len(client.description) >= 200,
        len(client.attributes or []) >= 5,
        3 <= len([item for item in (client.categories or [])[1:] if item]) <= 9,
        bool(client.phone),
        bool(client.website_url),
        bool(client.last_post_date),
        gallery_value >= 30,
    ) if not ok)
    recent_foot = (
        "objetivo 2-4 · ritmo correcto" if 2 <= recent <= 8
        else "ritmo atípico · revisar calidad" if recent > 8
        else "objetivo 2-4 · subir ritmo"
    )

    detailed_kpis = [
        {
            "label": "VALORACIÓN MEDIA",
            "value": f"{stats['avg']:.1f}★",
            "foot": "objetivo ≥ 4,3★",
            "tone": "green" if stats["avg"] >= 4.3 else "yellow" if stats["avg"] >= 4 else "red",
        },
        {
            "label": "RESEÑAS NUEVAS · 30 DÍAS",
            "value": recent,
            "foot": recent_foot,
            "tone": "green" if 2 <= recent <= 8 else "yellow" if recent else "red",
        },
        {
            "label": "TASA DE RESPUESTA",
            "value": f"{stats['response_rate']}%",
            "foot": f"{stats['answered']}/{stats['count']} respondidas · meta ≥ 80%",
            "tone": "green" if stats["response_rate"] >= 80 else "yellow" if stats["response_rate"] >= 40 else "red",
        },
        {
            "label": "1-2★ SIN RESPONDER",
            "value": funnel_payload["negative_pending"],
            "foot": f"de {funnel_payload['negative']} negativas · meta 0",
            "tone": "green" if funnel_payload["negative_pending"] == 0 else "yellow" if funnel_payload["negative_pending"] <= 3 else "red",
        },
        {
            "label": "FOTOS EN LA FICHA",
            "value": gallery_value,
            "foot": "meta ≥ 30 · 1 nueva/mes",
            "tone": "green" if gallery_value >= 30 else "yellow" if gallery_value else "red",
        },
        {
            "label": "SCORE SEO LOCAL",
            "value": seo["score"],
            "foot": f"estado {seo_state_label} · meta ≥ 75",
            "tone": "green" if seo["score"] >= 75 else "yellow" if seo["score"] >= 50 else "red",
        },
        {
            "label": "% VALORACIONES POSITIVAS",
            "value": f"{positive.get('percent', 0)}%",
            "foot": f"{positive.get('count', 0)} de {stats['count']} · objetivo ≥ 85%",
            "tone": "green" if positive.get("percent", 0) >= 85 else "yellow" if positive.get("percent", 0) >= 75 else "red",
        },
        {
            "label": "% RESEÑAS 1-2★",
            "value": f"{negative_rate}%",
            "foot": f"{stats['negative']} de {stats['count']} · objetivo ≤ 5%",
            "tone": "green" if negative_rate <= 5 else "yellow" if negative_rate <= 10 else "red",
        },
        {
            "label": "DÍAS DESDE ÚLTIMA RESEÑA",
            "value": days_since_review if days_since_review is not None else "—",
            "foot": (
                f"última: {latest_review.strftime('%d/%m/%Y')} · objetivo ≤ 3 días"
                if latest_review else "sin reseñas con fecha"
            ),
            "tone": "green" if days_since_review is not None and days_since_review <= 3 else "yellow" if days_since_review is not None and days_since_review <= 7 else "red",
        },
        {
            "label": "DÍAS ACTIVOS · 30 DÍAS",
            "value": active_days_value,
            "foot": "de 30 días · objetivo ≥ 10",
            "tone": "green" if active_days_value >= 10 else "yellow" if active_days_value >= 5 else "red",
        },
        {
            "label": "RESEÑAS CON FOTO",
            "value": f"{period_photos['rate']}%",
            "foot": f"{period_photos['reviews']} de {stats['count']} · meta ≥ 30%",
            "tone": "green" if period_photos["rate"] >= 30 else "yellow" if period_photos["rate"] >= 15 else "red",
        },
        {
            "label": "FOTOS POR RESEÑA",
            "value": photos_per_review,
            "foot": f"{period_photos['total']} fotos en reseñas · objetivo ≥ 1",
            "tone": "green" if photos_per_review >= 1 else "yellow" if photos_per_review >= 0.5 else "red",
        },
        {
            "label": "KEYWORDS LOCALES EN 5★",
            "value": f"{keyword_general['rate']}%",
            "foot": f"{keyword_general['matched']} de {keyword_general['total']} reseñas 5★ · meta 30%",
            "tone": "green" if keyword_general["rate"] >= 30 else "yellow" if keyword_general["rate"] >= 10 else "red",
        },
    ]
    for index, kpi in enumerate(detailed_kpis, start=1):
        kpi["glyph"] = f"{index:02d}"
        kpi["purpose"] = _kpi_purpose(kpi["label"])

    verdict = _verdict(
        detailed_kpis, seo, funnel_payload["negative_pending"], ficha_pending,
        kind.upper(),
    )
    final_summary = _final_summary(
        analytics, seo, period_photos, funnel_payload, ficha_pending,
        gallery_value, keyword_general, verdict,
    )

    ordered = sorted([review for review in reviews if review.date], key=lambda review: review.date, reverse=True)
    recent_reviews = [
        {
            "date": review.date.strftime("%d/%m/%Y"),
            "author": review.author,
            "rating": review.rating if review.rating is not None else "-",
            "text": review.text,
            "response": review.owner_response,
        }
        for review in ordered[:6]
    ]
    low_reviews = sorted(
        [
            review for review in reviews
            if review.rating is not None and review.rating <= 2
            and (review.text or "").strip()
        ],
        key=lambda review: (
            -(review.date.toordinal() if review.date else 0),
            review.rating,
        ),
    )
    bad_reviews = [
        {
            "date": review.date.strftime("%d/%m/%Y") if review.date else "-",
            "author": review.author,
            "rating": review.rating,
            "text": (review.text or "").strip() or "Sin texto disponible",
            "response": review.owner_response,
        }
        for review in low_reviews[:6]
    ]

    rating_tone = "good" if stats["avg"] >= 4.3 else "warn" if stats["avg"] >= 4 else "bad"
    response_tone = "good" if stats["response_rate"] >= 80 else "warn" if stats["response_rate"] >= 40 else "bad"
    kpis = [
        {"label": "RESEÑAS ANALIZADAS", "value": stats["count"], "tone": "info"},
        {"label": "VALORACIÓN MEDIA", "value": f"{stats['avg']:.1f}★", "tone": rating_tone},
        {"label": "RESPUESTAS", "value": f"{stats['response_rate']}%", "tone": response_tone},
        {"label": "FOTOS EN RESEÑAS", "value": stats["photos"], "tone": "info"},
    ]
    summary = (
        f"Se analizaron {stats['count']} reseñas con una valoración media de {stats['avg']:.1f}★. "
        f"El {stats['response_rate']}% recibió respuesta del establecimiento y {stats['negative']} "
        f"son valoraciones de 1-2★. {comparison}"
    )
    highlights = [
        comparison,
        f"Objetivo de reputación: {'objetivo cumplido' if stats['avg'] >= 4.3 else 'trabajar hasta 4.3★ o más'}.",
        f"Respuestas pendientes en el periodo: {stats['count'] - stats['answered']}.",
        f"Actividad reciente: {recent} reseñas nuevas en los últimos 30 días · {client.photo_total} fotos en la ficha.",
        f"Ficha analizada: {client.resolved_url or client.source_url}",
    ]
    strongest = max(pillars, key=lambda item: item["percent"])
    weakest = min(pillars, key=lambda item: item["percent"])
    best_month = max(quality_rows, key=lambda row: row["count"]) if quality_rows else None
    weak_month = min(quality_rows, key=lambda row: row["avg"]) if quality_rows else None
    pending = funnel_payload["pending"]
    pending_percent = round(pending * 100 / stats["count"]) if stats["count"] else 0
    rating_gap = max(0, 4.3 - stats["avg"])

    highs = [
        {
            "label": "NOTA MEDIA",
            "value": f"{stats['avg']:.1f}★",
            "detail": "Objetivo 4.3★ cumplido." if not rating_gap else f"Faltan {rating_gap:.1f}★ para el objetivo.",
        },
        {
            "label": "VOLUMEN ANALIZADO",
            "value": stats["count"],
            "detail": f"{recent} reseñas nuevas en los últimos 30 días.",
        },
        {
            "label": "MES MÁS FUERTE",
            "value": best_month["label"] if best_month else "—",
            "detail": f"{best_month['count']} reseñas · {best_month['avg']}★" if best_month else "Sin datos suficientes.",
        },
        {
            "label": "RESEÑAS CON FOTO",
            "value": f"{period_photos['rate']}%",
            "detail": f"{period_photos['reviews']} de {stats['count']} incluyen imagen.",
        },
    ]
    lows = [
        {
            "label": "SIN RESPONDER",
            "value": pending,
            "detail": f"{pending_percent}% del periodo · frena la confianza y el ranking.",
        },
        {
            "label": "1-2★ SIN RESPONDER",
            "value": funnel_payload["negative_pending"],
            "detail": "Prioridad 1: responder con empatía y solución concreta.",
        },
        {
            "label": "PILAR MÁS DÉBIL",
            "value": weakest["label"],
            "detail": f"{weakest['percent']}% · {weakest['diagnosis']}",
        },
        {
            "label": "MES MÁS BAJO",
            "value": weak_month["label"] if weak_month else "—",
            "detail": f"{weak_month['avg']}★ · revisar causa y respuesta." if weak_month else "Sin datos suficientes.",
        },
    ]
    positioning = [
        {
            "step": "01",
            "title": "Convertir las altas en prueba social",
            "detail": (
                f"Destaca el mes {best_month['label'] if best_month else 'más fuerte'} y pide reseñas nuevas "
                "que mencionen servicio y zona. Objetivo: 4 reseñas cualificadas por mes."
            ),
        },
        {
            "step": "02",
            "title": "Cerrar las bajas que frenan el ranking",
            "detail": (
                f"Responde {pending} reseñas pendientes, empezando por las {funnel_payload['negative_pending']} "
                "negativas. Tasa objetivo de respuesta: 90%."
            ),
        },
        {
            "step": "03",
            "title": "Posicionar la ficha",
            "detail": (
                f"Refuerza {weakest['label']} ({weakest['percent']}%): "
                f"{priorities[0]['action'] if priorities else 'completar ficha y atributos'}"
            ),
        },
    ]
    analysis = (
        f"ALTAS. La nota media es {stats['avg']:.1f}★ con {stats['count']} reseñas analizadas; "
        f"el mes {best_month['label'] if best_month else 'más fuerte'} marca el mejor volumen y "
        f"{period_photos['rate']}% de las reseñas aporta foto. "
        f"BAJAS. Quedan {pending} reseñas sin responder ({pending_percent}%), "
        f"{funnel_payload['negative_pending']} de 1-2★, y {weakest['label']} es el pilar más débil con "
        f"{weakest['percent']}%. "
        f"CÓMO POSICIONARSE. 01 convertir las altas en prueba social; 02 cerrar las bajas con respuesta en 24 h; "
        f"03 reforzar {weakest['label']} y repetir este informe cada mes para medir el avance."
    )
    quality_peak = max([1, *(row["count"] for row in quality_rows)])
    monthly_quality = [
        {
            "label": row["label"],
            "reviews": row["count"],
            "avg": row["avg"],
            "heat": round(row["count"] * 100 / quality_peak),
        }
        for row in quality_rows[-12:]
    ]
    future = {
        "headline": (
            f"{client.name} ya tiene una base sólida para crecer en Google Maps."
            if stats["avg"] >= 4.3
            else f"{client.name} tiene margen claro para subir de posición."
        ),
        "focus": priorities[0]["action"] if priorities else "Completar la ficha y responder todas las reseñas.",
        "goal_30": (
            f"Alcanzar 90% de respuesta, subir la nota a {min(5, stats['avg'] + 0.2):.1f}★ "
            f"y dejar a cero las negativas sin contestar."
        ),
        "goal_90": (
            f"Consolidar {min(5, max(4.3, stats['avg'] + 0.3)):.1f}★ con al menos "
            f"{stats['count'] + 10} reseñas analizadas y 30 fotos en la ficha."
        ),
        "cta": getattr(settings, "BRAND_CTA", "Solicita tu plan mensual de posicionamiento"),
    }

    brand_name = getattr(settings, "BRAND_NAME", "SistGoy Seo Maps")
    cover_letter = {
        "title": "CARTA DE PRESENTACIÓN",
        "greeting": f"Estimado equipo de {client.name}:",
        "paragraphs": [
            f"En {brand_name} hemos preparado este informe para ayudar a {client.name} a entender y mejorar su presencia en Google Maps. "
            "Nuestro servicio convierte los datos de la ficha, las reseñas y la actividad reciente en decisiones claras de posicionamiento local.",
            f"En el periodo analizado encontramos {stats['count']} reseñas, una valoración media de {stats['avg']:.1f}★, "
            f"un {stats['response_rate']}% de respuesta y una puntuación SEO de {seo['score']}/100. "
            "Este documento explica las altas, las bajas y el plan concreto para avanzar.",
        ],
        "services": [
            "Auditoría de ficha: categoría principal, categorías secundarias, atributos, descripción, fotos y coherencia de zona.",
            "Reputación: clasificación de reseñas, detección de valoraciones 1-2★, control de respuestas pendientes y tono de comunicación.",
            "Posicionamiento: comparativa con la cartera, prioridades por impacto y plan de ejecución a 30, 60 y 90 días.",
            "Seguimiento mensual: evolución de reseñas, valoración, fotos y score SEO para medir si cada acción funciona.",
        ],
        "prices": [
            {
                "plan": "INFORME PUNTUAL",
                "price": getattr(settings, "BRAND_PRICE_ONETIME", 39),
                "detail": "PDF detallado + prioridades. Sin seguimiento.",
            },
            {
                "plan": "SEGUIMIENTO MENSUAL",
                "price": getattr(settings, "BRAND_PRICE_MONTHLY", 99),
                "detail": "Informe cada mes + plan de 30 días + revisión de prioridades.",
            },
            {
                "plan": "PLAN GROWTH",
                "price": getattr(settings, "BRAND_PRICE_GROWTH", 179),
                "detail": "Todo lo anterior + gestión de ficha, reseñas y fotos.",
            },
        ],
        "price_note": getattr(settings, "BRAND_PRICE_NOTE", "Primera revisión sin coste · Sin permanencia"),
        "closing": (
            f"El objetivo de {brand_name} es que cada informe se convierta en una hoja de ruta aplicable. "
            "Si deseas que revisemos juntos las prioridades o que preparemos el siguiente plan de acción, escríbeme por WhatsApp o correo electrónico."
        ),
        "signature": brand_name,
    }

    return {
        "kind": kind,
        "period_label": period_label,
        "generated": today.strftime("%d/%m/%Y"),
        "client": {
            "name": client.name,
            "category": client.category or "Sin categoría",
            "zone": normalize_zone(client.zone),
            "country": client.country or "Sin país",
        },
        "brand": {
            "name": getattr(settings, "BRAND_NAME", "SistGoy Seo Maps"),
            "tagline": getattr(settings, "BRAND_TAGLINE", "Consultoría de posicionamiento local"),
            "cta": getattr(settings, "BRAND_CTA", "Solicita tu plan mensual de posicionamiento"),
            "whatsapp": settings.BRAND_WHATSAPP,
            "whatsapp_message": getattr(settings, "BRAND_WHATSAPPS_MESSAGE", ""),
            "whatsapp_url": (
                f"https://wa.me/{settings.BRAND_WHATSAPP.lstrip('+')}"
                f"?text={quote(getattr(settings, 'BRAND_WHATSAPPS_MESSAGE', ''))}"
            ),
            "email": settings.BRAND_EMAIL,
            "price_onetime": getattr(settings, "BRAND_PRICE_ONETIME", 39),
            "price_monthly": getattr(settings, "BRAND_PRICE_MONTHLY", 99),
            "price_growth": getattr(settings, "BRAND_PRICE_GROWTH", 179),
            "price_note": getattr(settings, "BRAND_PRICE_NOTE", "Primera revisión sin coste · Sin permanencia"),
        },
        "kpis": kpis,
        "kpi_table": detailed_kpis,
        "verdict": verdict,
        "final_summary": final_summary,
        "analysis_charts": _analysis_charts(client, reviews, today, include_current=kind != "anual"),
        "word_topics": _word_topics(reviews),
        "seo_radar_5": _seo_radar(seo),
        "photos": {
            "main_url": client.main_photo_url or "",
            "gallery": gallery_value,
            "reviews": period_photos["reviews"],
            "total": period_photos["total"],
            "rate": period_photos["rate"],
        },
        "summary": summary,
        "cover_letter": cover_letter,
        "analysis": analysis,
        "highlights": highlights,
        "highs": highs,
        "lows": lows,
        "positioning": positioning,
        "monthly_quality": monthly_quality,
        "future": future,
        "distribution": distribution,
        "evolution_title": evolution_title,
        "evolution": evolution,
        "radar": radar,
        "sentiment": sentiment,
        "funnel": funnel_payload,
        "seo": seo,
        "pillars": pillars,
        "priorities": priorities,
        "plan": plan,
        "actions": actions,
        "reviews": recent_reviews,
        "bad_reviews": bad_reviews,
    }


def report_pdf(request, pk, kind):
    if kind not in REPORT_KINDS:
        raise Http404("Tipo de informe no disponible.")
    client = get_object_or_404(Client, pk=pk)
    today = timezone.localdate()
    year = _safe_int(request.GET.get("anio"), today.year)
    month = _safe_int(request.GET.get("mes"), today.month)
    month_value = request.GET.get("mes", "")
    if "-" in month_value:
        parts = month_value.split("-")
        year = _safe_int(parts[0], year)
        month = _safe_int(parts[1], month)
    if not 1 <= month <= 12:
        month = today.month

    payload = build_report_payload(client, kind, year, month)
    response = HttpResponse(build_pdf_report(payload), content_type="application/pdf")
    filename = f"informe_{kind}_{slugify(client.name) or 'cliente'}.pdf"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def report_router(request, pk):
    """Filtro visible del dashboard: elige general, anual o mensual."""
    get_object_or_404(Client, pk=pk)
    today = timezone.localdate()
    kind = request.GET.get("reporte", "general")
    if kind not in REPORT_KINDS:
        kind = "general"
    year = _safe_int(request.GET.get("anio"), today.year)
    year = min(year, today.year)
    month = _safe_int(request.GET.get("mes"), today.month)
    month_value = request.GET.get("mes", "")
    if "-" in month_value:
        parts = month_value.split("-")
        year = min(_safe_int(parts[0], year), today.year)
        month = _safe_int(parts[1], month)
    if not 1 <= month <= 12:
        month = today.month
    if year == today.year:
        month = min(month, today.month)

    params = {}
    if kind != "general":
        params["anio"] = year
    if kind == "mensual":
        params["mes"] = month
    url = reverse("report_pdf", args=[pk, kind])
    if params:
        url = f"{url}?{urlencode(params)}"
    return redirect(url)


def build_email_copy(client):
    """Correo listo para pegar, con los datos reales de una ficha y firma solo de empresa."""
    payload = build_report_payload(client, "general")
    today = timezone.localdate()
    reviews = [
        row for row in client.reviews.all()
        if row.date and row.date <= today
    ]
    stats = _period_stats(reviews)
    brand = payload["brand"]
    funnel = payload["funnel"]
    zone = normalize_zone(client.zone) or "tu zona"
    gallery = payload["photos"]["gallery"]
    score = payload["seo"]["score"]
    message = (
        f"Hola, vengo del correo de {brand['name']}. Quiero la primera revisión "
        "sin coste y que me enviéis el informe y los precios del seguimiento mensual."
    )
    whatsapp_url = (
        f"https://wa.me/{brand['whatsapp'].lstrip('+')}?text={quote(message)}"
    )
    digits = re.sub(r"\D", "", brand["whatsapp"])
    whatsapp_display = (
        f"+{digits[:2]} {digits[2:5]} {digits[5:7]} {digits[7:9]} {digits[9:]}"
        if len(digits) >= 9 else brand["whatsapp"]
    )
    return "\n".join([
        f"CORREO LISTO PARA PEGAR · {client.name}",
        f"Generado el {today.strftime('%d/%m/%Y')} · {brand['name']}",
        "",
        f"ASUNTO: Propuesta para mejorar el posicionamiento de {client.name} en Google Maps",
        "",
        f"Estimado equipo de {client.name}:",
        "",
        f"Somos {brand['name']}. Hemos revisado su ficha de Google Maps "
        f"(datos a {today.strftime('%d/%m/%Y')}) y queremos compartir tres conclusiones rápidas:",
        "",
        f"- Cuentan con {stats['count']} reseñas y una valoración media de {stats['avg']:.1f}★.",
        f"- Solo el {funnel['rate']}% de las reseñas tiene respuesta del establecimiento "
        f"y hay {funnel['negative_pending']} valoraciones de 1-2★ todavía sin contestar.",
        f"- La ficha tiene {gallery} fotos y nuestro score SEO local es {score}/100, "
        "cuando el objetivo recomendado es 75 o más.",
        "",
        "En resumen: no les falta reputación, les falta convertirla en confianza visible "
        f"y en posicionamiento en {zone}. Al responder esas críticas, completar la ficha "
        "y pedir reseñas que nombren el servicio y la zona, es posible subir el score "
        "y aparecer más arriba en las búsquedas locales.",
        "",
        "Lo que proponemos:",
        "",
        "1. Un informe PDF detallado con sus KPIs, fotos, gráficos y prioridades claras.",
        "2. Un plan de 30 días: respuesta a reseñas, fotos, palabras clave locales y ficha optimizada.",
        "3. Un seguimiento mensual para medir si cada acción está funcionando.",
        "",
        "La primera revisión es sin coste y sin permanencia. Escríbanos por WhatsApp "
        "y les enviamos el informe y los precios del seguimiento mensual:",
        "",
        whatsapp_url,
        "",
        f"También pueden escribir a {brand['email']}.",
        "",
        "Atentamente,",
        brand["name"],
        f"WhatsApp: {whatsapp_display}",
        f"Correo: {brand['email']}",
    ])


def client_email_txt(request, pk):
    """Descarga del correo personalizado para cada cliente, en formato TXT."""
    client = get_object_or_404(Client, pk=pk)
    response = HttpResponse(build_email_copy(client), content_type="text/plain; charset=utf-8")
    filename = f"correo_{slugify(client.name) or 'cliente'}.txt"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
