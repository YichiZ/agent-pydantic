import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/chat_topic_clustering")
EMBED_MODEL = "openai:text-embedding-3-small"
LABEL_MODEL = "openai-codex:gpt-6.1-terra"
CLUSTER_K = 40
LABEL_CONCURRENCY = 4
MAX_ATTEMPTS = 5
EMBED_MAX_CHARS = 24_000  # cheap pre-trim before tokenizing
EMBED_MAX_TOKENS = 8_000  # text-embedding-3-small accepts 8,192
PREVIEW_CHARS = 500  # previews sent to the labeler and returned by /search
MAX_TEXT_CHARS = 100_000  # one message
DATA_DIR = Path(__file__).resolve().parent / "data"  # gitignored
