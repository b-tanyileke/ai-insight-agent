# AI insight agent

> This is the project's technical documentation. The live blog homepage is `index.md`, rendered at your GitHub Pages URL.

Autonomous, free-tools-only pipeline that checks for new AI capability
developments on a schedule, filters for genuine business relevance, and
publishes citation-grounded write-ups as a Jekyll-ready blog via GitHub Pages.

## Pipeline stages

```text
pipeline/collect.py -> pipeline/dedup.py -> pipeline/synthesize.py -> pipeline/publish_gate.py -> pipeline/generate_report.py
```

All stage modules live under `pipeline/` (a proper Python package), wired
together by `run_pipeline.py` at the repo root -- the single entry point
the GitHub Actions workflow calls on a schedule.

Each stage is also runnable standalone for testing, but since they're
inside a package now, run them as modules from the repo root rather than
as plain scripts:

```
python -m pipeline.collect
python -m pipeline.dedup
python -m pipeline.synthesize
python -m pipeline.publish_gate
python -m pipeline.generate_report
```

(`python pipeline/collect.py` won't work -- it needs `-m` so Python sets
up the package import path correctly.)

## Local setup

```
pip install -r requirements.txt
export GEMINI_API_KEY="your-key-here"     # free tier: aistudio.google.com/apikey
python run_pipeline.py
```

Optional overrides (see config.py for details):
```
export GEMINI_MODEL=gemini-2.5-flash-lite   # swap models to manage quota
export GEMINI_FALLBACK_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite
export TITLE_FILTER_METHOD=llm              # "keyword" (default) | "llm" | "none"
export MAX_POSTS_PER_CYCLE=3                # default 5
```

By default, the pipeline tries `gemini-flash-latest` followed by the two
fallback models shown above. For quota (429), temporary server errors, timeouts
or connection errors, it retries each model up to three times before moving to
the next. If all fail, the error remains visible and the affected article can
be retried later. Other errors, including invalid credentials, fail immediately.
Set `GEMINI_FALLBACK_MODELS` to an empty string to disable fallback. Model
availability and limits depend on your AI Studio project; an alias and a
backup can resolve to the same underlying model and therefore share limits.

## GitHub Actions (automated weekly runs)

```mermaid
flowchart TD
    A["Trigger<br/>weekly cron or manual dispatch"] --> B["Actions runner starts<br/>checkout repo, install deps"]
    B --> C["python run_pipeline.py<br/>collect, dedup, synthesize, publish"]
    C --> D["Commit and push<br/>new posts + updated state"]
    D --> E["GitHub Pages rebuilds<br/>live blog updates automatically"]
```

1. Push this repo to GitHub.
2. Add your Gemini key as a repo secret: Settings -> Secrets and variables
   -> Actions -> New repository secret -> name it `GEMINI_API_KEY`.
3. The workflow in `.github/workflows/weekly_run.yml` runs every Monday
   09:00 UTC, and can also be triggered manually from the Actions tab
   ("Run workflow" button, via `workflow_dispatch`).
4. To publish as an actual blog: Settings -> Pages -> deploy from branch
   -> select your default branch. `_config.yml`, `index.md`, and `_posts/`
   are already set up for Jekyll -- `index.md` is the site's actual
   homepage (not this README), with pagination configured at 5 posts/page.

Note: GitHub disables scheduled workflows on repos with no commits for
60 days. Push anything to reactivate it if that happens.

## Project Structure

```text
ai-insight-agent/
├── .github/
│   └── workflows/
│       └── weekly_run.yml
├── .gitignore
├── README.md              (dev docs)
├── _config.yml
├── index.md               (site homepage)
├── requirements.txt
├── run_pipeline.py        (entry point, stays at root)
├── pipeline/
│   ├── __init__.py
│   ├── config.py
│   ├── collectors.py
│   ├── collect.py
│   ├── dedup.py
│   ├── enrich.py
│   ├── llm_client.py
│   ├── title_filter.py
│   ├── synthesize.py
│   ├── publish_gate.py
│   └── generate_report.py
├── data/
│   ├── raw/            (gitignored, regenerable)
│   ├── processed/      (gitignored, regenerable)
│   └── state/
│       └── seen.json   (committed — pipeline's memory)
└── _posts/
    └── *.md             (generated posts)
```

## Design notes

- Every source fails independently (collectors.py) -- a broken feed logs
  a warning and is skipped, never crashes the run.
- Dedup state (data/state/seen.json) is only saved AFTER synthesis
  completes for a run's new items, so a mid-run crash doesn't silently
  mark unsent items as seen.
- Evidence extraction selects one to three claims with verbatim supporting
  excerpts from each source. Code checks every excerpt against the retrieved
  article before synthesis can use it; source metadata is still spliced in
  from the collector rather than trusting model-echoed citations.
- A critic scores each drafted insight for grounding, specificity, actionability,
  and safe value claims. It permits one constrained revision, then blocks any
  draft that is not approved before the existing publish gate runs.
- The publish gate then applies transparent code thresholds to final critic
  scores, ranks eligible insights by quality, caps the weekly volume, and
  records why any insight was held back.
