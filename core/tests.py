from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import maps, services
from .models import Client, Review
from .services import infer_category, ingest, scrape_lock
from . import website
from .views import (
    MONTHS,
    _auto_publish,
    _client_site_folder,
    _publish_notice,
    _save_client_site,
    _verdict,
    build_report_payload,
    daily_series,
    funnel_series,
    monthly_series,
    photo_stats,
    photo_review_breakdown,
    radar_series,
    ranked_clients,
    seo_checks,
)

# Los tests usan su propio lock para no chocar con un runserver local.
_LOCK_TMP = TemporaryDirectory()
services.LOCK_PATH = Path(_LOCK_TMP.name) / "scrape.lock"


SAMPLE_PLACE = {
    "source_url": "https://www.google.com/maps/place/BURGER+NUKENZI?hl=es",
    "resolved_url": "https://www.google.com/maps/place/BURGER+NUKENZI?hl=es",
    "place_id": "ChIJPrueba001",
    "name": "BURGER NUKENZI",
    "address": "Avinguda de Jacquard, 35, 08222 Terrassa, Barcelona",
    "country": "España",
    "category": "Hamburguesería",
    "zone": "Terrassa",
    "hours": "lunes, De 12:00 a 23:00",
    "phone": "932 45 17 77",
    "rating": 4.5,
    "review_total": 128,
    "rating_counts": {"5": 80, "4": 28, "3": 10, "2": 6, "1": 4},
    "reviews": [
        {
            "review_id": "r1",
            "author": "Ana",
            "rating": 5,
            "date": date(2026, 10, 5),
            "text": "La comida estaba excelente",
            "owner_response": "Gracias",
            "date_text": "hace 2 semanas",
            "helpful_count": 3,
            "review_url": "https://www.google.com/maps/review/1",
        },
        {
            "review_id": "r2",
            "author": "Luis",
            "rating": 2,
            "date": date(2026, 9, 12),
            "text": "Mucho retraso en el pedido",
            "owner_response": "",
        },
    ],
}


