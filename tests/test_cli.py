import httpx
import pytest

import main


@pytest.mark.parametrize(
    "argv",
    [
        ["--topic", "x", "--brief-file", "b.md"],
        ["--topic", "x", "--manual"],
        ["--brief-file", "b.md", "--manual"],
        ["--brief-url", "https://x/b.md", "--topic", "x"],
        ["--brief-url", "https://x/b.md", "--brief-file", "b.md"],
    ],
)
def test_brief_sources_are_mutually_exclusive(argv, monkeypatch):
    """--topic / --brief-file / --brief-url / --manual cannot be combined (argparse exits 2)."""
    monkeypatch.setattr("sys.argv", ["main.py", *argv])
    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code == 2


class _Resp:
    """Stand-in for an httpx streaming response (used as a context manager)."""

    def __init__(self, text, status=200, chunks=None):
        self.status_code = status
        self.encoding = "utf-8"
        self._chunks = chunks if chunks is not None else [text.encode()]
        self.chunks_read = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_bytes(self):
        for c in self._chunks:
            self.chunks_read += 1
            yield c


def _run_until_agent(monkeypatch, argv, resp):
    """Run main() with a fake httpx.stream; capture what reaches the agent."""
    seen = {}
    monkeypatch.setattr("sys.argv", ["main.py", *argv])

    def fake_stream(method, url, **kw):
        seen.update(method=method, url=url, kw=kw)
        if isinstance(resp, Exception):
            raise resp
        return resp

    monkeypatch.setattr(main.httpx, "stream", fake_stream)

    class _Stop(BaseException):  # main() catches Exception around run()
        pass

    def fake_run(brief, *a, **kw):
        seen["brief"] = brief
        raise _Stop

    monkeypatch.setattr(main, "run", fake_run)
    try:
        code = main.main()
    except _Stop:
        code = None
    return code, seen


SIGNED = "https://bucket.s3.amazonaws.com/O'Reilly.md?X-Amz-Signature=SECRET"


def test_brief_url_feeds_the_brief_and_does_not_follow_redirects(monkeypatch):
    code, seen = _run_until_agent(
        monkeypatch,
        ["--brief-url", "https://bucket.s3.amazonaws.com/b.md?sig=1", "--dry-run"],
        _Resp("---\ncategory: How-to\n---\nWrite a how-to about X."),
    )
    assert code is None  # reached the agent
    assert "Write a how-to about X." in seen["brief"]
    assert seen["kw"]["follow_redirects"] is False


def test_brief_url_rejects_non_https(monkeypatch):
    code, seen = _run_until_agent(monkeypatch, ["--brief-url", "http://x/b.md"], _Resp("x"))
    assert code == 2
    assert "url" not in seen  # never fetched


def test_brief_url_http_status_exits_2_without_leaking_the_url(monkeypatch, capsys):
    code, _ = _run_until_agent(monkeypatch, ["--brief-url", SIGNED], _Resp("", 403))
    assert code == 2
    err = capsys.readouterr().err
    assert "HTTP 403" in err
    assert "SECRET" not in err and "Reilly" not in err


def test_brief_url_transport_error_reports_only_the_error_type(monkeypatch, capsys):
    req = httpx.Request("GET", SIGNED)
    code, _ = _run_until_agent(
        monkeypatch,
        ["--brief-url", SIGNED],
        httpx.ConnectError(f"failed for {req.url}", request=req),
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "ConnectError" in err
    assert "SECRET" not in err and "Reilly" not in err


def test_brief_url_stops_reading_once_over_the_cap(monkeypatch, capsys):
    chunk = b"x" * (64 * 1024)
    resp = _Resp("", chunks=[chunk] * 100)  # 6.4 MB on offer
    code, _ = _run_until_agent(monkeypatch, ["--brief-url", "https://x/b.md"], resp)
    assert code == 2
    assert "larger than" in capsys.readouterr().err
    assert resp.chunks_read == 5  # 256 KiB cap -> aborted on the 5th 64 KiB chunk


def test_brief_url_empty_brief_exits_2(monkeypatch):
    code, _ = _run_until_agent(
        monkeypatch, ["--brief-url", "https://x/b.md"], _Resp("---\ncategory: A\n---\n  ")
    )
    assert code == 2
