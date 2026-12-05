from contextlib import asynccontextmanager
from pathlib import Path
import logging
import uuid
import os

import jwt
import psycopg
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator

from auth import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    ACCESS_TOKEN_MINUTES,
    authenticate_user,
    auth_is_configured,
    clear_auth_cookies,
    create_user,
    decode_access_token,
    get_user_by_id,
    init_auth_db,
    normalize_email,
    set_auth_cookies,
    valid_email,
    update_user_profile,
)
from trip_store import init_trip_db, save_trip, list_trips, get_trip, delete_trip
from duffel_client import (DuffelError as AmadeusError, is_configured as amadeus_is_configured,
                           search_flight_offers, price_flight_offer, create_flight_order, get_flight_order)
from flight_store import (init_flight_db, save_search_offers, get_search_offer, save_quote, get_quote, save_booking, list_bookings, get_booking, update_booking_provider_data)
from datetime import date
from backend import run_travel_agent

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger("tripmate")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.auth_ready = False
    if auth_is_configured():
        try:
            init_auth_db()
            init_trip_db()
            init_flight_db()
            app.state.auth_ready = True
            logger.info("Authentication database is ready.")
        except Exception:
            logger.exception("Authentication database initialization failed.")
    else:
        logger.warning("Authentication is unavailable: configure DATABASE_URL and JWT_SECRET_KEY.")
    yield


