# ✈️ TripMate AI – Multi-Agent AI Travel Planner

TripMate AI is an AI-powered travel planning application designed to simplify trip planning using **Artificial Intelligence and Multi-Agent Systems**. It uses LangGraph to coordinate specialized AI agents that help users explore flights, hotels, and travel itineraries.

The application provides a centralized platform where users can plan trips, manage saved travel plans, search for flights, and manage flight bookings.

## 🚀 Features

- **AI-Based Travel Planning:** Generate personalized travel plans using natural language prompts.
- **Multi-Agent Architecture:** Uses LangGraph to coordinate multiple specialized AI agents.
- **Flight Search:** Search available flight offers using the Duffel API.
- **Hotel Recommendations:** Generate hotel-related recommendations through the AI workflow.
- **Smart Itinerary Generation:** Create structured travel itineraries based on user requirements.
- **User Authentication:** Secure registration and login functionality.
- **Saved Trips:** Save, view, and manage previously generated travel plans.
- **Flight Booking Integration:** Retrieve flight offers, confirm fares, and create flight orders.
- **Booking History:** Maintain flight booking records associated with user accounts.
- **Database Integration:** Store user information, trips, and flight records using PostgreSQL.

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| Backend Framework | FastAPI |
| AI Framework | LangChain |
| Multi-Agent Orchestration | LangGraph |
| LLM Provider | Groq |
| Search Integration | Tavily API |
| Flight API | Duffel API |
| Database | PostgreSQL |
| Database Driver | Psycopg |
| Authentication | JWT |
| Password Hashing | Argon2 |
| Frontend | HTML, CSS, JavaScript |
| Template Engine | Jinja2 |
| Testing | Pytest, HTTPX |

## 🧠 Multi-Agent Architecture

TripMate AI uses a multi-agent workflow powered by LangGraph.

The workflow consists of four main agents:

1. **Flight Agent:** Handles flight-related information and search.
2. **Hotel Agent:** Generates hotel-related recommendations.
3. **Itinerary Agent:** Creates travel schedules and destination activities.
4. **Final Agent:** Combines the outputs into a consolidated travel response.

### Workflow Diagram

\`\`\`mermaid
flowchart TD
    A[User Travel Request] --> B[Flight Agent]
    B --> C[Hotel Agent]
    C --> D[Itinerary Agent]
    D --> E[Final Agent]
    E --> F[Complete Travel Plan]
\`\`\`

## 📂 Project Structure

\`\`\`text
TripMate_AI/
│
├── app.py                 # FastAPI application and API routes
├── backend.py             # LangGraph multi-agent workflow
├── auth.py                # Authentication functionality
├── trip_store.py          # Saved trip management
├── flight_store.py        # Flight and booking management
├── duffel_client.py       # Duffel API integration
│
├── templates/             # HTML templates
├── static/                # CSS, JavaScript and static files
├── tools/                 # Supporting tools and integrations
├── tests/                 # Automated test cases
│
├── db_test.py             # Database testing utility
├── test.py                # Additional test utility
├── requirements.txt       # Python dependencies
├── .gitignore
└── LICENSE
\`\`\`

## ⚙️ Installation and Setup

### 1. Clone the Repository

\`\`\`bash
git clone https://github.com/Aayush-0409/TripMate_AI.git
\`\`\`

### 2. Navigate to the Project Directory

\`\`\`bash
cd TripMate_AI
\`\`\`

### 3. Create a Virtual Environment

**Windows:**

\`\`\`bash
python -m venv venv
venv\\Scripts\\activate
\`\`\`

**Linux / macOS:**

\`\`\`bash
python3 -m venv venv
source venv/bin/activate
\`\`\`

### 4. Install Dependencies

\`\`\`bash
pip install -r requirements.txt
\`\`\`

### 5. Configure Environment Variables

Create a `.env` file in the root directory.

Add the following configuration:

\`\`\`env
DATABASE_URL=your_postgresql_database_url

JWT_SECRET_KEY=your_secret_key

GROQ_API_KEY=your_groq_api_key

TAVILY_API_KEY=your_tavily_api_key

DUFFEL_ACCESS_TOKEN=your_duffel_access_token
\`\`\`

Replace the example values with your actual credentials.

**Important:** Never upload your `.env` file or expose API keys and database credentials on GitHub.

### 6. Run the Application

Start the FastAPI server:

\`\`\`bash
uvicorn app:app --reload
\`\`\`

### 7. Open the Application

Open your browser and visit:

**Application:**
\`http://127.0.0.1:8000\`

**API Documentation:**
\`http://127.0.0.1:8000/docs\`

## 🗄️ Database

TripMate AI uses PostgreSQL for persistent data storage.

The database manages:

- User authentication information.
- Saved travel plans.
- Flight offers and fare quotes.
- Flight booking records.
- User-specific travel information.

## ✈️ Flight API Integration

The application integrates with the Duffel API to support flight-related operations.

Key operations include:

- Searching flight offers.
- Retrieving selected flight offer details.
- Confirming flight fares.
- Creating flight orders.
- Retrieving flight order information.

Flight-related functionality requires a valid Duffel API access token.

## 🔐 Security

The application incorporates the following security mechanisms:

- JWT-based user authentication.
- Argon2 password hashing.
- Secure cookie-based authentication.
- CSRF protection for authenticated state-changing requests.
- User-specific access to saved trips and booking records.
- Environment variables for sensitive configuration.

## 🧪 Running Tests

To execute the automated tests, run:

\`\`\`bash
pytest
\`\`\`

## 🔮 Future Enhancements

- Interactive maps and route visualization.
- Weather-based travel recommendations.
- Advanced trip budget estimation.
- Personalized destination recommendations.
- Expanded hotel booking integrations.
- Improved itinerary customization.
- Additional AI-powered travel services.

## 👨‍💻 Developer

**Aayush Mehta**

GitHub: [Aayush-0409](https://github.com/Aayush-0409)

Project Repository: [TripMate AI](https://github.com/Aayush-0409/TripMate_AI)

## 📄 License

Refer to the [LICENSE](LICENSE) file in this repository for licensing information.

---

**TripMate AI – Plan Smarter, Travel Better! ✈️**
