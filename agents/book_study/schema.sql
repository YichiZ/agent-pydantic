CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (id serial PRIMARY KEY, node_path text NOT NULL, section_path text NOT NULL,
  chapter text NOT NULL, ord int NOT NULL, page_start int NOT NULL, page_end int NOT NULL, text text NOT NULL,
  embedding vector(1536) NOT NULL, tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS attempts (id serial PRIMARY KEY, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- No vector index: ~1,500 rows, an exact scan is fast.
