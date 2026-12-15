import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5434/book_study")
EMBED_MODEL = "openai:text-embedding-3-small"
CHAT_MODEL = "openai-codex:gpt-6.1-terra"
EMBED_DIM = 1536  # text-embedding-3-small; must match vector(1536) in schema.sql
