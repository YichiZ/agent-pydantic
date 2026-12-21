def test_schema_has_tables(conn):
    tables = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    assert {"conversations", "jobs", "clusters"} <= tables
    assert conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone()
