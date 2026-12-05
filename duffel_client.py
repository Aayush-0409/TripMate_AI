"""Duffel REST API client for TripMate AI. Uses test tokens by default."""
from __future__ import annotations
import os
import requests
from datetime import date
from typing import Any

BASE_URL = "https://api.duffel.com"
ACCESS_TOKEN = os.getenv("DUFFEL_ACCESS_TOKEN", "").strip()

class DuffelError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code

def is_configured() -> bool:
    return bool(ACCESS_TOKEN)

def _request(method: str, path: str, *, params=None, body=None):
    if not is_configured():
        raise DuffelError("Duffel is not configured. Add DUFFEL_ACCESS_TOKEN to .env.", 503)
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Duffel-Version": "v2",
    }
    try:
        response = requests.request(method, BASE_URL + path, headers=headers,
                                    params=params, json=body, timeout=45)
    except requests.Timeout as exc:
        raise DuffelError("Duffel did not respond in time. Please try again.", 504) from exc
    except requests.RequestException as exc:
        raise DuffelError("Could not connect to Duffel. Check your network.", 502) from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not response.ok:
        errors = payload.get("errors") or []
        message = errors[0].get("message") if errors else None
        raise DuffelError(message or f"Duffel API request failed (HTTP {response.status_code}).",
                          response.status_code if response.status_code in (400,401,403,404,422,429) else 502)
    return payload

def search_flight_offers(origin: str, destination: str, departure_date: date,
                         return_date: date | None, adults: int, currency: str):
    slices = [{"origin": origin, "destination": destination,
               "departure_date": departure_date.isoformat()}]
    if return_date:
        slices.append({"origin": destination, "destination": origin,
                       "departure_date": return_date.isoformat()})
    body = {"data": {"slices": slices,
                     "passengers": [{"type": "adult"} for _ in range(adults)],
                     "cabin_class": "economy"}}
    result = _request("POST", "/air/offer_requests", params={"return_offers": "true"}, body=body)
    return {"data": result.get("data", {}).get("offers", [])}

def price_flight_offer(offer: dict[str, Any]):
    offer_id = offer.get("id")
    if not offer_id:
        raise DuffelError("The selected Duffel offer has no ID. Search again.", 422)
    result = _request("GET", f"/air/offers/{offer_id}")
    current = result.get("data", {})
    total = current.get("total_amount")
    currency = current.get("total_currency", "INR")
    # Keep a small compatibility wrapper for the existing quote persistence layer.
    current["price"] = {"total": total, "currency": currency}
    return {"data": {"flightOffers": [current]}}

def create_flight_order(priced_offer: dict[str, Any], travelers: list[dict[str, Any]]):
    passengers_from_offer = priced_offer.get("passengers", [])
    if len(passengers_from_offer) != len(travelers):
        raise DuffelError("Passenger count does not match the selected offer.", 422)
    passengers = []
    for source, person in zip(passengers_from_offer, travelers):
        name = person.get("name", {})
        contact = person.get("contact", {})
        phones = contact.get("phones") or [{}]
        phone = phones[0]
        passengers.append({
            "id": source.get("id"),
            "given_name": name.get("firstName"),
            "family_name": name.get("lastName"),
            "born_on": person.get("dateOfBirth"),
            "gender": "m" if person.get("gender") == "MALE" else "f",
            "email": contact.get("emailAddress"),
            "phone_number": f"+{phone.get('countryCallingCode','')}{phone.get('number','')}",
            "title": "mr" if person.get("gender") == "MALE" else "ms",
        })
    amount = priced_offer.get("total_amount")
    currency = priced_offer.get("total_currency")
    body = {"data": {
        "selected_offers": [priced_offer["id"]],
        "passengers": passengers,
        "payments": [{"type": "balance", "amount": str(amount), "currency": currency}],
    }}
    return _request("POST", "/air/orders", body=body)

def get_flight_order(order_id: str):
    return _request("GET", f"/air/orders/{order_id}")