class DashboardTests(TestCase):
    def make_client(self):
        return Client.objects.create(
            source_url=SAMPLE_PLACE["source_url"],
            place_id=SAMPLE_PLACE["place_id"],
            name=SAMPLE_PLACE["name"],
            address=SAMPLE_PLACE["address"],
            country=SAMPLE_PLACE["country"],
            category=SAMPLE_PLACE["category"],
            zone=SAMPLE_PLACE["zone"],
            hours=SAMPLE_PLACE["hours"],
            phone=SAMPLE_PLACE["phone"],
            rating=SAMPLE_PLACE["rating"],
            review_total=SAMPLE_PLACE["review_total"],
            rating_counts=SAMPLE_PLACE["rating_counts"],
        )

    def test_search_page_renders_url_input(self):
        response = self.client.get(reverse("search"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "URL DEL CLIENTE")
        self.assertContains(response, "https://maps.app.goo.gl/e1KVQW9WXdg58e3bA")

    def test_ingest_saves_basic_data_and_reviews(self):
        with patch("core.services.maps.scrape_place", return_value=SAMPLE_PLACE), \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value):
            client = ingest("https://www.google.com/maps/place/BURGER+NUKENZI")
        self.assertEqual(client.name, "BURGER NUKENZI")
        self.assertEqual(client.zone, "Terrassa")
        self.assertEqual(client.address, SAMPLE_PLACE["address"])
        self.assertEqual(client.category, "Hamburguesería")
        self.assertEqual(client.country, "España")
        self.assertEqual(client.raw_data["name"], "BURGER NUKENZI")
        self.assertEqual(client.raw_data["reviews"][0]["date"], "2026-10-05")
        self.assertEqual(client.reviews.count(), 2)
        review = client.reviews.get(review_id="r1")
        self.assertEqual(review.date_text, "hace 2 semanas")
        self.assertEqual(review.helpful_count, 3)
        self.assertEqual(review.review_url, "https://www.google.com/maps/review/1")
        self.assertIsNotNone(review.scraped_at)

    def test_dashboard_shows_basic_data(self):
        client = self.make_client()
        for row in SAMPLE_PLACE["reviews"]:
            Review.objects.create(client=client, **row)
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertContains(response, "Avinguda de Jacquard")
        self.assertContains(response, "FOTO PRINCIPAL")
        self.assertContains(response, "DIRECCIÓN")
        self.assertContains(response, "CATEGORÍA")
        self.assertContains(response, "128 reseñas")
        self.assertNotContains(response, "PAÍS")
        self.assertNotContains(response, "ZONA")
        self.assertNotContains(response, "CATEGORÍAS")
        self.assertNotContains(response, "BUSCADOR DE RESEÑAS DE CLIENTES")

    def test_dashboard_shows_only_general_data(self):
        client = self.make_client()
        for row in SAMPLE_PLACE["reviews"]:
            Review.objects.create(client=client, **row)
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertContains(response, "HORARIO")
        self.assertContains(response, "TELÉFONO")
        self.assertContains(response, "SITIO WEB")
        self.assertContains(response, "DESCRIPCIÓN")
        self.assertContains(response, "ATRIBUTOS")
        self.assertContains(response, "SistGoy Seo Maps")
        for label in (
            "ANÁLISIS AVANZADO", "SEO LOCAL EN 3D", "CONTROL DIARIO DE RESEÑAS",
            "RESEÑAS VS RESPONDIDAS POR MES", "RESEÑAS · VALORACIÓN · FOTOS POR MES",
            "BENCHMARK VS CARTERA", "INFORME GENERAL", "ARRASTRA LOS GRÁFICOS",
        ):
            self.assertNotContains(response, label)
        analytics = response.context["analytics"]
        self.assertEqual(analytics["satisfaction"], 90)
        self.assertEqual(analytics["response_rate"], 50)
        self.assertEqual(analytics["negative"], 1)
        self.assertEqual(analytics["negative_response_rate"], 0)
        self.assertEqual([row["percent"] for row in analytics["sentiment"]], [50, 0, 50])
        monthly = response.context["monthly"]
        self.assertEqual([row["label"] for row in monthly], ["SEP 26", "OCT 26"])

    def test_dashboard_compares_with_portfolio(self):
        client = self.make_client()
        Client.objects.create(
            source_url="https://b.test", place_id="p2", name="Otro", rating=4.0,
        )
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertEqual(response.context["analytics"]["portfolio_rating"], 4.0)
        self.assertEqual(response.context["analytics"]["vs_portfolio"], 0.5)

    def test_new_client_redirects_to_dashboard(self):
        client = self.make_client()
        with patch("core.views.ingest", return_value=client):
            response = self.client.post(reverse("search"), {"url": "https://maps.app.goo.gl/e1KVQW9WXdg58e3bA"})
        self.assertRedirects(response, reverse("dashboard", args=[client.pk]))

    def test_saved_clients_are_listed_on_search_page(self):
        client = self.make_client()
        response = self.client.get(reverse("search"))
        self.assertContains(response, "CLIENTES BUSCADOS")
        self.assertContains(response, client.name)
        self.assertContains(response, reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "ACTUALIZAR")
        self.assertContains(response, "PAÍS · España")

    def test_clients_are_sorted_by_country_place_category_and_stars(self):
        Client.objects.create(source_url="https://a.test", place_id="p1", name="Zeta", country="Perú", zone="Lima", category="Bar", rating=3.0)
        Client.objects.create(source_url="https://b.test", place_id="p2", name="Alfa", country="España", zone="Madrid", category="Café", rating=5.0)
        Client.objects.create(source_url="https://c.test", place_id="p3", name="Beta", country="España", zone="Madrid", category="Café", rating=4.0)
        response = self.client.get(reverse("search"))
        names = [item.name for item in response.context["clients"]]
        self.assertEqual(names, ["Alfa", "Beta", "Zeta"])

    def test_refresh_all_uses_save_endpoint(self):
        self.make_client()
        with patch("core.views.ingest") as mocked:
            response = self.client.post(reverse("refresh_all"))
        mocked.assert_called_once()
        self.assertRedirects(response, reverse("search"))

    def test_refresh_only_creates_missing_reviews(self):
        client = self.make_client()
        Review.objects.create(client=client, **SAMPLE_PLACE["reviews"][0])
        new_row = {"review_id": "r3", "author": "Nora", "rating": 4, "date": date(2026, 11, 1), "text": "Nueva"}
        place = {**SAMPLE_PLACE, "reviews": [SAMPLE_PLACE["reviews"][0], new_row]}
        with patch("core.services.maps.scrape_place", return_value=place) as scraped, \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value):
            result = ingest(client.source_url, client=client)
        self.assertEqual(result.pk, client.pk)
        self.assertEqual(scraped.call_args.kwargs["known_review_ids"], {"r1"})
        self.assertEqual(client.reviews.count(), 2)
        self.assertTrue(client.reviews.filter(review_id="r3").exists())

    def test_first_search_saves_everything_and_marks_new_reviews(self):
        with patch("core.services.maps.scrape_place", return_value=SAMPLE_PLACE) as scraped, \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value), \
             patch("core.services.refresh_external_signals") as external:
            client = ingest(SAMPLE_PLACE["source_url"])
        self.assertIsNone(scraped.call_args.kwargs["known_review_ids"])
        self.assertEqual(client.new_reviews_added, 2)
        self.assertEqual(len(client.raw_data["reviews"]), 2)
        external.assert_called_once()

    def test_refresh_only_fetches_new_reviews_and_skips_external_checks(self):
        client = self.make_client()
        Review.objects.create(client=client, **SAMPLE_PLACE["reviews"][0])
        new_row = {"review_id": "r3", "author": "Nora", "rating": 4, "date": date(2026, 11, 1)}
        place = {**SAMPLE_PLACE, "reviews": [SAMPLE_PLACE["reviews"][0], new_row]}
        with patch("core.services.maps.scrape_place", return_value=place) as scraped, \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value), \
             patch("core.services.refresh_external_signals") as external:
            result = ingest(client.source_url, client=client)
        self.assertEqual(scraped.call_args.kwargs["known_review_ids"], {"r1"})
        self.assertTrue(scraped.call_args.kwargs["stop_at_known"])
        self.assertFalse(scraped.call_args.kwargs["full"])
        self.assertEqual(result.new_reviews_added, 1)
        self.assertEqual(client.reviews.count(), 2)
        external.assert_not_called()

    def test_refresh_updates_photo_count_on_existing_review(self):
        client = self.make_client()
        Review.objects.create(client=client, review_id="r1", rating=5, photo_count=0)
        row = {**SAMPLE_PLACE["reviews"][0], "photo_count": 4}
        place = {**SAMPLE_PLACE, "reviews": [row], "photo_updates": {"r1": 4}}
        with patch("core.services.maps.scrape_place", return_value=place), \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value):
            ingest(client.source_url, client=client)
        self.assertEqual(Review.objects.get(client=client, review_id="r1").photo_count, 4)

    def test_refresh_without_new_reviews_keeps_saved_history(self):
        client = self.make_client()
        Review.objects.create(client=client, **SAMPLE_PLACE["reviews"][0])
        client.raw_data = {
            "name": client.name,
            "reviews": [{"review_id": "r0", "date": "2026-08-01", "text": "Antigua"}],
        }
        client.save(update_fields=["raw_data"])
        place = {**SAMPLE_PLACE, "reviews": [SAMPLE_PLACE["reviews"][0]]}
        with patch("core.services.maps.scrape_place", return_value=place), \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value):
            ingest(client.source_url, client=client)
        client.refresh_from_db()
        self.assertEqual({row["review_id"] for row in client.raw_data["reviews"]}, {"r0", "r1"})
        self.assertEqual(client.reviews.count(), 1)
        self.assertEqual(client.review_total, SAMPLE_PLACE["review_total"])

    def test_refresh_view_can_request_full_analysis(self):
        client = self.make_client()
        with patch("core.views.ingest", return_value=client) as mocked:
            response = self.client.post(reverse("refresh", args=[client.pk]), {"full": "1"})
        self.assertTrue(mocked.call_args.kwargs["full"])
        self.assertRedirects(response, reverse("dashboard", args=[client.pk]))

    def test_ingest_full_keeps_scanning_past_known_reviews(self):
        client = self.make_client()
        with patch("core.services.maps.scrape_place", return_value=SAMPLE_PLACE) as scraped, \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value):
            ingest(client.source_url, client=client, full=True)
        self.assertEqual(scraped.call_args.kwargs["stop_at_known"], False)
        self.assertEqual(client.reviews.count(), 2)

    def test_daily_series_counts_reviews_per_day(self):
        today = timezone.localdate()
        reviews = [
            Review(date=today, rating=5, photo_count=2),
            Review(date=today, rating=4),
            Review(date=today - timedelta(days=1), rating=3),
            Review(date=today - timedelta(days=60), rating=5),
            Review(date=None, rating=5),
        ]
        rows = daily_series(reviews)
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[-1]["count"], 2)
        self.assertEqual(rows[-1]["height"], 100)
        self.assertEqual(rows[-2]["count"], 1)
        self.assertTrue(any(row["empty"] for row in rows))
        self.assertEqual(rows[-1]["level"], "up")
        self.assertEqual(rows[0]["level"], "down")
        self.assertEqual(rows[-1]["photos"], 2)
        self.assertTrue(rows[-1]["has_photos"])
        self.assertFalse(rows[-2]["has_photos"])

    def test_dashboard_shows_daily_control_chart(self):
        client = self.make_client()
        Review.objects.create(client=client, date=timezone.localdate(), rating=5, author="Ana")
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertNotContains(response, "CONTROL DIARIO DE RESEÑAS")
        self.assertEqual(response.context["active_days"], 1)
        self.assertEqual(response.context["daily"][-1]["count"], 1)

    def test_daily_control_marks_days_with_photos_in_blue(self):
        client = self.make_client()
        Review.objects.create(
            client=client, review_id="r1", date=timezone.localdate(),
            rating=5, photo_count=3, author="Ana",
        )
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FOTO PRINCIPAL")
        self.assertNotContains(response, "volume-photo-bar")
        self.assertTrue(response.context["daily"][-1]["has_photos"])

    def test_monthly_series_compares_reviews_with_responses(self):
        today = timezone.localdate()
        reviews = [
            Review(date=today, rating=5, owner_response="Gracias"),
            Review(date=today, rating=1, owner_response=""),
            Review(date=today, rating=4, owner_response=""),
        ]
        rows = monthly_series(reviews)
        self.assertEqual(rows[0]["count"], 3)
        self.assertEqual(rows[0]["answered"], 1)
        self.assertEqual(rows[0]["response_rate"], 33)
        self.assertEqual(rows[0]["answered_height"], 33)

    def test_dashboard_shows_monthly_response_comparison(self):
        client = self.make_client()
        Review.objects.create(
            client=client, review_id="r1", date=timezone.localdate(),
            rating=5, owner_response="Gracias",
        )
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertNotContains(response, "RESEÑAS VS RESPONDIDAS POR MES")
        self.assertEqual(response.context["monthly"][0]["response_rate"], 100)

    def test_dashboard_compares_daily_rate_with_portfolio(self):
        client = self.make_client()
        other = Client.objects.create(source_url="https://b.test", place_id="p2", name="Otro")
        today = timezone.localdate()
        for index in range(6):
            Review.objects.create(client=client, review_id=f"c{index}", date=today, rating=5)
        for index in range(3):
            Review.objects.create(client=other, review_id=f"o{index}", date=today, rating=5)
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertAlmostEqual(response.context["daily_average"], 0.2)
        self.assertAlmostEqual(response.context["portfolio_daily"], 0.1)
        self.assertEqual(response.context["daily_status"]["key"], "good")
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertNotContains(response, "PROMEDIO DE LA CARTERA")

    def test_dashboard_flags_low_daily_rate(self):
        client = self.make_client()
        other = Client.objects.create(source_url="https://b.test", place_id="p2", name="Otro")
        Review.objects.create(client=other, date=timezone.localdate(), rating=5)
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertEqual(response.context["daily_status"]["key"], "low")
        self.assertContains(response, "FICHA DEL CLIENTE")
        self.assertNotContains(response, "POR DEBAJO DEL PROMEDIO")

    def test_category_from_body_skips_open_status_and_local_guide(self):
        body = "Entre Tapes Restaurant Grup\nLocal Guide · Reseñas\nAbierto · Cerrado a las 23:00\nCierra pronto · Hoy\nBar de tapas · €€"
        self.assertEqual(maps.category_from_body(body, "Entre Tapes Restaurant Grup"), "Bar de tapas")

    def test_category_from_body_skips_review_counts(self):
        body = "Restaurante Cevicheria Tumbes\n6 reseñas · 4,5\n1 reseña · 5,0\nRestaurante · Perú"
        self.assertEqual(maps.category_from_body(body, "Restaurante Cevicheria Tumbes"), "Restaurante")

    def test_scrape_lock_blocks_concurrent_updates(self):
        with patch("core.services._ingest") as mocked:
            with scrape_lock():
                with self.assertRaises(RuntimeError):
                    ingest("https://www.google.com/maps/place/Prueba")
        mocked.assert_not_called()

    def test_delete_client_removes_client_and_reviews(self):
        client = self.make_client()
        Review.objects.create(client=client, review_id="r1", rating=5)
        response = self.client.post(reverse("delete_client", args=[client.pk]))
        self.assertRedirects(response, reverse("search"))
        self.assertFalse(Client.objects.filter(pk=client.pk).exists())
        self.assertEqual(Review.objects.count(), 0)

    def test_delete_client_requires_post(self):
        client = self.make_client()
        response = self.client.get(reverse("delete_client", args=[client.pk]))
        self.assertRedirects(response, reverse("search"))
        self.assertTrue(Client.objects.filter(pk=client.pk).exists())

    def test_scraper_stops_when_reaching_saved_reviews(self):
        page = MagicMock()
        new = {"review_id": "new1", "author": "Nuevo", "rating_label": "5 estrellas", "text": "Hola"}
        saved = {"review_id": "saved1", "author": "Guardado", "rating_label": "4 estrellas", "text": "Vieja"}
        page.locator.return_value.count.return_value = 0
        with patch("core.maps.extract_review_cards", side_effect=[[new], [new, saved]]) as extracted, \
             patch("core.maps.sort_reviews_newest", return_value=True), \
             patch("core.maps.click_more_reviews", return_value=False), \
             patch("core.maps.scroll_review_feed"):
            rows = maps.collect_reviews(page, known_ids={"saved1"})
        self.assertEqual([row["review_id"] for row in rows], ["new1"])
        self.assertEqual(extracted.call_count, 2)

    def test_same_rating_is_ordered_by_review_count(self):
        shared = {"country": "España", "zone": "Terrassa", "category": "Bar de tapas"}
        many = Client.objects.create(source_url="https://x/many", place_id="many", name="Muchas", rating=4.5, **shared)
        few = Client.objects.create(source_url="https://x/few", place_id="few", name="Pocas", rating=4.5, **shared)
        for index in range(20):
            Review.objects.create(client=many, review_id=f"m{index}", rating=5)
        Review.objects.create(client=few, review_id="f1", rating=5)
        response = self.client.get(reverse("search"))
        self.assertLess(response.content.index(b"Muchas"), response.content.index(b"Pocas"))
        self.assertContains(response, "ALERTA: POCAS RESEÑAS · 1")

    def test_ranked_clients_marks_recommended_and_critical(self):
        good = Client.objects.create(source_url="https://x/good", place_id="good", name="Buena", rating=4.7)
        bad = Client.objects.create(source_url="https://x/bad", place_id="bad", name="Mala", rating=2.1)
        for index in range(12):
            Review.objects.create(client=good, review_id=f"g{index}", rating=5)
        for index in range(12):
            Review.objects.create(client=bad, review_id=f"b{index}", rating=1)
        ranked = {client.name: client for client in ranked_clients()}
        self.assertEqual(ranked["Buena"].rank_status, "RECOMENDADO")
        self.assertEqual(ranked["Mala"].rank_status, "CRÍTICO")

    def test_search_is_grouped_by_country_zone_and_category(self):
        client = self.make_client()
        response = self.client.get(reverse("search"))
        self.assertContains(response, "CLIENTES BUSCADOS · PAÍS / ZONA / CATEGORÍA")
        self.assertContains(response, "PAÍS · España")
        self.assertContains(response, "ZONA / CATEGORÍA ·")

    def test_search_cards_show_seo_score_and_traffic_lights(self):
        self.make_client()
        response = self.client.get(reverse("search"))
        client = response.context["clients"][0]
        self.assertContains(response, f"SEO {client.seo_score}")
        self.assertContains(response, f'place-seo {client.seo_state}')
        self.assertContains(response, 'class="place-traffic"')
        self.assertContains(response, 'class="traffic-lamp ', count=3)
        self.assertEqual([row["glyph"] for row in client.seo_pillars], ["P1", "P2", "P3"])

    def test_zone_from_address_strips_postal_code(self):
        self.assertEqual(maps.zone_from_address("Jr. Lima 123, Ancón 15123, Perú"), "Ancón")

    def test_search_merges_zone_with_and_without_postal_code(self):
        Client.objects.create(source_url="https://a.test", place_id="a1", name="Uno", country="Perú", zone="Ancón", category="Restaurante", rating=4.5)
        Client.objects.create(source_url="https://b.test", place_id="b1", name="Dos", country="Perú", zone="Ancón 15123", category="Restaurante", rating=4.5)
        response = self.client.get(reverse("search"))
        self.assertContains(response, "ZONA / CATEGORÍA · Ancón · Restaurante")
        self.assertNotContains(response, "Ancón 15123")

    def test_search_filters_by_reviews_rating_and_order(self):
        best = Client.objects.create(source_url="https://best.test", place_id="best", name="Buena", country="Perú", zone="Lima", category="Restaurante", rating=4.8)
        top = Client.objects.create(source_url="https://top.test", place_id="top", name="Mejor", country="Perú", zone="Lima", category="Restaurante", rating=4.5)
        watch = Client.objects.create(source_url="https://watch.test", place_id="watch", name="Observar", country="Perú", zone="Lima", category="Restaurante", rating=4.0)
        weak = Client.objects.create(source_url="https://weak.test", place_id="weak", name="Mala", country="Perú", zone="Lima", category="Restaurante", rating=3.2)
        for index in range(10):
            Review.objects.create(client=best, review_id=f"b{index}", rating=5, date=timezone.localdate())
        for index in range(12):
            Review.objects.create(client=top, review_id=f"t{index}", rating=5, date=timezone.localdate())
        for index in range(20):
            Review.objects.create(client=watch, review_id=f"o{index}", rating=4, date=timezone.localdate())
        Review.objects.create(client=weak, review_id="w1", rating=2, date=timezone.localdate())
        filtered = self.client.get(reverse("search"), {"min_resenas": 2, "min_rating": 45})
        self.assertContains(filtered, "FILTRAR")
        self.assertContains(filtered, "Buena")
        self.assertNotContains(filtered, "Mala")
        default_ordered = self.client.get(reverse("search"))
        self.assertEqual(default_ordered.context["order"], "reviews")
        self.assertEqual(
            [row.name for row in default_ordered.context["clients"]],
            ["Mejor", "Buena", "Observar", "Mala"],
        )
        ordered = self.client.get(reverse("search"), {"orden": "rating"})
        self.assertEqual(
            [row.name for row in ordered.context["clients"]],
            ["Buena", "Mejor", "Observar", "Mala"],
        )

    def test_parse_review_row_counts_photos_without_storing_images(self):
        row = maps.parse_review_row(
            {
                "rating_label": "5 estrellas",
                "date_text": "hace 2 días",
                "photo_count": 3,
            }
        )
        self.assertEqual(row["photo_count"], 3)
        self.assertNotIn("photos", row)

    def test_count_gallery_photos_reads_total_from_labels(self):
        page = MagicMock()
        page.get_by_text.return_value.count.return_value = 1
        page.evaluate.return_value = ["Foto 1 de 12", "Foto 2 de 12", "Foto de local"]
        self.assertEqual(maps.count_gallery_photos(page), 12)

    def test_photo_stats_only_counts(self):
        stats = photo_stats([Review(photo_count=2), Review(photo_count=0)])
        self.assertEqual(stats, {"total": 2, "reviews": 1, "rate": 50, "without": 1})

    def test_funnel_series_prioritizes_negative_pending(self):
        reviews = [
            Review(rating=1, owner_response=""),
            Review(rating=2, owner_response="Gracias"),
            Review(rating=5, owner_response=""),
        ]
        funnel = funnel_series(reviews)
        self.assertEqual(funnel["received"], 3)
        self.assertEqual(funnel["answered"], 1)
        self.assertEqual(funnel["pending"], 2)
        self.assertEqual(funnel["negative_pending"], 1)
        self.assertEqual(funnel["rate"], 33)

    def test_seo_checks_score_and_alerts(self):
        client = self.make_client()
        reviews = [Review(photo_count=0, owner_response="", rating=5, date=timezone.localdate())]
        result = seo_checks(client, reviews, photo_stats(reviews), funnel_series(reviews), 1)
        self.assertLess(result["score"], 100)
        self.assertTrue(any(not check["ok"] for check in result["checks"]))

    def test_radar_series_compares_current_with_portfolio(self):
        client = self.make_client()
        other = Client.objects.create(source_url="https://b.test", place_id="p2", name="Otro", rating=4.0)
        own = [Review(client=client, rating=5, owner_response="Gracias", photo_count=1)]
        foreign = [Review(client=other, rating=3, owner_response="")]
        rows = radar_series(client, own, own + foreign)
        self.assertEqual(len(rows), 6)
        self.assertTrue(all("current" in row and "portfolio" in row for row in rows))

    def test_set_category_updates_client(self):
        client = self.make_client()
        response = self.client.post(
            reverse("set_category", args=[client.pk]),
            {"category": "Bar de tapas"},
        )
        self.assertRedirects(response, reverse("dashboard", args=[client.pk]))
        client.refresh_from_db()
        self.assertEqual(client.category, "Bar de tapas")

    def test_infer_category_from_business_name(self):
        self.assertEqual(infer_category("Restaurante Cevichería Pepe Cangrejo"), "Cevichería")
        self.assertEqual(infer_category("BURGER NUKENZI"), "Hamburguesería")
        self.assertEqual(infer_category("Negocio sin pista"), "")

    def test_dashboard_shows_category_form_and_missing_warning(self):
        client = self.make_client()
        client.category = ""
        client.categories = []
        client.save(update_fields=["category", "categories"])
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, 'class="category-form"')
        self.assertContains(response, "CATEGORÍA DEL CLIENTE")
        self.assertContains(response, "SIN CATEGORÍA · indícala abajo")

    def test_seo_checks_cover_nine_weighted_factors(self):
        client = self.make_client()
        client.category = "Clínica de implantes dentales"
        client.competitor_category = "Clínica de implantes dentales"
        client.zone = "Valencia"
        client.categories = ["Clínica de implantes dentales", "Dentista", "Cirugía oral", "Odontología", "Implantes"]
        client.description = (
            "Implantes dentales en Valencia con cirugía oral y odontología privada. "
            + "Atención personalizada, escáner digital y seguimiento posterior. " * 12
        )[:500]
        client.attributes = ["Tarjetas", "Accesible", "Baño", "Reservas", "Aparcamiento"]
        client.photo_total = 30
        client.last_post_date = timezone.localdate()
        client.website_check = {
            "reachable": True, "name_match": True, "address_match": True,
            "phone_match": True, "schema_present": True, "schema_match": True,
        }
        today = timezone.localdate()
        reviews = [
            Review(
                rating=5, owner_response="Gracias", photo_count=1, date=today,
                text="Implantes dentales geniales en Valencia",
            )
            for _ in range(10)
        ]
        result = seo_checks(client, reviews, photo_stats(reviews), funnel_series(reviews), 2)
        self.assertEqual(len(result["checks"]), 9)
        self.assertEqual(sum(check["weight"] for check in result["checks"]), 100)
        self.assertEqual(result["score"], 100)
        self.assertTrue(all(check["ok"] for check in result["checks"]))

    def test_seo_checks_alerts_for_thin_profile(self):
        client = self.make_client()
        client.description = "Muy corta"
        client.competitor_category = "Clínica de implantes dentales"
        reviews = [Review(rating=5, text="Bien", date=timezone.localdate())]
        result = seo_checks(client, reviews, photo_stats(reviews), funnel_series(reviews), 0)
        details = " ".join(check["detail"] for check in result["checks"])
        self.assertIn("Descripción demasiado corta", details)
        self.assertIn("Tu perfil parece abandonado", details)
        self.assertIn("menos específica", details)
        self.assertLess(result["score"], 50)

    def test_website_inspector_reads_nap_and_schema(self):
        html = """
        <html><body><p>BURGER NUKENZI · Avinguda de Jacquard, 35, 08222 Terrassa</p>
        <p>Teléfono: 932 45 17 77</p>
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Restaurant","name":"BURGER NUKENZI",
         "telephone":"932451777","address":{"streetAddress":"Avinguda de Jacquard, 35",
         "addressLocality":"Terrassa","postalCode":"08222","addressCountry":"ES"}}
        </script></body></html>
        """
        response = MagicMock(text=html)
        with patch("core.website.requests.get", return_value=response):
            result = website.inspect_website(
                "https://ejemplo.test", "BURGER NUKENZI",
                "Avinguda de Jacquard, 35, 08222 Terrassa, Barcelona", "932 45 17 77",
            )
        self.assertTrue(result["reachable"])
        self.assertTrue(result["name_match"])
        self.assertTrue(result["phone_match"])
        self.assertTrue(result["address_match"])
        self.assertTrue(result["schema_match"])

    def test_photo_review_breakdown_groups_reviews_and_photos_by_day(self):
        today = timezone.localdate()
        reviews = [
            Review(author="Ana", photo_count=2, rating=5, date=today),
            Review(author="Luis", photo_count=0, rating=3, date=today),
            Review(author="Marta", photo_count=1, rating=4, date=today - timedelta(days=2)),
        ]
        result = photo_review_breakdown(reviews)
        self.assertEqual([row["count"] for row in result["series"]], [2, 0, 1])
        self.assertEqual(result["buckets"], [
            {"label": "0", "count": 1}, {"label": "1", "count": 1},
            {"label": "2", "count": 1}, {"label": "3+", "count": 0},
        ])
        self.assertEqual(result["average"], 1)
        self.assertEqual(result["share"], 67)
        self.assertEqual(len(result["daily"]), 2)
        self.assertEqual(result["daily"][-1]["reviews"], 2)
        self.assertEqual(result["daily"][-1]["photos"], 2)
        self.assertEqual(result["daily"][0]["photos"], 1)
        self.assertEqual(result["daily_reviews"], 3)
        self.assertEqual(result["daily_photos"], 3)
        self.assertEqual(len(result["monthly"]), 1)
        self.assertEqual(result["monthly"][0]["reviews"], 3)
        self.assertEqual(result["monthly"][0]["photos"], 3)
        self.assertEqual(result["monthly"][0]["avg"], 4)
        self.assertEqual(result["monthly"][0]["reviews_height"], 100)
        self.assertEqual(result["monthly"][0]["rating_height"], 80)
        self.assertIn("Buen ritmo", result["recommendation"])

    def test_dashboard_shows_reviews_vs_photos_chart(self):
        client = self.make_client()
        Review.objects.create(
            client=client, review_id="r1", author="Ana", rating=5,
            photo_count=2, date=timezone.localdate(),
        )
        Review.objects.create(client=client, review_id="r2", author="Luis", rating=4, photo_count=0)
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FOTO PRINCIPAL")
        self.assertNotContains(response, "RESEÑAS · VALORACIÓN · FOTOS POR MES")
        self.assertNotContains(response, "MESES CON DATOS")
        self.assertNotContains(response, "DISTRIBUCIÓN DE FOTOS POR RESEÑA")
        self.assertEqual(len(response.context["photo_breakdown"]["monthly"]), 1)
        self.assertEqual(response.context["photo_breakdown"]["average"], 1)

    def test_ingest_saves_local_seo_fields(self):
        place = {
            **SAMPLE_PLACE,
            "categories": ["Hamburguesería", "Bar de tapas", "Restaurante"],
            "description": "Hamburguesas artesanas en Terrassa con producto de temporada.",
            "attributes": ["Tarjetas", "Terraza"],
            "last_post_date": date(2026, 11, 1),
            "website_url": "https://ejemplo.test",
        }
        with patch("core.services.maps.scrape_place", return_value=place), \
             patch("core.services.maps.resolve_short_url", side_effect=lambda value: value), \
             patch("core.services.maps.normalize_url", side_effect=lambda value: value), \
             patch("core.services.website.inspect_website", return_value={"reachable": True}):
            client = ingest(SAMPLE_PLACE["source_url"])
        self.assertEqual(client.categories, place["categories"])
        self.assertEqual(client.description, place["description"])
        self.assertEqual(client.attributes, place["attributes"])
        self.assertEqual(client.last_post_date, place["last_post_date"])
        self.assertEqual(client.website_url, place["website_url"])
        self.assertEqual(client.website_check, {"reachable": True})

    def test_seo_checks_include_improvement_tips(self):
        result = seo_checks(
            self.make_client(), [], photo_stats([]), funnel_series([]), 0
        )
        self.assertTrue(all(check["tip"] for check in result["checks"]))
        self.assertIn("Google Business Profile", " ".join(check["tip"] for check in result["checks"]))

    def test_report_pdfs_are_generated_for_all_periods(self):
        client = self.make_client()
        Review.objects.create(
            client=client,
            review_id="r1",
            rating=5,
            date=timezone.localdate(),
            text="Excelente servicio en Terrassa",
            owner_response="Gracias por tu visita",
            photo_count=2,
        )
        Review.objects.create(
            client=client,
            review_id="r2",
            rating=1,
            date=timezone.localdate(),
            text="Mala experiencia, espera larga",
            owner_response="",
            photo_count=0,
        )
        Review.objects.create(
            client=client,
            review_id="r3",
            rating=1,
            date=timezone.localdate(),
            text="",
            owner_response="",
            photo_count=0,
        )
        today = timezone.localdate()
        complete_month = today.month - 1 if today.month > 1 else 12
        complete_year = today.year if today.month > 1 else today.year - 1
        Review.objects.create(
            client=client,
            review_id="r4",
            rating=1,
            date=date(complete_year, complete_month, 15),
            text="Mala experiencia, espera larga",
            owner_response="",
            photo_count=0,
        )
        dashboard = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(dashboard, "FICHA DEL CLIENTE")
        self.assertContains(dashboard, "ELEGIR INFORME PDF")
        self.assertContains(dashboard, "ABRIR / DESCARGAR PDF")
        self.assertContains(dashboard, "GENERAL · histórico completo")
        self.assertContains(dashboard, "ANUAL · año completo")
        self.assertContains(dashboard, "MENSUAL · un mes")
        self.assertContains(dashboard, "DESCARGAR CORREO DEL CLIENTE")
        self.assertEqual(
            [row["value"] for row in dashboard.context["report_months"]],
            list(range(1, timezone.localdate().month + 1)),
        )
        payload = build_report_payload(client, "general")
        self.assertEqual(len(payload["highs"]), 4)
        self.assertEqual(len(payload["lows"]), 4)
        self.assertEqual(len(payload["positioning"]), 3)
        self.assertIn("Estimado equipo", payload["cover_letter"]["greeting"])
        self.assertIn("ALTAS", payload["analysis"])
        self.assertIn("BAJAS", payload["analysis"])
        self.assertEqual(len(payload["kpi_table"]), 13)
        self.assertTrue(all(row.get("purpose") for row in payload["kpi_table"]))
        self.assertEqual(len(payload["analysis_charts"]), 8)
        self.assertTrue(all("action" in row for row in payload["analysis_charts"]))
        self.assertEqual(len(payload["seo_radar_5"]["axes"]), 5)
        self.assertIn("improve", payload["final_summary"])
        self.assertIn("verdict", payload)
        self.assertEqual(len(payload["bad_reviews"]), 2)
        self.assertEqual(payload["bad_reviews"][0]["rating"], 1)
        self.assertTrue(all(row["text"].strip() for row in payload["bad_reviews"]))
        self.assertEqual(payload["brand"]["price_monthly"], 99)
        self.assertIn("wa.me/", payload["brand"]["whatsapp_url"])
        self.assertEqual(len(payload["cover_letter"]["prices"]), 3)
        for kind in ("general", "anual", "mensual"):
            response = self.client.get(reverse("report_pdf", args=[client.pk, kind]))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response["Content-Type"].startswith("application/pdf"))
            self.assertTrue(response.content.startswith(b"%PDF"))
            self.assertIn(b"alexgoyzueta2018@gmail.com", response.content)
            self.assertIn(b"SistGoy Seo Maps", response.content)
            self.assertIn(b"CARTA DE PRESENTACI", response.content)
            self.assertIn(b"Estimado equipo", response.content)
            self.assertIn(b"WhatsApp", response.content)
            self.assertIn(b"/Image", response.content)
            self.assertIn(b"ALTAS", response.content)
            self.assertIn(b"BAJAS", response.content)
            self.assertIn(b"posicionarse", response.content)
            self.assertIn(b"Cuadro de mando", response.content)
            self.assertIn(b"Consulta los precios por WhatsApp", response.content)
            self.assertIn(b"ENTRAR DIRECTO A WHATSAPP", response.content)
            self.assertIn(b"wa.me/34624592398", response.content)
            self.assertNotIn(b"SEGUIMIENTO MENSUAL", response.content)
            self.assertNotIn(b"INFORME PUNTUAL", response.content)
            self.assertIn(b"VEREDICTO", response.content)
            self.assertIn(b"Panel de an", response.content)
            self.assertIn(b"Radar SEO", response.content)
            self.assertIn(b"Vocabulario de rese", response.content)
            self.assertIn(b"Resumen final", response.content)
            self.assertIn(b"TOP RESE", response.content)
            self.assertIn(b"Mala experiencia", response.content)
            self.assertNotIn(b"Foto principal de la ficha", response.content)
            self.assertIn(f"informe_{kind}_", response["Content-Disposition"])

    def test_report_router_clamps_future_months(self):
        client = self.make_client()
        today = timezone.localdate()
        response = self.client.get(
            reverse("report_router", args=[client.pk]),
            {"reporte": "mensual", "anio": today.year + 1, "mes": 12},
        )
        self.assertRedirects(
            response,
            f"{reverse('report_pdf', args=[client.pk, 'mensual'])}"
            f"?anio={today.year}&mes={today.month}",
        )

    def test_annual_report_ignores_future_months(self):
        client = self.make_client()
        today = timezone.localdate()
        if today.month >= 12:
            self.skipTest("El año actual ya terminó.")
        incomplete_month = today.month
        Review.objects.create(
            client=client,
            review_id="incomplete",
            rating=5,
            date=date(today.year, incomplete_month, 15),
            text="Resena mes incompleto",
        )
        Review.objects.create(
            client=client,
            review_id="future",
            rating=5,
            date=date(today.year, 12, 15),
            text="Resena futura de diciembre",
        )
        pdf = self.client.get(
            reverse("report_pdf", args=[client.pk, "anual"]), {"anio": today.year}
        )
        self.assertEqual(pdf.status_code, 200)
        month_tag = f"{MONTHS[incomplete_month][:3].upper()} {str(today.year)[2:]}"
        self.assertNotIn(month_tag.encode(), pdf.content)
        self.assertNotIn(b"Resena mes incompleto", pdf.content)
        self.assertNotIn(f"DIC {str(today.year)[2:]}".encode(), pdf.content)
        self.assertNotIn(f"DICIEMBRE {today.year}".encode(), pdf.content)
        payload = build_report_payload(client, "anual", year=today.year)
        self.assertIn(
            f"ENERO-{MONTHS[incomplete_month - 1].upper()}", payload["period_label"]
        )
        self.assertTrue(
            all(
                column["label"] != month_tag
                for chart in payload["analysis_charts"]
                for column in chart.get("columns", [])
            )
        )

    def test_bad_reviews_are_sorted_by_date(self):
        client = self.make_client()
        Review.objects.create(
            client=client,
            review_id="old",
            rating=1,
            date=timezone.localdate() - timedelta(days=30),
            text="Critica antigua",
            owner_response="",
        )
        Review.objects.create(
            client=client,
            review_id="new",
            rating=2,
            date=timezone.localdate() - timedelta(days=1),
            text="Critica reciente",
            owner_response="",
        )
        payload = build_report_payload(client, "general")
        self.assertEqual(
            [row["text"] for row in payload["bad_reviews"]],
            ["Critica reciente", "Critica antigua"],
        )

    def test_client_email_txt_uses_company_only_signature(self):
        client = self.make_client()
        Review.objects.create(
            client=client,
            review_id="email-r1",
            rating=1,
            date=timezone.localdate(),
            text="Mala experiencia",
            owner_response="",
        )
        response = self.client.get(reverse("client_email_txt", args=[client.pk]))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn(f"ASUNTO: Propuesta para mejorar el posicionamiento de {client.name}", content)
        self.assertIn("SistGoy Seo Maps", content)
        self.assertIn("wa.me/34624592398", content)
        self.assertIn("primera revisión es sin coste", content)
        self.assertNotIn("[TU NOMBRE]", content)
        self.assertNotIn("Atentamente,\n[TU", content)
        self.assertIn("attachment; filename=", response["Content-Disposition"])

    def test_report_pdf_rejects_unknown_period(self):
        client = self.make_client()
        response = self.client.get(reverse("report_pdf", args=[client.pk, "semanal"]))
        self.assertEqual(response.status_code, 404)


