# DevPulse

Developer community research tool. Searches Reddit, Hacker News, and GitHub Discussions for what developers are saying about any topic in the last 30 days.

## Quick Start

```bash
python3 devpulse.py "AI evaluation tools"
python3 devpulse.py "LLM benchmarking" --depth deep
python3 devpulse.py "LayerLens" --sources reddit --days 14
```

## Sources

- **Reddit**: ScrapeCreators API (paid) with free JSON fallback
- **Hacker News**: Free Algolia API
- **GitHub**: REST Search API (free)

## Configuration

Create `~/.config/devpulse/.env`:

```
SCRAPECREATORS_API_KEY=your_key_here
GITHUB_TOKEN=your_github_pat_here
```

Both keys are optional. Without them, Reddit
falls back to free public JSON endpoints and GitHub
uses unauthenticated search (10 req/min).

## CLI Options

| Flag | Options | Default |
|------|---------|---------|
| `topic` | Any string | (required) |
| `--depth` | quick, default, deep | default |
| `--days` | Integer | 30 |
| `--sources` | reddit,hackernews,github | All |
| `--output` | text, json | text |

## License

MIT
