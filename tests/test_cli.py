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
    def __init__(self, text, status=200):
        self.text = text
        self.content = text.encode()
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request(
                "GET", "https://bucket.s3.amazonaws.com/b.md?X-Amz-Signature=SECRET"
            )
            raise httpx.HTTPStatusError(
                f"Client error '{self.status_code}' for url '{req.url}'",
                request=req,
                response=httpx.Response(self.status_code, request=req),
            )


def _run_until_agent(monkeypatch, argv, resp):
    """Run main() with a fake HTTP GET; capture what reaches the agent."""
    seen = {}
    monkeypatch.setattr("sys.argv", ["main.py", *argv])
    monkeypatch.setattr(main.httpx, "get", lambda url, **kw: (seen.update(url=url, kw=kw), resp)[1])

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


def test_brief_url_feeds_the_brief_and_does_not_follow_redirects(monkeypatch):
    code, seen = _run_until_agent(
        monkeypatch,
        ["--brief-url", "https://bucket.s3.amazonaws.com/b.md?sig=1", "--dry-run"],
        _Resp("---\ncategory: How-to\n---\nWrite a how-to about X."),
    )
    assert code is None  # reached the agent
    assert "Write a how-to about X." in seen["brief"]
    assert seen["kw"]["follow_redirects"] is False


def test_brief_url_rejects_non_https(monkeypatch, capsys):
    code, seen = _run_until_agent(monkeypatch, ["--brief-url", "http://x/b.md"], _Resp("x"))
    assert code == 2
    assert "url" not in seen  # never fetched


def test_brief_url_http_error_exits_2_without_leaking_the_signature(monkeypatch, capsys):
    code, _ = _run_until_agent(
        monkeypatch,
        ["--brief-url", "https://bucket.s3.amazonaws.com/b.md?X-Amz-Signature=SECRET"],
        _Resp("", 403),
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "SECRET" not in err
    assert "<redacted>" in err


def test_brief_url_empty_brief_exits_2(monkeypatch):
    code, _ = _run_until_agent(
        monkeypatch, ["--brief-url", "https://x/b.md"], _Resp("---\ncategory: A\n---\n  ")
    )
    assert code == 2