class MainPhotoTests(TestCase):
    def test_extract_main_photo_ignores_maps_interface_assets(self):
        page = MagicMock()
        page.evaluate.return_value = (
            "https://maps.gstatic.com/tactile/minimap/pegman-offscreen-base-2x.png"
        )
        self.assertEqual(maps.extract_main_photo(page), "")

    def test_extract_main_photo_keeps_real_google_photo(self):
        url = (
            "https://lh3.googleusercontent.com/grass-cs/AABkmLemxcpaEf2d"
            "=w408-h306-k-no"
        )
        page = MagicMock()
        page.evaluate.return_value = url
        self.assertEqual(maps.extract_main_photo(page), url)

    def test_dashboard_uses_saved_main_photo(self):
        url = (
            "https://lh3.googleusercontent.com/grass-cs/AABkmLemxcpaEf2d"
            "=w408-h306-k-no"
        )
        client = Client.objects.create(
            source_url="https://www.google.com/maps/place/Prueba?hl=es",
            place_id="ChIJPhotoTest",
            name="Prueba foto",
            main_photo_url=url,
        )
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "FOTO PRINCIPAL")
        self.assertContains(response, url)


class DashboardKpiTabsTests(TestCase):
    def setUp(self):
        self.client_obj = Client.objects.create(
            source_url="https://www.google.com/maps/place/Prueba?hl=es",
            place_id="ChIJKpiTabs",
            name="Prueba KPIs",
            rating=4.5,
            review_total=3,
        )
        for review_id, year, rating in (
            ("r1", 2025, 3),
            ("r2", 2026, 5),
            ("r3", 2026, 4),
        ):
            Review.objects.create(
                client=self.client_obj,
                review_id=review_id,
                rating=rating,
                date=date(year, 11, 20),
                owner_response="Gracias" if review_id == "r2" else "",
                photo_count=1 if review_id == "r3" else 0,
            )

    def test_general_tab_is_the_default(self):
        response = self.client.get(reverse("dashboard", args=[self.client_obj.pk]))
        self.assertContains(response, "GENERAL")
        self.assertContains(response, "POR AÑO")
        self.assertContains(response, "RESEÑAS NUEVAS · 30 DÍAS")
        self.assertContains(response, "EVOLUCIÓN POR AÑO")
        self.assertNotContains(response, "RESEÑAS EN 2026")
        self.assertNotContains(response, 'id="kpi-year"')

    def test_year_tab_filters_kpis_by_year(self):
        response = self.client.get(
            reverse("dashboard", args=[self.client_obj.pk]),
            {"tab": "year", "anio": "2026"},
        )
        self.assertContains(response, 'id="kpi-year"')
        self.assertContains(response, "RESEÑAS EN 2026")
        self.assertContains(response, "FOTOS EN RESEÑAS · 2026")
        self.assertContains(response, "VALORACIÓN MEDIA · 2026")
        self.assertContains(response, "4.5★")
        self.assertContains(response, "EVOLUCIÓN POR MES")
        self.assertNotContains(response, "RESEÑAS NUEVAS · 30 DÍAS")

    def test_year_tab_can_select_another_year(self):
        response = self.client.get(
            reverse("dashboard", args=[self.client_obj.pk]),
            {"tab": "year", "anio": "2025"},
        )
        self.assertContains(response, "RESEÑAS EN 2025")
        self.assertContains(response, "3.0★")
        self.assertContains(response, 'title="DIC:')
        self.assertNotContains(response, "RESEÑAS EN 2026")


