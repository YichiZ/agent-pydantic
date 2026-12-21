import warnings

import logfire
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel

from agents.tutor import server


def test_tracing_without_env_is_silent(monkeypatch, tmp_path, capsys):
    # CI and tests: no LOGFIRE_TOKEN, no relay, no .logfire/ credentials. Nothing may raise, warn, print or send.
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.delenv("LOGFIRE_RELAY_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            server.trace_to_logfire()
            Agent(TestModel()).run_sync("hello")
    finally:
        Agent.instrument_all(False)  # instrumentation is global; leave the other tests as they were
    assert capsys.readouterr() == ("", "")


def test_tracing_through_the_relay_exports_to_its_traces_path(monkeypatch):
    monkeypatch.setenv("LOGFIRE_TOKEN", "pylf_v1_us_test")
    monkeypatch.setenv("LOGFIRE_RELAY_URL", "https://ref.supabase.co/functions/v1/otel-relay/")
    exporters, calls = [], []
    monkeypatch.setattr(server, "OTLPSpanExporter", lambda **kw: exporters.append(kw) or object())
    monkeypatch.setattr(server, "BatchSpanProcessor", lambda exporter: ("batch", exporter))
    monkeypatch.setattr(logfire, "configure", lambda **kw: calls.append(kw))  # no exporter is registered or run
    monkeypatch.setattr(logfire, "instrument_pydantic_ai", lambda: None)
    server.trace_to_logfire()
    [kw] = calls
    assert kw["send_to_logfire"] is False and kw["service_name"] == "tutor" and kw["console"] is False
    [(kind, _)] = kw["additional_span_processors"]
    assert kind == "batch"
    assert exporters == [{"endpoint": "https://ref.supabase.co/functions/v1/otel-relay/v1/traces",
                          "headers": {"Authorization": "pylf_v1_us_test"}}]
