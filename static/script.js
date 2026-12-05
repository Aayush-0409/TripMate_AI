/* TripMate AI — authenticated frontend. Access JWT remains in an HttpOnly cookie. */
const chatArea = document.getElementById("chat-area");
const welcome = document.getElementById("welcome-screen");
const form = document.getElementById("travel-form");
const input = document.getElementById("user-input");
const sendBtn = document.getElementById("send-btn");
const sendIcon = sendBtn.querySelector(".send-icon");
const sendLoader = sendBtn.querySelector(".send-loader");
const charCount = document.getElementById("char-count");
const newChatBtn = document.getElementById("new-chat-btn");
const cards = document.querySelectorAll(".suggestion-card");
const authScreen = document.getElementById("auth-screen");
const appShell = document.querySelector(".app-shell");
const loginForm = document.getElementById("login-form");
const registerForm = document.getElementById("register-form");
const authMessage = document.getElementById("auth-message");
const currentUser = document.getElementById("current-user");

let threadId = null;
let busy = false;
let signedIn = false;
let activeUser = null;

function csrfToken() {
    const item = document.cookie.split(";").map(v => v.trim()).find(v => v.startsWith("tripmate_csrf="));
    return item ? decodeURIComponent(item.substring("tripmate_csrf=".length)) : "";
}

async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.method && !["GET", "HEAD"].includes(options.method.toUpperCase())) {
        const token = csrfToken();
        if (token) headers.set("X-CSRF-Token", token);
    }
    return fetch(url, { ...options, headers, credentials: "same-origin" });
}

function setAuthMessage(message, success = false) {
    authMessage.textContent = message || "";
    authMessage.classList.toggle("success", success);
}

// FastAPI/Pydantic may return `detail` as an array of validation objects.
// Converting that array directly to a string produces the unhelpful
// `[object Object]` message, so extract each human-readable `msg` instead.
function apiErrorMessage(data, fallback = "Something went wrong. Please try again.") {
    const detail = data?.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail)) {
        const messages = detail
            .map(item => {
                if (typeof item === "string") return item;
                const message = item?.msg || item?.message;
                const field = Array.isArray(item?.loc) ? item.loc.filter(part => part !== "body").join(" → ") : "";
                return message ? (field ? `${field}: ${message}` : message) : "";
            })
            .filter(Boolean);
        if (messages.length) return messages.join("; ");
    }
    if (typeof data?.error === "string" && data.error.trim()) return data.error;
    if (typeof data?.message === "string" && data.message.trim()) return data.message;
    return fallback;
}

function showAuth(mode = "login") {
    signedIn = false;
    appShell.classList.remove("authenticated");
    authScreen.hidden = false;
    switchAuthMode(mode);
}

function showApp(user) {
    signedIn = true;
    activeUser = user;
    authScreen.hidden = true;
    appShell.classList.add("authenticated");
    currentUser.textContent = user.full_name || user.email;
    currentUser.title = user.email;
    setAuthMessage("");
}

function switchAuthMode(mode) {
    const isRegister = mode === "register";
    loginForm.hidden = isRegister;
    registerForm.hidden = !isRegister;
    document.getElementById("show-login").classList.toggle("active", !isRegister);
    document.getElementById("show-register").classList.toggle("active", isRegister);
    setAuthMessage("");
}

document.getElementById("show-login").addEventListener("click", () => switchAuthMode("login"));
document.getElementById("show-register").addEventListener("click", () => switchAuthMode("register"));

async function checkSession() {
    try {
        const response = await apiFetch("/api/auth/me");
        const data = await response.json();
        if (response.ok && data.success) showApp(data.user);
        else showAuth("login");
        if (response.status === 503) setAuthMessage(apiErrorMessage(data, "Authentication is not configured."));
    } catch (error) {
        showAuth("login");
        setAuthMessage("Cannot connect to TripMate AI. Check the server and refresh.");
    }
}

