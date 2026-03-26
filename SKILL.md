---
name: devpulse
version: "1.0.0"
description: "Developer community research tool. Searches Reddit, Hacker News, and GitHub Discussions for what developers are saying about any topic in the last 30 days. Built for LayerLens competitive intel, content research, and Reddit seeding monitoring."
allowed-tools: Bash, Read, Write, WebSearch
user-invocable: true
---

# DevPulse: Developer Community Research

Research any topic across Reddit, Hacker News, and GitHub Discussions. Surface what developers are actually discussing, recommending, and debating right now.

## When to Use

- Competitive intelligence: "What are people saying about AI evaluation tools?"
- Content research: "What topics are trending in LLM benchmarking?"
- Reddit seeding monitoring: "What's the sentiment around LayerLens on Reddit?"
- Product research: "What agent testing frameworks are developers using?"
- Trend spotting: "What's hot in AI evaluation this month?"

## How to Run

The Python script is located at the skill directory. Run it via bash:

```bash
# Set up (first time only)
SCRIPT_DIR="<path-to-devpulse>"

# Basic search
python3 "$SCRIPT_DIR/devpulse.py" "AI evaluation tools"

# Deep research with 14-day window
python3 "$SCRIPT_DIR/devpulse.py" "LLM benchmarking" --depth deep --days 14

# Reddit only
python3 "$SCRIPT_DIR/devpulse.py" "LayerLens" --sources reddit

# JSON output (for programmatic use)
python3 "$SCRIPT_DIR/devpulse.py" "agent testing" --output json
```

## Configuration

### ScrapeCreators (optional, enhances Reddit)
Set `SCRAPECREATORS_API_KEY` in environment or in `~/.config/devpulse/.env`:
```
SCRAPECREATORS_API_KEY=your_key_here
```
Without this key, Reddit search falls back to free public JSON endpoints (rate-limited but functional).

### GitHub Token (optional, higher rate limits)
```
GITHUB_TOKEN=your_github_pat_here
```
Without this, GitHub search works but is limited to 10 requests/minute.

## Execution Steps

When the user asks to research a topic using DevPulse:

1. **Parse the request** for: topic, depth preference, time window, specific sources
2. **Run the script** via bash with appropriate flags
3. **Read the output** and synthesize key findings
4. **Present a summary** organized by:
   - Top discussions and their sentiment
   - Key themes and patterns across sources
   - Notable comments and insights
   - Actionable takeaways for LayerLens

## Depth Levels

| Depth | Reddit | HN | GitHub | Best for |
|-------|--------|----|--------|----------|
| quick | 1 global search, 2 subreddits, 3 comment enrichments | 15 stories, 3 enriched | 15 issues, 5 repos | Fast pulse check |
| default | 2 global, 3 subreddits, 5 comments | 30 stories, 5 enriched | 30 issues, 10 repos | Standard research |
| deep | 3 global, 5 subreddits, 8 comments | 60 stories, 10 enriched | 50 issues, 15 repos | Thorough analysis |

## Sources

- **Reddit**: ScrapeCreators API (paid) with free JSON fallback. Auto-discovers relevant subreddits. Enriches top posts with comment threads.
- **Hacker News**: Free Algolia API. No key needed. Searches stories and enriches top ones with comment threads.
- **GitHub**: REST search API (free, 10 req/min unauthenticated). Searches issues, discussions, PRs, and trending repos.

## Output Formats

- `text` (default): Markdown report with linked titles, engagement metrics, and top comments
- `json`: Structured JSON for programmatic processing

## LayerLens-Specific Queries

Common research queries for LayerLens marketing:
- "AI evaluation tools" / "LLM evaluation"
- "AI benchmarking" / "model benchmarks"
- "agent testing" / "agent evaluation"
- "LayerLens" (brand monitoring)
- "Arize AI" / "Braintrust" / "LangSmith" (competitor monitoring)
- "LLM judge" / "AI judge" / "evaluation framework"
- "prompt engineering evaluation"
