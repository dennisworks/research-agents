# research-agents — summary

A small research-agent pipeline: **topic or brief in → cited Markdown article
out**. A LangChain agent (`create_agent`) on Anthropic Claude does the
research and writing, with Tavily for web search. Runs standalone (writes `output/<slug>.md`) or publishes drafts to a
backend's review queue over HTTP. The author's deployment runs it as
on-demand **AWS Fargate** tasks (infra in the private `dennisworks/aws-infra`).

## Pipeline

```mermaid
flowchart LR
  subgraph input["Brief source (one of)"]
    topic["--topic"]
    file["--brief-file / --brief-url"]
    manual["--manual<br/>(claim a 'Run now')"]
    daily["prompt resolution<br/>backend queue → dated → queue/ → default.md"]
  end
  input --> research["Research<br/>(Claude + Tavily search)"]
  research --> write["Write<br/>structured Article<br/>(title, summary, body, sources)"]
  write --> sink{Sink}
  sink -- "no backend" --> out["output/&lt;slug&gt;.md"]
  sink -- "PUBLISH_URL set" --> backend["Backend review queue<br/>POST /api/research/ingest"]
  write -. "--dry-run" .-> stdout["JSON to stdout"]
```

## How it runs in production

```mermaid
flowchart LR
  gh["merge to main"] --> img["Image workflow<br/>(ARM64 build)"] --> ecr[("ECR<br/>research-agents:latest")]
  admin([Admin clicks<br/>Run now]) --> site["dennisworks / mumblingpundit"]
  sched["EventBridge Scheduler<br/>every minute"] --> poller["Run-now poller<br/>(Lambda)"]
  poller -- "pending?" --> site
  poller -- "RunTask --manual" --> task
  console([deploy-monitor<br/>Agents tab]) --> api["agent-control API<br/>(API Gateway + Lambda)"]
  api -- "RunTask --topic / --brief-url" --> task["Fargate task<br/>this image"]
  ecr --> task
  task -- "claim, research, POST draft" --> site
  task -- "logs" --> cw[("CloudWatch Logs")]
  ecs(["ECS task state events"]) --> rec["run records<br/>(DynamoDB)"]
```

## Key modules

| Path | What |
| --- | --- |
| `main.py` | CLI: picks the brief source, runs the agent, hands the article to a sink |
| `research_agents/agent.py` | The research agent: Claude + Tavily tool, structured `Article` output |
| `research_agents/schemas.py` | `Article` schema (validated output) |
| `research_agents/prompts.py` | Prompt files: dated → queue → default, `category` frontmatter |
| `research_agents/remote_prompts.py` | Backend prompt queue + "Run now" claim/consume |
| `research_agents/sinks.py` | File sink and webhook (backend) sink |
| `research_agents/shows.py` | Separate "shows" pipeline: venue/show discovery for mumblingpundit listings |
| `research_agents/config.py` | Env resolution (`PUBLISH_URL`/`PUBLISH_TOKEN`, legacy `DWORKS_*`) |

## Develop and deploy

- `uv run pytest -q`, `uv run ruff check .` — required checks; a live
  `--dry-run` smoke runs on every PR (non-blocking). See `CLAUDE.md`.
- Merge to `main` → the `Image` workflow pushes `research-agents:latest` to
  ECR; the next Fargate task uses it. No server to restart.