loginForm.addEventListener("submit", async event => {
    event.preventDefault();
    const button = loginForm.querySelector("button[type=submit]");
    button.disabled = true;
    setAuthMessage("Signing in…");
    try {
        const response = await fetch("/api/auth/login", {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                email: document.getElementById("login-email").value,
                password: document.getElementById("login-password").value
            })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Sign in failed."));
        loginForm.reset();
        threadId = null;
        showApp(data.user);
    } catch (error) { setAuthMessage(error.message); }
    finally { button.disabled = false; }
});

registerForm.addEventListener("submit", async event => {
    event.preventDefault();
    const button = registerForm.querySelector("button[type=submit]");
    button.disabled = true;
    setAuthMessage("Creating your account…");
    try {
        const response = await fetch("/api/auth/register", {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                full_name: document.getElementById("register-name").value,
                email: document.getElementById("register-email").value,
                password: document.getElementById("register-password").value
            })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Registration failed."));
        registerForm.reset();
        threadId = null;
        showApp(data.user);
    } catch (error) { setAuthMessage(error.message); }
    finally { button.disabled = false; }
});

document.getElementById("logout-btn").addEventListener("click", async () => {
    try { await apiFetch("/api/auth/logout", { method: "POST" }); }
    finally {
        threadId = null;
        chatArea.innerHTML = "";
        showAuth("login");
    }
});

input.addEventListener("input", () => { charCount.textContent = `${input.value.length}/500`; });
cards.forEach(card => card.addEventListener("click", () => {
    if (!busy && signedIn) { input.value = card.dataset.query; charCount.textContent = `${input.value.length}/500`; send(); }
}));
newChatBtn.addEventListener("click", () => {
    threadId = null;
    chatArea.innerHTML = "";
    welcome.style.display = "";
    welcome.style.opacity = "1";
    welcome.style.transform = "translateY(0)";
    input.value = "";
    charCount.textContent = "0/500";
});
form.addEventListener("submit", event => { event.preventDefault(); send(); });

async function send() {
    const msg = input.value.trim();
    if (!msg || busy || !signedIn) return;
    setLoading(true); hideWelcome(); addUser(msg);
    input.value = ""; charCount.textContent = "0/500";
    const typing = addTyping();
    try {
        const response = await apiFetch("/api/travel", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: msg, thread_id: threadId })
        });
        const data = await response.json();
        typing.remove();
        if (response.status === 401) {
            addError("Your session expired. Please sign in again.");
            showAuth("login");
            return;
        }
        if (!response.ok || !data.success) throw new Error(apiErrorMessage(data, "Trip planning failed."));
        threadId = data.thread_id;
        addAI(data, msg);
    } catch (error) {
        typing.remove(); addError(error.message || "Network error. Check your connection.");
    } finally { setLoading(false); scroll(); }
}

