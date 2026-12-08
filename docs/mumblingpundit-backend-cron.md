# mumblingpundit as a second publish backend

mumblingpundit publishes through the **same `research-agents` image** as
dennisworks; only the publish URL and token differ. In the author's deployment
both sites run as on-demand **AWS Fargate** tasks (infrastructure in a private
CDK repo). The VPS crontab setup this file used to describe (env files,
`manual-poll.sh` lines, a daily image-build line) was retired in December 2026.

> **Drafts are on-demand, not scheduled.** There is no daily draft run for
> either site. A draft is generated from the site's "Run now" button or the
> deploy-monitor Agents tab, reviewed in the site's queue, then published.

## How a run starts

```mermaid
flowchart LR
  admin([Admin]) -- "Run now" --> site["mumblingpundit"]
  sched["EventBridge Scheduler<br/>every minute"] --> poller["Run-now poller<br/>(Lambda)"]
  poller -- "GET …/api/research/prompt/manual" --> site
  poller -- "RunTask --manual" --> task["Fargate task<br/>research-agents image"]
  console([Agents tab]) --> api["agent-control API"] -- "RunTask --topic" --> task
  task -- "claim, research,<br/>POST draft" --> site
```

- **"Run now":** a per-backend schedule invokes the poller every minute. If the
  site has a pending request and no task for it is running, the poller starts
  the task with `--manual`. The worker then claims the request with a POST,
  exactly as the old `manual-poll.sh` flow did, so the backend contract is
  unchanged.
- **Agents tab:** starts the same task with `--topic` (or `--brief-url` for
  brief agents).

## Per-backend settings

| Setting | Where |
| --- | --- |
| `PUBLISH_URL` | Task definition env: `https://www.mumblingpundit.com` (the **www** host: the apex 307-redirects, and neither the poller nor the worker follows redirects) |
| `PUBLISH_TOKEN` | SSM SecureString `/research-agents/mumblingpundit/PUBLISH_TOKEN`; must equal mumblingpundit's `CRON_SECRET` |
| `ANTHROPIC_API_KEY`, `TAVILY_API_KEY` | Shared SSM SecureStrings under `/research-agents/` |
| Logs | CloudWatch log group `/ecs/research-agents`, stream prefix `mumblingpundit/` |

## Prompts fallback

mumblingpundit's briefs live in its own DB queue, which resolves first. The
`prompts-mumblingpundit/` directory (a punditry `default.md`) is only the
fallback for a run that finds the queue empty. Never use the shared `prompts/`
here: its `default.md` is dennisworks-flavoured. The image ships each prompts
directory, and the author's console passes `--prompts-dir
prompts-mumblingpundit` for this backend. "Run now" (`--manual`) and topic runs
don't use a prompts directory at all.

## Self-hosting instead

Without AWS, the same thing works with cron on any Docker host: one env file per
backend (`PUBLISH_URL`, `PUBLISH_TOKEN`, the shared API keys) and one
`scripts/manual-poll.sh <env-file> <prompts-dir>` line per backend, every minute.
The script's header explains the arguments and the per-backend lock.

## Verify

```sh
# Token check: 404 = authenticated, nothing pending; 401 = wrong token.
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $TOKEN" https://www.mumblingpundit.com/api/research/prompt/manual

# Local dry run against the backend (no publish):
docker run --rm --env-file .env.mumblingpundit research-agents --topic "test" --dry-run
```

## History

- **2026-08:** added as a second backend on the VPS: an env file, a prompts
  directory, and a `manual-poll.sh` cron line, plus a daily 06:10 UTC draft.
- **2026-09:** daily drafts retired for both sites in favour of on-demand runs
  and editorial review.
- **2026-12:** runs moved to AWS Fargate. The Run-now poller became a Lambda,
  and the VPS cron lines and image build were removed.