class DashboardExtraKpisTests(TestCase):
    def setUp(self):
        self.client_obj = Client.objects.create(
            source_url="https://www.google.com/maps/place/Prueba?hl=es",
            place_id="ChIJExtraKpis",
            name="Prueba KPIs extra",
            rating=4.5,
            review_total=3,
            phone="932 00 00 00",
        )
        for review_id, year, rating in (
            ("r1", 2025, 3),
            ("r2", 2026, 5),
            ("r3", 2026, 4),
        ):
            Review.objects.create(
                client=self.client_obj,
                review_id=review_id,
                rating=rating,
                date=date(year, 11, 20),
                text="Burguer en Terrassa",
                photo_count=1 if review_id == "r3" else 0,
            )

    def test_general_tab_shows_extra_kpis_and_ficha_blocks(self):
        response = self.client.get(reverse("dashboard", args=[self.client_obj.pk]))
        for label in (
            "% VALORACIONES POSITIVAS",
            "% RESEÑAS 1-2★",
            "DÍAS DESDE ÚLTIMA RESEÑA",
            "DÍAS ACTIVOS · 30 DÍAS",
            "RESEÑAS CON FOTO",
            "FOTOS POR RESEÑA",
            "KEYWORDS LOCALES EN 5★",
        ):
            self.assertContains(response, label)
        self.assertContains(response, "67%")
        self.assertContains(response, "33%")
        self.assertContains(response, "DESGLOSE DEL SCORE SEO")
        self.assertContains(response, 'class="profile-score-breakdown"')
        self.assertContains(response, "RELEVANCIA")
        self.assertContains(response, "PROMINENCIA")
        self.assertContains(response, "ACTIVIDAD Y CONFIANZA")
        self.assertContains(response, "semáforo por pilar")
        self.assertContains(response, 'class="pillar-lights"', count=3)
        self.assertTrue([row["state"] for row in response.context["pillars"]])
        self.assertContains(response, "PENDIENTES DE LA FICHA")
        self.assertContains(response, "Descripción local con servicio y ciudad")
        self.assertContains(response, "Galería propia")
        self.assertContains(response, "EVOLUCIÓN POR AÑO")
        self.assertContains(response, 'class="kpi-hover"')
        self.assertContains(response, 'class="kpi-hover-line"')
        self.assertContains(response, "<polyline points=")
        self.assertContains(response, 'class="kpi-hover-track"')
        self.assertContains(response, 'class="kpi-hover-purpose"')
        self.assertTrue(all(kpi["purpose"] for kpi in response.context["active_kpis"]))
        self.assertContains(response, 'title="25:')
        self.assertContains(response, "PANEL DE ANÁLISIS · ÚLTIMOS 12 MESES")
        self.assertContains(response, 'class="analysis-card"', count=8)
        self.assertContains(response, 'class="analysis-line"', count=8)
        self.assertContains(response, 'class="chart-help"', count=8)
        self.assertEqual(
            [chart["index"] for chart in response.context["analysis_charts"]],
            ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8"],
        )
        self.assertTrue(all(chart["purpose"] and chart["action"] for chart in response.context["analysis_charts"]))
        self.assertContains(response, "RADAR SEO · 5 EJES")
        self.assertContains(response, 'class="seo-radar"')
        self.assertEqual(len(response.context["seo_radar"]["axes"]), 5)
        self.assertContains(response, "VOCABULARIO DE RESEÑAS")
        self.assertContains(response, "PALABRAS BUENAS · RESEÑAS 4-5★")
        self.assertContains(response, "PALABRAS MALAS · RESEÑAS 1-2★")
        self.assertTrue(response.context["word_topics"]["positive"])
        self.assertContains(response, "RESUMEN FINAL")
        for key in ("good", "bad", "improve", "maintain"):
            self.assertTrue(response.context["final_summary"][key])

    def test_year_tab_recalculates_extra_kpis_and_shows_monthly_sparks(self):
        response = self.client.get(
            reverse("dashboard", args=[self.client_obj.pk]),
            {"tab": "year", "anio": "2026"},
        )
        self.assertContains(response, "% VALORACIONES POSITIVAS · 2026")
        self.assertContains(response, "% RESEÑAS 1-2★ · 2026")
        self.assertContains(response, "DÍAS DESDE ÚLTIMA RESEÑA · 2026")
        self.assertContains(response, "DÍAS ACTIVOS · 2026")
        self.assertContains(response, "RESEÑAS CON FOTO · 2026")
        self.assertContains(response, "FOTOS POR RESEÑA · 2026")
        self.assertContains(response, "KEYWORDS LOCALES EN 5★ · 2026")
        self.assertContains(response, "100%")
        self.assertContains(response, "50%")
        self.assertContains(response, "DESGLOSE DEL SCORE SEO")
        self.assertContains(response, "PENDIENTES DE LA FICHA")
        self.assertContains(response, "VEREDICTO 2026")
        self.assertContains(response, "EVOLUCIÓN POR MES")
        self.assertContains(response, 'class="kpi-hover"')
        self.assertContains(response, 'class="kpi-hover-line"')
        self.assertContains(response, "<polyline points=")
        self.assertContains(response, 'class="kpi-hover-track"')
        self.assertContains(response, 'title="ENE:')
        self.assertContains(response, 'title="NOV:')
        self.assertNotContains(response, 'title="DIC:')
        self.assertNotContains(response, "EVOLUCIÓN POR AÑO")