function setLoading(on) {
    busy = on; sendBtn.disabled = on; sendIcon.hidden = on; sendLoader.hidden = !on; input.disabled = on;
}
function hideWelcome() {
    if (!welcome) return;
    welcome.style.transition = "opacity .3s, transform .3s";
    welcome.style.opacity = "0"; welcome.style.transform = "translateY(-8px)";
    setTimeout(() => { welcome.style.display = "none"; }, 300);
}
function scroll() {
    const main = document.getElementById("main-content");
    setTimeout(() => main.scrollTo({ top: main.scrollHeight, behavior: "smooth" }), 80);
}
function now() { return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
function addUser(text) {
    const element = document.createElement("div"); element.className = "message message-user";
    element.innerHTML = `<div class="msg-avatar">You</div><div class="msg-body"><div class="msg-meta"><span>${now()}</span></div><div class="msg-bubble">${esc(text)}</div></div>`;
    chatArea.appendChild(element); scroll();
}
function addAI(data, userQuery = "") {
    const element = document.createElement("div"); element.className = "message message-ai";
    const sections = [];
    if (data.answer) sections.push(sec("✨", "Trip Summary", fmt(data.answer), true));
    if (data.flight_results) sections.push(sec("✈️", "Flight Information", fmt(data.flight_results), false));
    if (data.hotel_results) sections.push(sec("🏨", "Hotel Suggestions", fmt(data.hotel_results), false));
    if (data.itinerary) sections.push(sec("📅", "Day-by-Day Itinerary", fmt(data.itinerary), false));
    element.innerHTML = `<div class="msg-avatar">AI</div><div class="msg-body"><div class="msg-meta"><span>TripMate AI</span><span>${now()}</span></div><div class="msg-bubble"><div class="response-sections">${sections.join("")}</div><div class="stats-row"><span class="stat-chip">🤖 LLM Calls: <span class="stat-val">${data.llm_calls || 0}</span></span><span class="stat-chip">🧵 Thread: <span class="stat-val">${data.thread_id ? data.thread_id.slice(0, 10) + "…" : "—"}</span></span></div><button class="save-trip-btn" type="button">☆ Save this trip</button></div></div>`;
    element.querySelector(".save-trip-btn").addEventListener("click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        button.textContent = "Saving…";
        try {
            const response = await apiFetch("/api/trips", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: userQuery.trim().length >= 2 ? userQuery.slice(0, 116) : "My trip", user_query: userQuery, thread_id: data.thread_id, result: { answer: data.answer, flight_results: data.flight_results, hotel_results: data.hotel_results, itinerary: data.itinerary, llm_calls: data.llm_calls } }) });
            const payload = await response.json();
            if (!response.ok) throw new Error(apiErrorMessage(payload, "Could not save this trip."));
            button.textContent = "✓ Saved";
        } catch (error) { button.disabled = false; button.textContent = "☆ Save this trip"; addError(error.message); }
    });
    chatArea.appendChild(element);
    element.querySelectorAll(".sect-head").forEach(head => head.addEventListener("click", () => {
        head.nextElementSibling.classList.toggle("show"); head.querySelector(".sect-chevron").classList.toggle("open");
    }));
    scroll();
}
function sec(icon, title, content, open) {
    return `<div class="resp-section"><div class="sect-head"><span class="sect-icon">${icon}</span><span class="sect-title">${title}</span><span class="sect-chevron ${open ? "open" : ""}">▼</span></div><div class="sect-body ${open ? "show" : ""}">${content}</div></div>`;
}
function addTyping() {
    const element = document.createElement("div"); element.className = "typing-row";
    element.innerHTML = `<div class="msg-avatar" style="background:var(--grad);color:#fff;width:32px;height:32px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:.7rem;font-weight:700">AI</div><div class="typing-bubble"><div class="typing-dots"><span></span><span></span><span></span></div><span class="typing-label">Planning your trip…</span></div>`;
    chatArea.appendChild(element); scroll(); return element;
}
function addError(message) {
    const element = document.createElement("div"); element.className = "message message-ai";
    element.innerHTML = `<div class="msg-avatar" style="background:linear-gradient(135deg,#dc2626,#b91c1c)">!</div><div class="msg-body"><div class="msg-meta"><span>Error</span><span>${now()}</span></div><div class="msg-bubble" style="border-color:rgba(220,38,38,.25)"><strong style="color:#fca5a5">Something went wrong</strong><br/>${esc(message)}</div></div>`;
    chatArea.appendChild(element); scroll();
}
function fmt(value) {
    if (!value) return "";
    let html = esc(value);
    html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/^### (.+)$/gm, "<h4>$1</h4>");
    html = html.replace(/^## (.+)$/gm, "<h3>$1</h3>");
    html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    return html.replace(/\n/g, "<br/>");
}
function esc(value) { const node = document.createElement("div"); node.textContent = value; return node.innerHTML; }


// Phase 2: account profile and saved trip management.
const tripsDialog = document.getElementById("trips-dialog");
const profileDialog = document.getElementById("profile-dialog");

document.getElementById("my-trips-btn").addEventListener("click", loadTrips);
document.getElementById("profile-btn").addEventListener("click", openProfile);
document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => document.getElementById(button.dataset.close).close()));

