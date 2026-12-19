import functools
import http.server
import threading
import time

import pytest

from agents.tutor import web
from agents.tutor.capture import capture, in_scope, is_signin_url, url_slug

P = "/learn/widgets/"


def test_in_scope():
    o = "https://ex.test"
    assert in_scope("https://ex.test/learn/widgets/a/b?x=1#h", o, P, {"vote"}) == "https://ex.test/learn/widgets/a/b"
    assert in_scope("https://ex.test/learn/widgets/a/", o, P, set()) == "https://ex.test/learn/widgets/a"
    assert in_scope("https://ex.test/learn/widgets/vote", o, P, {"vote"}) is None
    assert in_scope("https://ex.test/learn/other/a", o, P, set()) is None
    assert in_scope("https://ex.test/learn/widgetsX/a", o, "/learn/widgets", set()) is None
    assert in_scope("https://ex.test/learn/widgets/a", o, "/learn/widgets", set()) == "https://ex.test/learn/widgets/a"
    assert in_scope("https://evil.test/learn/widgets/a", o, P, set()) is None


def test_url_slug():
    assert url_slug("https://ex.test/learn/widgets/core/rag", P) == "core--rag"
    assert url_slug("https://ex.test/learn/widgets", P) == "index"
    assert url_slug("https://ex.test/learn/widgets/b.html", P) == "b"


def test_is_signin_url():
    assert is_signin_url("https://ex.test/login?next=/x")
    assert is_signin_url("https://ex.test/auth/callback")
    assert is_signin_url("https://ex.test/oauth/authorize?client=x")
    assert not is_signin_url("https://ex.test/learn/x") and not is_signin_url("https://ex.test/authors/x")


def _page(body: str, title: str = "") -> str:
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


class _Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/learn/widgets/r.html":  # an SSO-style hop out of the prefix
            self.send_response(302)
            self.send_header("Location", "/elsewhere/")
            self.end_headers()
            return
        if self.path == "/learn/widgets/slow.html":  # answers after the test's navigation timeout
            time.sleep(4)
            return  # the browser has given up; writing would only raise BrokenPipeError
        super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture
