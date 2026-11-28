import json
import re
from datetime import datetime, timezone as dt_timezone

import requests
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
ADDRESS_KEYS = ("streetAddress", "addressLocality", "postalCode", "addressRegion", "addressCountry")


def normalize_text(value):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(value or "").lower())).strip()


def phone_digits(value):
    return re.sub(r"\D", "", str(value or ""))


def address_tokens(value):
    return {token for token in normalize_text(value).split() if len(token) >= 3}


def address_matches(candidate, reference):
    tokens = address_tokens(reference)
    if not tokens:
        return False
    found = address_tokens(candidate)
    return len(tokens & found) / len(tokens) >= 0.7


def schema_nodes(value):
    if isinstance(value, list):
        for item in value:
            yield from schema_nodes(item)
    elif isinstance(value, dict):
        yield value
        for key in ("@graph", "mainEntity", "itemListElement", "hasOfferCatalog"):
            if key in value:
                yield from schema_nodes(value[key])


def is_local_business(node):
    types = node.get("@type", "")
    types = [types] if isinstance(types, str) else list(types)
    return any("business" in str(item).lower() or str(item) in {
        "Restaurant", "CafeOrCoffeeShop", "Dentist", "MedicalBusiness", "Store", "Hotel"
    } for item in types)


def schema_address(node):
    address = node.get("address", "")
    if isinstance(address, dict):
        return " ".join(str(address.get(key, "")) for key in ADDRESS_KEYS)
    return str(address or "")


def inspect_website(url, name="", address="", phone=""):
    result = {
        "reachable": False,
        "name_match": False,
        "address_match": False,
        "phone_match": False,
        "schema_present": False,
        "schema_match": False,
        "checked_at": datetime.now(dt_timezone.utc).isoformat(),
        "error": "",
    }
    if not url:
        result["error"] = "Sin web configurada"
        return result
    try:
        response = requests.get(
            url, headers={"User-Agent": USER_AGENT}, timeout=12, allow_redirects=True
        )
        response.raise_for_status()
    except requests.RequestException as error:
        result["error"] = str(error)[:200]
        return result
    soup = BeautifulSoup(response.text, "html.parser")
    text = normalize_text(soup.get_text(" ", strip=True))
    digits = re.sub(r"\D", "", text)
    result["reachable"] = True
    result["name_match"] = bool(normalize_text(name)) and normalize_text(name) in text
    result["phone_match"] = bool(phone_digits(phone)) and phone_digits(phone) in digits
    result["address_match"] = address_matches(text, address)
    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.IGNORECASE)}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (ValueError, TypeError):
            continue
        nodes = [node for node in schema_nodes(data) if is_local_business(node)]
        if not nodes:
            continue
        result["schema_present"] = True
        for node in nodes:
            schema_name = normalize_text(node.get("name", ""))
            schema_phone = phone_digits(node.get("telephone", ""))
            if (
                (not schema_name or schema_name == normalize_text(name))
                and (not schema_phone or schema_phone == phone_digits(phone))
                and address_matches(schema_address(node), address)
            ):
                result["schema_match"] = True
                break
    return result