async function loadTrips() {
    const list = document.getElementById("trips-list");
    list.innerHTML = '<p class="dialog-muted">Loading saved trips…</p>';
    tripsDialog.showModal();
    try {
        const response = await apiFetch("/api/trips");
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not load trips."));
        if (!data.trips.length) { list.innerHTML = '<p class="dialog-muted">No saved trips yet. Generate a travel plan and select “Save this trip”.</p>'; return; }
        list.innerHTML = data.trips.map(trip => `<article class="trip-item"><button class="trip-open" data-trip-id="${esc(trip.id)}"><strong>${esc(trip.title)}</strong><span>${esc(trip.user_query)}</span><small>${new Date(trip.created_at).toLocaleString()}</small></button><button class="trip-delete" data-delete-id="${esc(trip.id)}" aria-label="Delete trip">Delete</button></article>`).join("");
        list.querySelectorAll("[data-trip-id]").forEach(button => button.addEventListener("click", () => openSavedTrip(button.dataset.tripId)));
        list.querySelectorAll("[data-delete-id]").forEach(button => button.addEventListener("click", () => removeSavedTrip(button.dataset.deleteId)));
    } catch (error) { list.textContent = error.message; }
}

async function openSavedTrip(id) {
    try {
        const response = await apiFetch(`/api/trips/${encodeURIComponent(id)}`);
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not open this trip."));
        tripsDialog.close();
        chatArea.innerHTML = "";
        welcome.style.display = "none";
        threadId = data.trip.thread_id || null;
        addUser(data.trip.user_query);
        addAI({ ...data.trip.result, thread_id: data.trip.thread_id }, data.trip.user_query);
    } catch (error) { addError(error.message); }
}

async function removeSavedTrip(id) {
    if (!confirm("Delete this saved trip? This cannot be undone.")) return;
    try {
        const response = await apiFetch(`/api/trips/${encodeURIComponent(id)}`, { method: "DELETE" });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not delete this trip."));
        loadTrips();
    } catch (error) { alert(error.message); }
}

async function openProfile() {
    try {
        const response = await apiFetch("/api/profile");
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not load profile."));
        activeUser = data.user;
        document.getElementById("profile-name").value = data.user.full_name;
        document.getElementById("profile-email").value = data.user.email;
        document.getElementById("profile-message").textContent = "";
        profileDialog.showModal();
    } catch (error) { addError(error.message); }
}

document.getElementById("profile-form").addEventListener("submit", async event => {
    event.preventDefault();
    const message = document.getElementById("profile-message");
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    try {
        const response = await apiFetch("/api/profile", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ full_name: document.getElementById("profile-name").value }) });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not update profile."));
        activeUser = data.user;
        currentUser.textContent = data.user.full_name;
        currentUser.title = data.user.email;
        message.textContent = "Profile updated successfully.";
        message.classList.add("success");
    } catch (error) { message.textContent = error.message; message.classList.remove("success"); }
    finally { button.disabled = false; }
});

checkSession();

// Phase 3: Duffel flight search and test booking.
const flightDialog = document.getElementById("flight-dialog");
const flightHistoryDialog = document.getElementById("flight-history-dialog");
let activeFlightQuote = null;
let activeFlightPassengerCount = 1;

function flightMessage(text, isError = false) {
    const node = document.getElementById("flight-message");
    node.textContent = text || "";
    node.classList.toggle("flight-error", isError);
}