class VerdictTests(TestCase):
    def test_verdict_colors_follow_kpi_traffic_lights(self):
        seo = {"score": 80}
        good = _verdict([{"tone": "green"}] * 10, seo, 0, 0)
        normal = _verdict(
            [{"tone": "yellow"}] * 4 + [{"tone": "green"}] * 6, seo, 0, 0
        )
        critical = _verdict(
            [{"tone": "red"}] * 5 + [{"tone": "green"}] * 5, seo, 0, 0
        )
        self.assertEqual(good["label"], "BUENO")
        self.assertEqual(good["tone"], "green")
        self.assertEqual(normal["label"], "NORMAL")
        self.assertEqual(normal["tone"], "yellow")
        self.assertEqual(critical["label"], "CRÍTICO")
        self.assertEqual(critical["tone"], "red")

    def test_general_verdict_is_color_coded(self):
        client = Client.objects.create(
            source_url="https://www.google.com/maps/place/Prueba?hl=es",
            place_id="ChIJVerdict",
            name="Prueba veredicto",
            rating=4.5,
        )
        response = self.client.get(reverse("dashboard", args=[client.pk]))
        self.assertContains(response, "VEREDICTO GENERAL")
        self.assertContains(response, "CRÍTICO")
        self.assertContains(response, 'class="verdict verdict-red"')
        self.assertContains(response, "RECOMENDACIÓN:")
        self.assertContains(response, "Responde")


