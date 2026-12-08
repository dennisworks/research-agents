"""Run the research agent.

    python main.py                 # daily mode: resolve prompt (dated -> queue -> default)
    python main.py --topic "..."   # ad-hoc topic, ignores the prompts directory
    python main.py --brief-file f  # read a full Markdown brief from a file (with frontmatter)
    python main.py --brief-url u   # same, fetched from an https:// URL (e.g. a pre-signed link)
    python main.py --dry-run       # print article JSON to stdout, don't publish
    python main.py --manual        # backend only: run the prompt behind a "Run now" request
    python main.py --check-model   # verify the model supports tool calling + structured output

By default a finished draft is written to ./output/<slug>.md. Set
PUBLISH_URL + PUBLISH_TOKEN to POST it to an HTTP backend instead (see the
README). Daily mode logs which prompt it used; a consumed queue prompt is
archived (or backend-consumed) only after the run succeeds.
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv

from research_agents import config, remote_prompts
from research_agents.agent import probe_model, run
from research_agents.prompts import ResolvedPrompt, archive, parse_file, parse_text, resolve
from research_agents.sinks import DuplicateDraft, get_sink


def _topic_label(text: str) -> str:
    """Short human label for the article list, from the brief's first line."""
    first = text.strip().splitlines()[0]
    return first[:80]


def _run_model_check() -> int:
    """Report whether the configured model supports the pipeline's capabilities."""
    try:
        results = probe_model()
    except Exception as e:
        print(f"[check-model] could not build the model: {e}", file=sys.stderr)
        return 1
    print(f"[check-model] {results['model']}", file=sys.stderr)
    ok = True
    for capability in ("tool_calling", "structured_output"):
        passed, detail = results[capability]
        ok = ok and passed
        label = capability.replace("_", " ")
        print(f"  {label}: {'PASS' if passed else 'FAIL'} — {detail}", file=sys.stderr)
    return 0 if ok else 1


BRIEF_URL_MAX_BYTES = 256 * 1024


class BriefFetchError(Exception):
    """A --brief-url fetch failed. The message never contains the URL (a
    pre-signed link carries a credential), only what went wrong."""