app = FastAPI(
    title="TripMate AI",
    description="LangGraph Multi-Agent Travel Planner with authenticated user accounts",
    version="1.3.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


class TravelRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    thread_id: str | None = Field(default=None, max_length=160)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be empty.")
        return value.strip()


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter your full name.")
        return value

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        value = normalize_email(value)
        if not valid_email(value):
            raise ValueError("Enter a valid email address.")
        return value


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter a name with at least 2 characters.")
        return value


class SaveTripRequest(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    user_query: str = Field(min_length=1, max_length=500)
    thread_id: str | None = Field(default=None, max_length=180)
    result: dict = Field()

    @field_validator("title", "user_query")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("result")
    @classmethod
    def validate_result_size(cls, value: dict) -> dict:
        import json
        if len(json.dumps(value, ensure_ascii=False)) > 100_000:
            raise ValueError("Trip result is too large to save.")
        allowed = {"answer", "flight_results", "hotel_results", "itinerary", "llm_calls"}
        return {key: value[key] for key in allowed if key in value}


class FlightSearchRequest(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    destination: str = Field(min_length=3, max_length=3)
    departure_date: date
    return_date: date | None = None
    adults: int = Field(default=1, ge=1, le=9)
    currency: str = Field(default="INR", min_length=3, max_length=3)

    @field_validator("origin", "destination", "currency")
    @classmethod
    def uppercase_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value.isalpha():
            raise ValueError("Use a valid three-letter airport or currency code.")
        return value

    @field_validator("departure_date")
    @classmethod
    def departure_not_past(cls, value: date) -> date:
        if value < date.today():
            raise ValueError("Departure date cannot be in the past.")
        return value

    @field_validator("return_date")
    @classmethod
    def return_after_departure(cls, value, info):
        departure = info.data.get("departure_date")
        if value and departure and value <= departure:
            raise ValueError("Return date must be after departure date.")
        return value


class FlightPriceRequest(BaseModel):
    offer_ref: str = Field(min_length=20, max_length=40)


class PassengerRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    date_of_birth: date
    gender: str
    email: str = Field(min_length=5, max_length=254)
    country_calling_code: str = Field(min_length=1, max_length=4)
    phone_number: str = Field(min_length=5, max_length=20)

    @field_validator("first_name", "last_name")
    @classmethod
    def clean_passenger_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value or any(ch.isdigit() for ch in value):
            raise ValueError("Enter a valid passenger name.")
        return value

    @field_validator("gender")
    @classmethod
    def valid_gender(cls, value: str) -> str:
        value = value.upper()
        if value not in {"MALE", "FEMALE"}:
            raise ValueError("Gender must be MALE or FEMALE for this booking form.")
        return value

    @field_validator("date_of_birth")
    @classmethod
    def valid_birth_date(cls, value: date) -> date:
        if value >= date.today():
            raise ValueError("Passenger date of birth must be in the past.")
        return value

    @field_validator("email")
    @classmethod
    def valid_passenger_email(cls, value: str) -> str:
        value = normalize_email(value)
        if not valid_email(value):
            raise ValueError("Enter a valid passenger email address.")
        return value


class FlightBookingRequest(BaseModel):
    quote_id: str = Field(min_length=20, max_length=40)
    passengers: list[PassengerRequest] = Field(min_length=1, max_length=9)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        value = normalize_email(value)
        if not valid_email(value):
            raise ValueError("Enter a valid email address.")
        return value


def require_auth_database(request: Request) -> None:
    if not getattr(request.app.state, "auth_ready", False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured. Set DATABASE_URL and JWT_SECRET_KEY, then restart the application.",
        )


def get_current_user(request: Request) -> dict:
    require_auth_database(request)
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in to continue.")
    try:
        payload = decode_access_token(token)
        user = get_user_by_id(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired. Please sign in again.")
    except Exception:
        logger.exception("Could not validate the user session.")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Authentication service is temporarily unavailable.")
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="This account is unavailable. Please sign in again.")

    # Double-submit CSRF protection for cookie-authenticated state-changing requests.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_cookie or not csrf_header or not secrets_compare(csrf_cookie, csrf_header):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed. Refresh the page and try again.")
    return user


def secrets_compare(left: str, right: str) -> bool:
    import hmac
    return hmac.compare_digest(left, right)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={})


@app.post("/api/auth/register")
async def register(payload: RegisterRequest, request: Request, response: Response):
    require_auth_database(request)
    try:
        user = create_user(payload.full_name, payload.email, payload.password)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    except Exception:
        logger.exception("Account registration failed.")
        raise HTTPException(status_code=503, detail="Could not create your account right now. Please try again.")
    set_auth_cookies(response, user)
    return {"success": True, "user": user, "expires_in": ACCESS_TOKEN_MINUTES * 60}


@app.post("/api/auth/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    require_auth_database(request)
    try:
        user = authenticate_user(payload.email, payload.password)
    except Exception:
        logger.exception("Login verification failed.")
        raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable.")
    if not user:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    set_auth_cookies(response, user)
    return {"success": True, "user": user, "expires_in": ACCESS_TOKEN_MINUTES * 60}


@app.get("/api/auth/me")
async def who_am_i(user: dict = Depends(get_current_user)):
    return {"success": True, "user": user, "expires_in": ACCESS_TOKEN_MINUTES * 60}


@app.post("/api/auth/logout")
async def logout(response: Response, user: dict = Depends(get_current_user)):
    clear_auth_cookies(response)
    return {"success": True, "message": "Signed out successfully."}


@app.get("/api/profile")
async def get_profile(user: dict = Depends(get_current_user)):
    return {"success": True, "user": user}


@app.patch("/api/profile")
async def update_profile(payload: ProfileUpdateRequest, user: dict = Depends(get_current_user)):
    try:
        updated = update_user_profile(user["id"], payload.full_name)
        if not updated:
            raise HTTPException(status_code=404, detail="User account not found.")
        return {"success": True, "user": updated}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Profile update failed.")
        raise HTTPException(status_code=503, detail="Could not update your profile right now.")


@app.post("/api/trips", status_code=201)
async def create_saved_trip(payload: SaveTripRequest, user: dict = Depends(get_current_user)):
    try:
        if payload.thread_id and not payload.thread_id.startswith(f"user_{user['id']}_"):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        trip = save_trip(user["id"], payload.title, payload.user_query, payload.thread_id, payload.result)
        return {"success": True, "trip": trip}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Saving trip failed.")
        raise HTTPException(status_code=503, detail="Could not save this trip. Please try again.")


@app.get("/api/trips")
async def get_saved_trips(user: dict = Depends(get_current_user)):
    try:
        return {"success": True, "trips": list_trips(user["id"])}
    except Exception:
        logger.exception("Loading saved trips failed.")
        raise HTTPException(status_code=503, detail="Could not load your saved trips.")


@app.get("/api/trips/{trip_id}")
async def get_saved_trip(trip_id: str, user: dict = Depends(get_current_user)):
    try:
        trip = get_trip(user["id"], trip_id)
        if not trip:
            raise HTTPException(status_code=404, detail="Saved trip not found.")
        return {"success": True, "trip": trip}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Loading saved trip failed.")
        raise HTTPException(status_code=503, detail="Could not load this trip.")


@app.delete("/api/trips/{trip_id}")
async def remove_saved_trip(trip_id: str, user: dict = Depends(get_current_user)):
    try:
        if not delete_trip(user["id"], trip_id):
            raise HTTPException(status_code=404, detail="Saved trip not found.")
        return {"success": True, "message": "Trip deleted."}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Deleting saved trip failed.")
        raise HTTPException(status_code=503, detail="Could not delete this trip.")


# Phase 3: Amadeus flight search, fare confirmation and test booking.
def _flight_summary(offer: dict, offer_ref: str) -> dict:
    itineraries = []
    for slice_item in offer.get("slices", []):
        segments = []
        for segment in slice_item.get("segments", []):
            origin = segment.get("origin", {}) or {}
            destination = segment.get("destination", {}) or {}
            airline = segment.get("marketing_carrier", {}) or segment.get("operating_carrier", {}) or {}
            flight_no = segment.get("marketing_carrier_flight_number") or segment.get("operating_carrier_flight_number", "")
            segments.append({
                "carrier": airline.get("iata_code", ""),
                "flight_number": f"{airline.get('iata_code', '')}{flight_no}",
                "departure_airport": origin.get("iata_code", ""),
                "departure_at": segment.get("departing_at", ""),
                "arrival_airport": destination.get("iata_code", ""),
                "arrival_at": segment.get("arriving_at", ""),
                "duration": segment.get("duration", ""),
            })
        itineraries.append({"duration": slice_item.get("duration", ""), "segments": segments})
    return {
        "offer_ref": offer_ref,
        "price": offer.get("total_amount"),
        "currency": offer.get("total_currency", "INR"),
        "number_of_stops": sum(max(0, len(item["segments"]) - 1) for item in itineraries),
        "itineraries": itineraries,
        "validating_airline_codes": [((offer.get("owner") or {}).get("iata_code") or "")],
        "last_ticketing_date": offer.get("expires_at"),
        "traveler_count": len(offer.get("passengers", [])),
    }

def _extract_pnr(order_data: dict) -> str | None:
    records = order_data.get("associatedRecords") or []
    return records[0].get("reference") if records else None


@app.get("/api/flights/config")
async def flight_config(user: dict = Depends(get_current_user)):
    return {"success": True, "configured": amadeus_is_configured(), "environment": "test", "provider": "Duffel"}


@app.post("/api/flights/search")
async def flight_search(payload: FlightSearchRequest, user: dict = Depends(get_current_user)):
    if payload.origin == payload.destination:
        raise HTTPException(status_code=422, detail="Origin and destination must be different.")
    if not amadeus_is_configured():
        raise HTTPException(status_code=503, detail="Duffel is not configured. Add DUFFEL_ACCESS_TOKEN to .env.")
    try:
        result = search_flight_offers(payload.origin, payload.destination, payload.departure_date,
                                      payload.return_date, payload.adults, payload.currency)
        offers = result.get("data", [])
        refs = save_search_offers(user["id"], offers, payload.origin, payload.destination, payload.departure_date)
        return {"success": True, "count": len(offers),
                "dictionaries": result.get("dictionaries", {}),
                "flights": [_flight_summary(offer, ref) for offer, ref in zip(offers, refs)]}
    except AmadeusError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception:
        logger.exception("Duffel flight search failed.")
        raise HTTPException(status_code=503, detail="Flight search failed. Please try again.")


@app.post("/api/flights/price")
async def flight_price(payload: FlightPriceRequest, user: dict = Depends(get_current_user)):
    saved = get_search_offer(user["id"], payload.offer_ref)
    if not saved:
        raise HTTPException(status_code=404, detail="This flight offer expired or was not found. Search again.")
    try:
        result = price_flight_offer(saved["offer_json"])
        priced_offers = result.get("data", {}).get("flightOffers", [])
        if not priced_offers:
            raise HTTPException(status_code=502, detail="Amadeus did not return a confirmed fare.")
        priced = priced_offers[0]
        quote_id = save_quote(user["id"], priced, saved["origin"].strip(), saved["destination"].strip(), saved["departure_date"])
        price = priced.get("price", {})
        return {"success": True, "quote_id": quote_id,
                "price": price.get("grandTotal") or price.get("total"),
                "currency": price.get("currency", "INR"),
                "traveler_count": len(priced.get("travelerPricings", [])),
                "expires_in_minutes": 10}
    except AmadeusError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Duffel fare confirmation failed.")
        raise HTTPException(status_code=503, detail="Could not confirm this fare. Search again.")


@app.post("/api/flights/book", status_code=201)
async def flight_book(payload: FlightBookingRequest, user: dict = Depends(get_current_user)):
    # Phase 3 deliberately restricts order creation to Amadeus test credentials.
    # Do not accidentally create a live commercial order before payment and
    # consolidator ticketing workflows have been approved and integrated.
    if not os.getenv("DUFFEL_ACCESS_TOKEN", "").strip().startswith("duffel_test_"):
        raise HTTPException(status_code=403, detail="Only Duffel test tokens are enabled in this phase.")
    quote = get_quote(user["id"], payload.quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="The fare quote expired. Search and confirm the fare again.")
    offer_data = quote["offer_json"]
    priced_offer = offer_data["offer"]
    expected_travelers = len(priced_offer.get("passengers", []))
    if len(payload.passengers) != expected_travelers:
        raise HTTPException(status_code=422, detail=f"Enter details for exactly {expected_travelers} passenger(s).")
    travelers = []
    passenger_safe = []
    for index, passenger in enumerate(payload.passengers, start=1):
        travelers.append({
            "id": str(index),
            "dateOfBirth": passenger.date_of_birth.isoformat(),
            "name": {"firstName": passenger.first_name.upper(), "lastName": passenger.last_name.upper()},
            "gender": passenger.gender,
            "contact": {
                "emailAddress": passenger.email,
                "phones": [{"deviceType": "MOBILE", "countryCallingCode": passenger.country_calling_code, "number": passenger.phone_number}],
            },
        })
        passenger_safe.append({
            "first_name": passenger.first_name, "last_name": passenger.last_name,
            "date_of_birth": passenger.date_of_birth.isoformat(), "gender": passenger.gender,
            "email": passenger.email,
            "country_calling_code": passenger.country_calling_code,
            "phone_number": passenger.phone_number,
        })
    try:
        response = create_flight_order(priced_offer, travelers)
        order = response.get("data", {})
        order_id = order.get("id")
        if not order_id:
            raise HTTPException(status_code=502, detail="Amadeus did not return a booking order ID.")
        pnr = order.get("booking_reference") or _extract_pnr(order)
        booking = save_booking(user["id"], order_id, pnr, offer_data["origin"], offer_data["destination"],
                               date.fromisoformat(offer_data["departure_date"]), quote["total_amount"],
                               quote["currency"], passenger_safe, response)
        booking["notice"] = "Test-environment order created. Duffel test-mode order only; this is not a paid or issued airline ticket."
        return {"success": True, "booking": booking}
    except AmadeusError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Duffel test order creation failed.")
        raise HTTPException(status_code=503, detail="Could not create the flight order. Please try again.")


@app.get("/api/flights/bookings")
async def flight_booking_history(user: dict = Depends(get_current_user)):
    try:
        return {"success": True, "bookings": list_bookings(user["id"])}
    except Exception:
        logger.exception("Flight booking history failed.")
        raise HTTPException(status_code=503, detail="Could not load flight bookings.")


@app.get("/api/flights/bookings/{booking_id}")
async def flight_booking_detail(booking_id: str, user: dict = Depends(get_current_user)):
    booking = get_booking(user["id"], booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Flight booking not found.")
    try:
        provider = get_flight_order(booking["amadeus_order_id"])
        order = provider.get("data", {})
        pnr = order.get("booking_reference") or _extract_pnr(order)
        update_booking_provider_data(user["id"], booking["amadeus_order_id"], provider, booking["status"], pnr)
        booking["provider_status"] = "retrieved"
        booking["pnr"] = pnr or booking.get("pnr")
        booking["notice"] = "Provider order retrieved. Ticket issuance must be confirmed with the consolidator."
        return {"success": True, "booking": booking, "provider_order": provider}
    except AmadeusError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception:
        logger.exception("Flight booking retrieval failed.")
        raise HTTPException(status_code=503, detail="Could not retrieve this provider booking.")


@app.post("/api/travel")
async def travel_planner(request_data: TravelRequest, user: dict = Depends(get_current_user)):
    try:
        # A thread ID is scoped to the authenticated account to prevent cross-user access.
        owner_prefix = f"user_{user['id']}_"
        if request_data.thread_id:
            if not request_data.thread_id.startswith(owner_prefix):
                raise HTTPException(status_code=404, detail="Conversation not found.")
            thread_id = request_data.thread_id
        else:
            thread_id = owner_prefix + uuid.uuid4().hex

        result = run_travel_agent(user_input=request_data.message, thread_id=thread_id)
        return JSONResponse(content={
            "success": True,
            "thread_id": result["thread_id"],
            "answer": result["answer"],
            "flight_results": result["flight_results"],
            "hotel_results": result["hotel_results"],
            "itinerary": result["itinerary"],
            "llm_calls": result["llm_calls"],
        })
    except HTTPException:
        raise
    except Exception:
        logger.exception("Travel planning request failed.")
        return JSONResponse(status_code=500, content={"success": False, "error": "Trip planning failed. Please try again."})


@app.get("/health")
async def health_check(request: Request):
    return {
        "status": "ok",
        "message": "AI Travel Planner API is running",
        "authentication": "ready" if getattr(request.app.state, "auth_ready", False) else "not_configured",
    }


@app.get("/favicon.ico")
async def favicon():
    return JSONResponse(content={})


if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