class ScrapingDisabledTests(TestCase):
    def setUp(self):
        self.client_obj = Client.objects.create(
            source_url="https://a.test",
            place_id="render-disabled",
            name="Prueba Render",
        )

    @override_settings(ENABLE_SCRAPING=False)
    def test_refresh_does_not_launch_browser(self):
        with patch("core.views.ingest") as ingest_mock:
            response = self.client.post(reverse("refresh", args=[self.client_obj.pk]))
        ingest_mock.assert_not_called()
        self.assertEqual(response.status_code, 302)

    @override_settings(ENABLE_SCRAPING=False)
    def test_refresh_all_does_not_launch_browser(self):
        with patch("core.views.ingest") as ingest_mock:
            response = self.client.post(reverse("refresh_all"))
        ingest_mock.assert_not_called()
        self.assertEqual(response.status_code, 302)

    @override_settings(ENABLE_SCRAPING=False)
    def test_search_post_does_not_launch_browser(self):
        with patch("core.views.ingest") as ingest_mock:
            response = self.client.post(
                reverse("search"),
                {"url": "https://www.google.com/maps/place/Prueba?hl=es"},
            )
        ingest_mock.assert_not_called()
        self.assertEqual(response.status_code, 302)

    @override_settings(ENABLE_SCRAPING=False)
    def test_scraping_buttons_hidden(self):
        response = self.client.get(reverse("search"))
        self.assertNotContains(response, "ACTUALIZAR TODOS")
        self.assertContains(response, 'name="q"')
        response = self.client.get(reverse("dashboard", args=[self.client_obj.pk]))
        self.assertNotContains(response, "ACTUALIZAR DATOS")

    @override_settings(ENABLE_SCRAPING=False)
    def test_search_by_text_filters_saved_clients(self):
        Client.objects.create(
            source_url="https://b.test",
            place_id="burger-test",
            name="Burger Prueba",
            category="Hamburguesería",
            zone="Terrassa",
        )
        response = self.client.get(reverse("search"), {"q": "burger"})
        self.assertContains(response, "Burger Prueba")
        self.assertNotContains(response, "Prueba Render")


