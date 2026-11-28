from django.db import models
from django.utils import timezone


class Client(models.Model):
    source_url = models.URLField(max_length=2000)
    resolved_url = models.URLField(blank=True, max_length=2000)
    place_id = models.CharField(max_length=255, unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=500, blank=True)
    country = models.CharField(max_length=100, blank=True, default="")
    category = models.CharField(max_length=255, blank=True)
    categories = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True)
    attributes = models.JSONField(default=list, blank=True)
    last_post_date = models.DateField(null=True, blank=True)
    website_url = models.URLField(blank=True, default="", max_length=2000)
    website_check = models.JSONField(default=dict, blank=True)
    competitor_url = models.URLField(blank=True, default="", max_length=2000)
    competitor_category = models.CharField(max_length=255, blank=True)
    zone = models.CharField(max_length=255, blank=True)
    raw_data = models.JSONField(default=dict, blank=True)
    hours = models.TextField(blank=True)
    phone = models.CharField(max_length=100, blank=True)
    rating = models.FloatField(null=True, blank=True)
    review_total = models.PositiveIntegerField(default=0)
    rating_counts = models.JSONField(default=dict, blank=True)
    photo_total = models.PositiveIntegerField(default=0)
    main_photo_url = models.TextField(blank=True, default="")
    reviews_available = models.BooleanField(default=False)
    limited_view = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Review(models.Model):
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="reviews")
    review_id = models.CharField(max_length=255)
    author = models.CharField(max_length=255, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    date = models.DateField(null=True, blank=True)
    date_text = models.CharField(max_length=100, blank=True, default="")
    text = models.TextField(blank=True)
    owner_response = models.TextField(blank=True)
    helpful_count = models.PositiveIntegerField(default=0)
    photo_count = models.PositiveIntegerField(default=0)
    review_url = models.URLField(max_length=2000, blank=True, default="")
    scraped_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "review_id"], name="unique_client_review")
        ]

    def __str__(self):
        return f"{self.author} · {self.client.name}"
