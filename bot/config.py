import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.environ["BOT_TOKEN"]
ADMIN_IDS: list[int] = [int(x.strip()) for x in os.environ["ADMIN_IDS"].split(",")]
ADMIN_CHAT_ID: int = int(os.environ["ADMIN_CHAT_ID"])
CHANNEL_ID: int = int(os.environ["CHANNEL_ID"])
DATABASE_URL: str = os.environ["DATABASE_URL"]

SUBSCRIPTION_PRICE: str = os.getenv("SUBSCRIPTION_PRICE", "990")
SUBSCRIPTION_CURRENCY: str = os.getenv("SUBSCRIPTION_CURRENCY", "руб.")
SUBSCRIPTION_DAYS: int = int(os.getenv("SUBSCRIPTION_DAYS", "30"))

PAYMENT_DETAILS: str = os.getenv(
    "PAYMENT_DETAILS",
    "Карта: 1234 5678 9012 3456 (Иван И.)"
)

SCREENSHOTS_DIR: str = "payment_screenshots"
LOG_FILE: str = "bot.log"