class FixtureSyncTests(TestCase):
    def test_exportar_y_sincronizar_deja_solo_lo_del_fixture(self):
        Client.objects.create(
            source_url="https://pc.test",
            place_id="cliente-pc",
            name="Cliente PC",
        )
        with TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "demo.json"
            call_command("export_fixture", output=str(fixture), stdout=StringIO())
            Client.objects.create(
                source_url="https://viejo.test",
                place_id="cliente-viejo",
                name="Cliente viejo",
            )
            call_command("bootstrap_demo", fixture=str(fixture), stdout=StringIO())
        self.assertTrue(Client.objects.filter(name="Cliente PC").exists())
        self.assertFalse(Client.objects.filter(name="Cliente viejo").exists())


class AutoPublishTests(TestCase):
    @override_settings(AUTO_EXPORT_FIXTURE=True, AUTO_PUSH_GITHUB=True)
    def test_publica_automaticamente_el_fixture(self):
        with patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.call_command") as command:
            result = _auto_publish()
        self.assertTrue(result)
        self.assertEqual(command.call_args.args[0], "publicar")
        self.assertIn("Datos publicados en GitHub", _publish_notice(result))

    @override_settings(AUTO_EXPORT_FIXTURE=True, AUTO_PUSH_GITHUB=True)
    def test_aviso_cuando_el_push_falla(self):
        with patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.logging.getLogger"), \
             patch("core.views.call_command", side_effect=RuntimeError("git")):
            result = _auto_publish()
        self.assertFalse(result)
        self.assertIn("No se pudo publicar", _publish_notice(result))

    @override_settings(AUTO_EXPORT_FIXTURE=True, AUTO_PUSH_GITHUB=False)
    def test_push_automatico_se_puede_desactivar(self):
        with patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.call_command") as command:
            result = _auto_publish()
        self.assertIsNone(result)
        command.assert_not_called()
        self.assertEqual(_publish_notice(result), "")

    @override_settings(AUTO_EXPORT_FIXTURE=True, AUTO_PUSH_GITHUB=True)
    def test_cambiar_categoria_tambien_publica(self):
        client_obj = Client.objects.create(
            source_url="https://categoria.test",
            place_id="categoria-publicar",
            name="Cliente categoría",
        )
        with patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.call_command") as command:
            response = self.client.post(
                reverse("set_category", args=[client_obj.pk]),
                {"category": "Polleria"},
            )
        client_obj.refresh_from_db()
        self.assertEqual(client_obj.category, "Polleria")
        self.assertEqual(command.call_args.args[0], "publicar")
        self.assertRedirects(response, reverse("dashboard", args=[client_obj.pk]))

    @override_settings(AUTO_EXPORT_FIXTURE=True, AUTO_PUSH_GITHUB=True)
    def test_eliminar_cliente_tambien_publica(self):
        client_obj = Client.objects.create(
            source_url="https://eliminar.test",
            place_id="eliminar-publicar",
            name="Cliente a eliminar",
        )
        with patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.call_command") as command:
            response = self.client.post(reverse("delete_client", args=[client_obj.pk]))
        self.assertFalse(Client.objects.filter(pk=client_obj.pk).exists())
        self.assertEqual(command.call_args.args[0], "publicar")
        self.assertRedirects(response, reverse("search"))


