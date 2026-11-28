from django.conf import settings
from urllib.parse import quote


def brand(request):
    return {
        "enable_scraping": settings.ENABLE_SCRAPING,
        "brand_name": settings.BRAND_NAME,
        "brand_tagline": settings.BRAND_TAGLINE,
        "brand_cta": settings.BRAND_CTA,
        "brand_whatsapp": settings.BRAND_WHATSAPP,
        "brand_whatsapp_url": (
            f"https://wa.me/{settings.BRAND_WHATSAPP.lstrip('+')}"
            f"?text={quote(settings.BRAND_WHATSAPPS_MESSAGE)}"
        ),
        "brand_email": settings.BRAND_EMAIL,
        "brand_price_onetime": settings.BRAND_PRICE_ONETIME,
        "brand_price_monthly": settings.BRAND_PRICE_MONTHLY,
        "brand_price_growth": settings.BRAND_PRICE_GROWTH,
        "brand_price_note": settings.BRAND_PRICE_NOTE,
    }