- Conservative source clustering groups identical URLs and near-identical
  substantive headlines before synthesis. The post retains other cluster links
  as related coverage without treating them as evidence for its claims.
- Title filter (title_filter.py) runs BEFORE enrichment/synthesis so
  irrelevant items (funding, hiring, legal news) never cost a network
  fetch or an LLM call.
- Publish gate caps output at MAX_POSTS_PER_CYCLE, ranked by confidence,
  so a heavy week doesn't dump too much content at once.

## Known limitations / next steps

- Source list (config.py) is currently thin, especially for
  Google/DeepMind and Meta -- expand once the pipeline is stable.
- HN items are signal-only (not synthesized directly) -- full-text
  fetching for HN-linked pages is a possible v2 addition.
- No cross-referencing between sources yet (e.g. detecting when Claude
  and Gemini ship similar capabilities in the same window).

## Client profiles (V2 foundation)

The `profiles/` directory holds reviewed business-context documents that the
writer and critic use to tailor recommendations. Review profile changes as
carefully as code changes, because they can change published output.

Two example profiles are included:

- `consulting-firm` for a mid-market professional-services consulting firm
- `b2b-saas` for a growth-stage B2B SaaS company

Each JSON document must follow `profiles/client-profile.schema.json` and is
also validated by `pipeline.client_profiles`. Validate the examples locally
with:

```
python -m unittest tests.test_client_profiles
```

The pipeline now uses the selected profile to tailor its writer and critic
prompts. `consulting-firm` is the default; set `CLIENT_PROFILE_ID=b2b-saas`
to run for the B2B SaaS example. Posts retain only the selected profile's ID
and name, not its full business context.

Before model calls, the pipeline ranks clustered candidates using profile
`screening_terms`, source priority, and a small boost for recent publication
dates. Up to `MAX_ITEMS_PER_RUN` candidates advance; an exact keyword match is
not required. Community-only signals are excluded from synthesis. Other
overflow stays unseen and can be reconsidered while still present in a feed;
there is no persistent backlog for items that disappear from feeds.

Shadow ranking uses one additional Gemini call per run to review up to 20
deterministically ranked candidates against the selected profile. It saves a
comparison report to `data/processed/shadow_ranking_<timestamp>.json` and does
not change which candidates proceed. Set `SHADOW_RANKING_ENABLED=false` to
disable it. Source excerpts are limited to 500 characters and titles to 250;
the report is retained with the run's GitHub Actions artifacts for 30 days.
Review the small labeled evaluation set and shadow reports before considering
live LLM selection; the shadow ranking is not independently verified.

To compare Gemini's scores directly with the eight reviewed article labels,
set `GEMINI_API_KEY` and run `python -m pipeline.evaluate_shadow`. This makes
one model request per profile and can incur API charges. The command prints
scores and reasons without selecting a pass/fail threshold or publishing.

Generated posts include a CSS decision card built entirely from existing
profile, screening, critic, and recommendation fields. It uses no source
images or image-generation service, avoiding new runtime cost and image
licensing concerns.

The homepage uses a custom Minima-compatible layout to present posts as a
responsive card grid. It uses Jekyll's built-in paginator when available, so
the archive remains compact as more generated posts are added.

## Evaluation and source health

To diagnose Gemini independently of publication, run the **Gemini diagnostic**
workflow manually from GitHub Actions. It checks the configured default alias
and optionally a comparison model ID you supply. It makes one short request per
model, reports status and timing without printing the key or response text, and
never publishes posts. These requests may consume quota or incur charges.

The Hacker News collector searches separate AI terms over the last seven days,
deduplicates overlapping results, and keeps the existing engagement threshold.
It remains a discovery-only source rather than direct evidence for posts.

Run the deterministic screening baseline without contacting a source or model:

```
python -m pipeline.evaluate
```

The reviewed cases in `data/evaluation/screening_cases.json` protect expected
selection decisions as profiles and scoring rules change. Every scheduled run
also logs source-by-source funnel counts and writes a regenerable JSON report
to `data/processed/source_health_<timestamp>.json`. Use those reports to spot
sources that are failing, rarely selected, or producing few publishable items
before expanding the source list.

For an exploratory baseline on real feed items, run:

```
python -m pipeline.evaluate_real_articles
```

The small July 2026 sample in `data/evaluation/real_articles.json` retains the
feed title, summary, URL, and date alongside relevance labels and rationales
reviewed by the project owner. The small, non-random sample is illustrative,
not a reliable estimate of overall performance. Results measure the legacy score threshold
alone, not the current shortlist, later filters, publication quality, or model
output. `MIN_SCREENING_SCORE` is retained for this legacy evaluation only.

Each run writes `data/processed/collection_health_<timestamp>.json` with the
per-source fetch status (`ok`, `empty`, or `error`), check time, count, newest
valid publication date, optional freshness assessment, and error class. The
unofficial Anthropic feed warns when its newest dated item is over 30 days old;
this is a signal to inspect the source, not proof it is broken. GitHub Actions retains health reports
as a downloadable run artifact for 30 days, including failed runs. These are
per-run observations, not a persisted last-successful-fetch history.