class LastUpdatedTests(TestCase):
    def setUp(self):
        self.client_obj = Client.objects.create(
            source_url="https://actualizado.test",
            place_id="actualizado-test",
            name="Cliente actualizado",
        )
        Client.objects.filter(pk=self.client_obj.pk).update(
            updated_at=timezone.make_aware(datetime(2026, 11, 29, 10, 30))
        )

    def test_dashboard_shows_last_updated_date(self):
        response = self.client.get(reverse("dashboard", args=[self.client_obj.pk]))
        self.assertContains(response, "ÚLTIMA ACTUALIZACIÓN · 29/11/2026")

    def test_search_card_shows_last_updated_date(self):
        response = self.client.get(reverse("search"))
        self.assertContains(response, "ÚLTIMA ACTUALIZACIÓN · 29/11/2026")

    def test_refresh_message_includes_last_updated_date(self):
        self.client_obj.refresh_from_db()
        with patch("core.views.ingest", return_value=self.client_obj), \
             patch("core.views.sys.argv", ["manage.py"]), \
             patch("core.views.call_command") as command:
            response = self.client.post(
                reverse("refresh", args=[self.client_obj.pk]), follow=True
            )
        self.assertContains(response, "Última actualización: 29/11/2026")
        self.assertEqual(command.call_args.args[0], "publicar")


class ClientSiteTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch("core.views.CLIENT_SITE_ROOT", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client_obj = Client.objects.create(
            source_url="https://web.test",
            place_id="web-test",
            name="Cliente Web Prueba",
            category="Restaurante",
            description="Descripción completa del cliente para la web estática.",
        )
        Review.objects.create(
            client=self.client_obj,
            review_id="web-r1",
            author="Ana",
            rating=5,
            date=timezone.localdate(),
            text="Reseña web de prueba",
            owner_response="Gracias",
        )

    def test_guarda_index_en_carpeta_con_el_nombre(self):
        with patch("core.views.sys.argv", ["manage.py"]):
            folder = _save_client_site(self.client_obj)
        self.assertEqual(folder.name, "cliente-web-prueba")
        html = (folder / "index.html").read_text(encoding="utf-8")
        self.assertIn("Reseña web de prueba", html)
        self.assertIn("DATOS COMPLETOS DE LA FICHA", html)
        self.assertIn("Descripción completa del cliente", html)

    def test_vista_entrega_la_web_y_el_dashboard_la_enlaza(self):
        response = self.client.get(reverse("client_site", args=[self.client_obj.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Rese", response.content)
        dashboard = self.client.get(reverse("dashboard", args=[self.client_obj.pk]))
        self.assertContains(dashboard, reverse("client_site", args=[self.client_obj.pk]))
        self.assertContains(dashboard, "VER PÁGINA WEB ESTÁTICA")

    def test_la_web_se_puede_descargar(self):
        response = self.client.get(
            reverse("client_site", args=[self.client_obj.pk]), {"descargar": "1"}
        )
        self.assertIn('attachment; filename="web_', response["Content-Disposition"])