def _fetch_brief(url: str) -> str:
    """GET a brief over HTTPS. Redirects aren't followed and the body is
    streamed with a hard cap, so a bad link fails fast instead of pulling
    arbitrary content into memory."""
    if urlsplit(url).scheme != "https":
        raise BriefFetchError("--brief-url must be an https:// URL")
    try:
        with httpx.stream("GET", url, timeout=30, follow_redirects=False) as resp:
            if resp.status_code >= 300:
                raise BriefFetchError(f"HTTP {resp.status_code}")
            body = bytearray()
            for chunk in resp.iter_bytes():
                body += chunk
                if len(body) > BRIEF_URL_MAX_BYTES:
                    raise BriefFetchError(f"brief larger than {BRIEF_URL_MAX_BYTES} bytes")
            encoding = resp.encoding or "utf-8"
    except httpx.HTTPError as e:
        # httpx messages embed the request URL; report only the error type.
        raise BriefFetchError(type(e).__name__) from None
    return bytes(body).decode(encoding, errors="replace")


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    # These three pick the brief; they're mutually exclusive so an ambiguous
    # combination fails fast instead of being silently resolved by order.
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--topic", help="ad-hoc topic; skips prompt resolution")
    source.add_argument(
        "--brief-file",
        help="path to a Markdown brief file (optional `category` frontmatter); skips prompt resolution",
    )
    source.add_argument(
        "--brief-url",
        help="HTTPS URL of a Markdown brief (same format as --brief-file), e.g. a short-lived "
        "pre-signed link; skips prompt resolution",
    )
    source.add_argument(
        "--manual",
        action="store_true",
        help='backend only: run the prompt behind a pending "Run now" request',
    )
    parser.add_argument("--prompts-dir", default="prompts")
    parser.add_argument(
        "--output-dir",
        default=os.environ.get("OUTPUT_DIR", config.DEFAULT_OUTPUT_DIR),
        help="where file-sink drafts are written (ignored when a backend is set)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print JSON instead of publishing")
    parser.add_argument(
        "--check-model",
        action="store_true",
        help="preflight: verify the model supports tool calling + structured output, then exit",
    )
    args = parser.parse_args()

    if args.check_model:
        return _run_model_check()

    sink = get_sink(args.output_dir)
    has_backend = config.publish_backend() is not None

    resolved: ResolvedPrompt | None = None
    remote: remote_prompts.RemotePrompt | None = None
    if args.topic:
        brief, category = args.topic, None
        print("[prompt] ad-hoc --topic", file=sys.stderr)
    elif args.brief_file:
        try:
            brief, category = parse_file(Path(args.brief_file))
        except (FileNotFoundError, ValueError) as e:
            print(f"[brief-file] {e}", file=sys.stderr)
            return 2
        print(
            f"[prompt] brief-file {args.brief_file} (category={category or '-'})", file=sys.stderr
        )
    elif args.brief_url:
        try:
            brief, category = parse_text(_fetch_brief(args.brief_url))
        except (BriefFetchError, ValueError) as e:
            # Neither carries the URL: BriefFetchError is built without it, and
            # parse_text's ValueError is about the content ("empty brief").
            print(f"[brief-url] {e}", file=sys.stderr)
            return 2
        host = urlsplit(args.brief_url).hostname
        print(f"[prompt] brief-url from {host} (category={category or '-'})", file=sys.stderr)
    elif args.manual:
        # A manual "Run now" request is a backend feature; there is no local
        # equivalent to fall back to.
        if not has_backend:
            print(
                "[manual] --manual needs a publish backend (PUBLISH_URL/PUBLISH_TOKEN)",
                file=sys.stderr,
            )
            return 2
        remote = remote_prompts.claim_manual()
        if remote is None:
            print("[manual] no pending run request", file=sys.stderr)
            return 0
        brief, category = remote.text, remote.category
        print(f"[prompt] manual run {remote.id} (category={category or '-'})", file=sys.stderr)
    else:
        # A configured backend's queue wins; the local prompts/ directory is
        # the fallback (and the only source when there's no backend).
        tz = ZoneInfo(os.environ.get("PROMPT_TZ", "UTC"))
        today = datetime.now(tz).date().isoformat()
        remote = remote_prompts.fetch(today) if has_backend else None
        if remote:
            brief, category = remote.text, remote.category
            print(
                f"[prompt] remote queue {remote.id} (category={category or '-'})", file=sys.stderr
            )
        else:
            resolved = resolve(Path(args.prompts_dir))
            brief, category = resolved.text, resolved.category
            print(
                f"[prompt] {resolved.path} (category={category or '-'}, queued={resolved.from_queue})",
                file=sys.stderr,
            )

    # A revision prompt names an existing article; fetch its current content
    # so the agent builds on it instead of starting cold. Failing here leaves
    # the prompt queued (consume only happens after a successful run).
    current_article: str | None = None
    revises = remote.revises if remote else None
    if revises:
        try:
            item = sink.fetch_article(revises)
        except Exception as e:
            print(f"[error] could not fetch article {revises}: {e}", file=sys.stderr)
            return 1
        if item is None:
            print(f"[error] revises slug not found: {revises}", file=sys.stderr)
            return 1
        source_lines = "\n".join(
            f"{i + 1}. {s['title']} — {s['url']}" for i, s in enumerate(item.get("sources") or [])
        )
        current_article = f"# {item['title']}\n\n{item['summary']}\n\n{item['body']}" + (
            f"\n\nSources:\n{source_lines}" if source_lines else ""
        )
        print(f"[revise] fetched current article for {revises}", file=sys.stderr)

    try:
        article = run(brief, current_article)
    except Exception as e:
        print(f"[error] research run failed: {e}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(article.model_dump_json(indent=2))
        return 0

    try:
        ref = sink.publish(
            article,
            topic=_topic_label(brief),
            prompt=brief,
            category=category,
            revises=revises,
        )
        print(f"[published] {article.slug} -> {ref}", file=sys.stderr)
    except DuplicateDraft:
        print(f"[skipped] duplicate slug: {article.slug}", file=sys.stderr)
    except Exception as e:
        print(f"[error] publish failed for {article.slug}: {e}", file=sys.stderr)
        return 1

    # Only a successful (or duplicate-skipped) run consumes a queued prompt.
    if remote:
        remote_prompts.consume(remote.id)
        print(f"[prompt] consumed remote prompt {remote.id}", file=sys.stderr)
    elif resolved and resolved.from_queue:
        archived_to = archive(resolved)
        print(f"[prompt] archived {resolved.path.name} -> {archived_to}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