def site(tmp_path):
    widgets = tmp_path / "site" / "learn" / "widgets"
    widgets.mkdir(parents=True)
    (widgets / "a.html").write_text(_page(
        '<main><h1>A: "intro"</h1><p>alpha words</p><a href="b.html">b</a> <a href="../../other.html">o</a>'
        '<a href="gone.html">gone</a></main>', 'A: "intro"'))
    (widgets / "b.html").write_text(_page(
        "<nav>menu</nav><main><h1>B</h1><h2>Gears</h2><p>gear words</p><pre>x = 1</pre>"
        "<ul><li>one</li></ul><table><tr><td>k</td><td>v</td></tr></table></main>", "B | Widgets"))
    (widgets / "c.html").write_text(_page(
        "<header>site chrome</header><article><header><h1>C head</h1></header><p>c words</p>"
        '<a href="b.html">b</a> <a href="b/">b dir</a></article>', "C | Widgets"))
    (widgets / "b").mkdir()
    (widgets / "b" / "index.html").write_text(_page("<main><p>dir b</p></main>"))
    (tmp_path / "site" / "elsewhere").mkdir()
    (tmp_path / "site" / "elsewhere" / "index.html").write_text(_page("<main><p>elsewhere</p></main>"))
    (widgets / "s.html").write_text(_page('<main><p>s words</p><a href="slow.html">slow</a><a href="b.html">b</a></main>'))
    (widgets / "login.html").write_text(_page("<main><p>sign in</p></main>"))
    (widgets / "hi.html").write_text(_page(  # Hello Interview's layout: the lesson is div#markdown inside main
        '<main><div>Get Premium</div><div><div id="markdown"><h1>Lesson</h1><p>lesson words</p>'
        '<div id="quiz-lesson"><h6>Test Your Knowledge</h6><p>Question 1 of 15</p></div></div>'
        "<div>Mark as read</div><div>Posting as Someone</div><p>a comment</p></div><footer>FAQ</footer></main>"))
    (widgets / "busy.html").write_text(_page(  # polls forever, so the network never goes idle
        "<main><h1>Busy</h1><p>busy words</p></main><script>setInterval(() => fetch('/poll.txt'), 100)</script>"))
    (tmp_path / "site" / "poll.txt").write_text("ok")
    (tmp_path / "site" / "other.html").write_text(_page("<main><p>other</p></main>"))
    handler = functools.partial(_Handler, directory=str(tmp_path / "site"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.mark.browser
def test_capture_local_site(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    monkeypatch.setattr("agents.tutor.capture.PAUSE_S", 0)
    out = tmp_path / "out"
    result = capture(f"{site}/learn/widgets/a.html", out, None, set(), False, 50, tmp_path / "profile",
                     wait_for_login=lambda: pytest.fail("no sign-in expected"))
    assert [p.name for p in result.saved] == ["a.md", "b.md"]
    assert sorted(p.name for p in out.glob("*.md")) == sorted(p.name for p in result.saved)
    assert result.skipped == [(f"{site}/learn/widgets/gone.html", "HTTP 404")]
    b = next(p for p in result.saved if p.name.startswith("b")).read_text()
    assert "## Gears" in b and "gear words" in b and "```" in b and "x = 1" in b
    assert "- one" in b and "| k | v |" in b and "menu" not in b
    assert "title: B\n" in b  # the h1, not the "B | Widgets" tab title
    nodes = web.read_nodes(out)
    assert {n.url for n in nodes} == {f"{site}/learn/widgets/a.html", f"{site}/learn/widgets/b.html"}
    assert any(n.path == 'A: "intro"' for n in nodes)  # colon and quotes survive the YAML front matter


@pytest.mark.browser
def test_capture_single_page(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    result = capture(f"{site}/learn/widgets/a.html", tmp_path / "out", None, set(), True, 50, tmp_path / "profile")
    assert len(result.saved) == 1 and result.skipped == []


@pytest.mark.browser
def test_capture_waits_for_login_then_skips_sign_in_page(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    calls = []
    result = capture(f"{site}/learn/widgets/login.html", tmp_path / "out", None, set(), True, 50,
                     tmp_path / "profile", wait_for_login=lambda: calls.append(1))
    assert calls == [1]
    assert result.saved == [] and result.skipped == [(f"{site}/learn/widgets/login.html", "sign-in")]


@pytest.mark.browser
def test_capture_skips_redirect_out_of_scope(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    out = tmp_path / "out"
    result = capture(f"{site}/learn/widgets/r.html", out, None, set(), True, 50, tmp_path / "profile")
    assert result.saved == [] and result.skipped == [(f"{site}/learn/widgets/r.html", "redirected")]
    assert list(out.glob("*.md")) == []


@pytest.mark.browser
def test_capture_keeps_article_header_and_skips_duplicate_slug(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    monkeypatch.setattr("agents.tutor.capture.PAUSE_S", 0)
    result = capture(f"{site}/learn/widgets/c.html", tmp_path / "out", None, set(), False, 50, tmp_path / "profile")
    assert [p.name for p in result.saved] == ["c.md", "b.md"]
    assert result.skipped == [(f"{site}/learn/widgets/b", "duplicate slug")]
    c = result.saved[0].read_text()
    assert "title: C head\n" in c and "c words" in c and "site chrome" not in c
    assert "dir b" not in result.saved[1].read_text()


@pytest.mark.browser
def test_capture_skips_page_that_times_out(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    monkeypatch.setattr("agents.tutor.capture.PAUSE_S", 0)
    monkeypatch.setattr("agents.tutor.capture.NAV_TIMEOUT_MS", 2000)  # networkidle alone needs 500 ms
    result = capture(f"{site}/learn/widgets/s.html", tmp_path / "out", None, set(), False, 50, tmp_path / "profile")
    assert [p.name for p in result.saved] == ["s.md", "b.md"]
    assert result.skipped == [(f"{site}/learn/widgets/slow.html", "timeout")]


@pytest.mark.browser
def test_capture_saves_page_whose_network_never_goes_idle(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    monkeypatch.setattr("agents.tutor.capture.PAUSE_S", 0)
    monkeypatch.setattr("agents.tutor.capture.NAV_TIMEOUT_MS", 2000)
    result = capture(f"{site}/learn/widgets/busy.html", tmp_path / "out", None, set(), True, 50, tmp_path / "profile")
    assert [p.name for p in result.saved] == ["busy.md"] and result.skipped == []
    assert "busy words" in result.saved[0].read_text()


@pytest.mark.browser
def test_capture_keeps_only_the_lesson_body(site, tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_HEADLESS", "1")
    monkeypatch.setattr("agents.tutor.capture.PAUSE_S", 0)
    result = capture(f"{site}/learn/widgets/hi.html", tmp_path / "out", None, set(), True, 50, tmp_path / "profile")
    text = result.saved[0].read_text()
    assert "lesson words" in text and "# Lesson" in text
    for noise in ("Get Premium", "Test Your Knowledge", "Question 1 of 15", "Mark as read", "Posting as", "a comment", "FAQ"):
        assert noise not in text, noise
