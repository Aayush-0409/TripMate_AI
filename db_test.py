
import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

try:
    conn = psycopg.connect(
        DATABASE_URL,
        connect_timeout=15
    )

    print("Database Connected Successfully!")

    cursor = conn.cursor()
    cursor.execute("SELECT current_database();")

    print("Database Name:", cursor.fetchone()[0])

    cursor.close()
    conn.close()

except Exception as e:
    print("Database Connection Failed:")
    print(e)
