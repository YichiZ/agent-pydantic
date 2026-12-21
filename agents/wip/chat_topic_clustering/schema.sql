CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS conversations (id text PRIMARY KEY, user_id text, preview text, message_count int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  embedding vector(1536), cluster_id int);
CREATE TABLE IF NOT EXISTS jobs (conversation_id text PRIMARY KEY REFERENCES conversations(id), status text NOT NULL,
  version int NOT NULL DEFAULT 1, attempts int NOT NULL DEFAULT 0, run_at timestamptz NOT NULL DEFAULT now(), last_error text);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs (run_at) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS clusters (id int PRIMARY KEY, topic text NOT NULL, brands text[] NOT NULL, sentiment text NOT NULL,
  size int NOT NULL, centroid vector(1536), labeled_at timestamptz NOT NULL DEFAULT now());