function localDateString(dateValue) {
    const d = new Date(dateValue);
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${year}-${month}-${day}`;
}

function money(value, currency) {
    const amount = Number(value);
    if (!Number.isFinite(amount)) return `${value || "—"} ${currency || ""}`;
    try { return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "INR" }).format(amount); }
    catch { return `${currency || ""} ${amount.toFixed(2)}`; }
}

function flightDateTime(value) {
    if (!value) return "—";
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

document.getElementById("flight-booking-btn").addEventListener("click", async () => {
    if (!flightDialog.open) flightDialog.showModal();
    flightMessage("");
    document.getElementById("flight-results").innerHTML = "";
    document.getElementById("flight-passenger-form").hidden = true;
    document.getElementById("flight-booking-confirmation").hidden = true;
    const today = localDateString(new Date());
    document.getElementById("flight-departure").min = today;
    document.getElementById("flight-return").min = today;
    try {
        const response = await apiFetch("/api/flights/config");
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not check Duffel configuration."));
        if (!data.configured) flightMessage("Add DUFFEL_ACCESS_TOKEN to .env, then restart the app.", true);
        else flightMessage(`Duffel ${data.environment} environment is ready. Search results and bookings use the selected environment.`);
    } catch (error) { flightMessage(error.message, true); }
});

document.getElementById("flight-search-form").addEventListener("submit", async event => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button[type=submit]");
    const results = document.getElementById("flight-results");
    results.innerHTML = "";
    document.getElementById("flight-passenger-form").hidden = true;
    document.getElementById("flight-booking-confirmation").hidden = true;
    button.disabled = true;
    flightMessage("Searching Duffel flight offers…");
    const payload = {
        origin: document.getElementById("flight-origin").value.trim().toUpperCase(),
        destination: document.getElementById("flight-destination").value.trim().toUpperCase(),
        departure_date: document.getElementById("flight-departure").value,
        return_date: document.getElementById("flight-return").value || null,
        adults: Number(document.getElementById("flight-adults").value),
        currency: document.getElementById("flight-currency").value.trim().toUpperCase()
    };
    try {
        const response = await apiFetch("/api/flights/search", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Flight search failed."));
        if (!data.flights.length) { flightMessage("No flight offers found. Try other dates or airports."); return; }
        flightMessage(`${data.count} flight offer(s) found. Prices can change until confirmed.`);
        results.innerHTML = data.flights.map((flight, index) => {
            const legs = flight.itineraries.map((itinerary, legIndex) => {
                const segments = itinerary.segments.map(segment => `
                    <div class="flight-segment">
                        <strong>${esc(segment.flight_number || segment.carrier)}</strong>
                        <span>${esc(segment.departure_airport)} → ${esc(segment.arrival_airport)}</span>
                        <small>${esc(flightDateTime(segment.departure_at))} – ${esc(flightDateTime(segment.arrival_at))}</small>
                    </div>`).join("");
                return `<div class="flight-leg"><b>${legIndex === 0 ? "Outbound" : "Return"}</b>${segments}</div>`;
            }).join("");
            return `<article class="flight-card"><div class="flight-card-top"><div><strong>Option ${index + 1}</strong><small>${esc((flight.validating_airline_codes || []).join(", ") || "Airline details")}</small></div><strong class="flight-price">${esc(money(flight.price, flight.currency))}</strong></div>${legs}<div class="flight-card-bottom"><span>${flight.number_of_stops === 0 ? "Non-stop" : `${flight.number_of_stops} stop(s)`}</span><button class="nav-action-btn" type="button" data-price-offer="${esc(flight.offer_ref)}">Confirm fare</button></div></article>`;
        }).join("");
        results.querySelectorAll("[data-price-offer]").forEach(button => button.addEventListener("click", () => confirmFlightPrice(button.dataset.priceOffer, button)));
    } catch (error) { flightMessage(error.message, true); }
    finally { button.disabled = false; }
});

async function confirmFlightPrice(offerRef, button) {
    button.disabled = true;
    button.textContent = "Confirming…";
    flightMessage("Rechecking the selected Duffel offer…");
    try {
        const response = await apiFetch("/api/flights/price", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ offer_ref: offerRef })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not confirm this fare."));
        activeFlightQuote = data.quote_id;
        activeFlightPassengerCount = data.traveler_count;
        document.getElementById("flight-quote-summary").textContent = `Confirmed fare: ${money(data.price, data.currency)}. Quote expires in approximately ${data.expires_in_minutes} minutes.`;
        const fields = document.getElementById("passenger-fields");
        fields.innerHTML = Array.from({ length: activeFlightPassengerCount }, (_, index) => `
            <fieldset class="passenger-fieldset"><legend>Passenger ${index + 1}</legend>
                <div class="flight-form-grid">
                    <label>First name<input name="first_name" maxlength="60" autocomplete="given-name" required /></label>
                    <label>Last name<input name="last_name" maxlength="60" autocomplete="family-name" required /></label>
                    <label>Date of birth<input name="date_of_birth" type="date" required /></label>
                    <label>Gender<select name="gender" required><option value="">Select</option><option value="MALE">Male</option><option value="FEMALE">Female</option></select></label>
                    <label>Email<input name="email" type="email" maxlength="254" required /></label>
                    <label>Country calling code<input name="country_calling_code" value="91" maxlength="4" required /></label>
                    <label>Mobile number<input name="phone_number" type="tel" maxlength="20" required /></label>
                </div>
            </fieldset>`).join("");
        document.getElementById("flight-passenger-form").hidden = false;
        document.getElementById("flight-booking-confirmation").hidden = true;
        flightMessage("Fare confirmed. Enter passenger details to create a test booking.");
        document.getElementById("flight-passenger-form").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) { flightMessage(error.message, true); }
    finally { button.disabled = false; button.textContent = "Confirm fare"; }
}

document.getElementById("flight-passenger-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (!activeFlightQuote) { flightMessage("Confirm a flight fare before booking.", true); return; }
    const formNode = event.currentTarget;
    const button = formNode.querySelector("button[type=submit]");
    button.disabled = true;
    button.textContent = "Creating test booking…";
    const groups = [...document.querySelectorAll(".passenger-fieldset")];
    const passengers = groups.map(group => Object.fromEntries(new FormData(group).entries()));
    try {
        const response = await apiFetch("/api/flights/book", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ quote_id: activeFlightQuote, passengers })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Flight order creation failed."));
        const booking = data.booking;
        const confirmation = document.getElementById("flight-booking-confirmation");
        confirmation.hidden = false;
        confirmation.innerHTML = `<h3>Test flight order created</h3><p><b>Order ID:</b> ${esc(booking.amadeus_order_id)}</p><p><b>Provider reference:</b> ${esc(booking.pnr || "Not returned")}</p><p><b>Route:</b> ${esc(booking.origin)} → ${esc(booking.destination)}</p><p><b>Amount:</b> ${esc(money(booking.total_amount, booking.currency))}</p><p class="flight-warning">${esc(booking.notice)}</p>`;
        flightMessage("Your test order was saved to your TripMate account.");
        formNode.hidden = true;
        activeFlightQuote = null;
    } catch (error) { flightMessage(error.message, true); }
    finally { button.disabled = false; button.textContent = "Create test booking"; }
});

document.getElementById("flight-bookings-btn").addEventListener("click", loadFlightBookings);

async function loadFlightBookings() {
    const list = document.getElementById("flight-booking-list");
    list.textContent = "Loading flight bookings…";
    if (!flightHistoryDialog.open) flightHistoryDialog.showModal();
    try {
        const response = await apiFetch("/api/flights/bookings");
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not load flight bookings."));
        if (!data.bookings.length) { list.innerHTML = '<p class="dialog-muted">No flight orders yet. Search for flights to get started.</p>'; return; }
        list.innerHTML = data.bookings.map(booking => `<article class="trip-item"><div class="trip-open"><strong>${esc(booking.origin)} → ${esc(booking.destination)}</strong><span>${esc(booking.departure_date)} · ${esc(money(booking.total_amount, booking.currency))}</span><small>Order ${esc(booking.amadeus_order_id)} · ${esc(booking.pnr || "No PNR")} · ${esc(booking.status)}</small></div><button class="nav-action-btn" data-flight-detail="${esc(booking.id)}" type="button">Refresh</button></article>`).join("");
        list.querySelectorAll("[data-flight-detail]").forEach(button => button.addEventListener("click", () => refreshFlightBooking(button.dataset.flightDetail, button)));
    } catch (error) { list.textContent = error.message; }
}

async function refreshFlightBooking(id, button) {
    button.disabled = true;
    button.textContent = "Loading…";
    try {
        const response = await apiFetch(`/api/flights/bookings/${encodeURIComponent(id)}`);
        const data = await response.json();
        if (!response.ok) throw new Error(apiErrorMessage(data, "Could not retrieve booking."));
        alert(`Duffel order retrieved.\nOrder: ${data.booking.amadeus_order_id}\nPNR: ${data.booking.pnr || "Not returned"}\n\n${data.booking.notice || ""}`);
        await loadFlightBookings();
    } catch (error) { alert(error.message); }
    finally { button.disabled = false; button.textContent = "Refresh"; }
}
