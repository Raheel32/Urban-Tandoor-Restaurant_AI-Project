"""Settings, read once from environment variables / the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
JSON_DIR = ROOT / "data" / "json"

MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
MONGODB_DB = os.getenv("MONGODB_DB", "urban_tandoor")

EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "gemini").lower()      # gemini | fake
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "768"))
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "20"))
EMBED_SLEEP_SECONDS = float(os.getenv("EMBED_SLEEP_SECONDS", "1.0"))

VECTOR_SEARCH_MODE = os.getenv("VECTOR_SEARCH_MODE", "auto").lower()         # auto | atlas | python
VECTOR_INDEX_NAME = "documents_vector_index"
AUTO_REINDEX = os.getenv("AUTO_REINDEX", "true").lower() in ("1", "true", "yes")

# ---- chatbot ----
GEMINI_CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
CHAT_MAX_TURNS = int(os.getenv("CHAT_MAX_TURNS", "10"))        # conversation turns kept as context
CHAT_MAX_STEPS = int(os.getenv("CHAT_MAX_STEPS", "6"))         # tool-calling rounds allowed per question
CHAT_MAX_INPUT_CHARS = int(os.getenv("CHAT_MAX_INPUT_CHARS", "600"))
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "low").lower()   # low | medium | high | "" (model default); Gemini 3 only
CHAT_TIMEOUT_SECONDS = int(os.getenv("CHAT_TIMEOUT_SECONDS", "20"))

# ---- saved chat sessions ----
CHAT_PERSIST_SESSIONS = os.getenv("CHAT_PERSIST_SESSIONS", "true").lower() in ("1", "true", "yes")
CHAT_SESSION_TTL_HOURS = float(os.getenv("CHAT_SESSION_TTL_HOURS", "24"))     # sliding: counted from the last message
CHAT_TRANSCRIPT_MESSAGES = int(os.getenv("CHAT_TRANSCRIPT_MESSAGES", "40"))   # messages kept per session (20 exchanges)

# ---- assistant persona & product pictures ----
ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "Urban Tandoor Concierge")
IMAGE_COLLECTION = "menu_images"
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1")
IMAGE_COST_USD = float(os.getenv("IMAGE_COST_USD", "0.034"))             # per picture; only used for the estimate shown before generating
IMAGE_SLEEP_SECONDS = float(os.getenv("IMAGE_SLEEP_SECONDS", "2.0"))     # pause between generation calls
IMAGE_TIMEOUT_SECONDS = int(os.getenv("IMAGE_TIMEOUT_SECONDS", "90"))
SHOW_IMAGES = os.getenv("SHOW_IMAGES", "true").lower() in ("1", "true", "yes")
