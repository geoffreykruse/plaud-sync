# plaud-sync

Export your [Plaud](https://plaud.ai) recordings' transcripts to Markdown, in bulk,
from the command line.

One Python file. Standard library only: no pip installs, no dependencies, nothing to
audit but the ~250 lines in front of you.

```bash
python3 plaud_sync.py sync --limit 3 --save-token   # first run: log in, pull 3, verify
python3 plaud_sync.py sync                          # pull everything new
```

Each recording becomes one Markdown file with frontmatter, ready for Obsidian or any
notes pipeline:

```markdown
---
plaud_id: r1
title: "Call with Chris"
date: 2026-07-17
duration: 40m
source: plaud
processed: false
---

# Call with Chris

Speaker 1: ...
```

Re-runs are idempotent: files already on disk are skipped, so a periodic `sync` only
pulls new recordings. The `processed` flag is a convenience for downstream pipelines
that consume transcripts and want to track what they have handled.

## Why this exists

Plaud's app exports one file at a time through the Share menu. With 110+ recordings,
that is an afternoon of copy-paste. I wanted one command.

A community toolkit already existed:
[sergivalverde/plaud-toolkit](https://github.com/sergivalverde/plaud-toolkit), which
reverse-engineered Plaud's web API and is credited here as the reference
implementation. Before pointing anything at my account, I audited its source. The
code is honest (exactly two network destinations, both Plaud's own API hosts; no
telemetry), but two design choices did not pass my bar:

1. **It persists your email and password in plaintext** (`~/.plaud/config.json`) so
   it can re-login automatically when the long-lived token expires.
2. Running it means `npm install` pulling ~215 packages of toolchain for what is,
   underneath, four API calls.

So this is a minimal rebuild of just the transcript-export path, with a different
security posture.

## Security posture

- **Your password never touches disk.** It is prompted masked (`getpass`), used for
  the single login call, and discarded. It is never accepted as a command-line
  argument and never stored.
- **Token caching is opt-in.** By default nothing persists and every run logs in
  fresh. With `--save-token`, the bearer token (only the token) is written to
  `~/.plaud-sync-token.json` with `0600` permissions and reused until it expires.
  `python3 plaud_sync.py logout` deletes it.
- **Zero dependencies.** Standard library only. The supply chain is this file.
- **Two network destinations**, hardcoded: `api.plaud.ai` and `api-euc1.plaud.ai`.
  Nothing else is contacted; there is no telemetry.

## Usage

Requires Python 3.9+ (macOS ships it; Linux and Windows installs work unchanged).

```bash
python3 plaud_sync.py sync [folder] [--limit N] [--save-token] [--email E] [--region us|eu]
python3 plaud_sync.py list [--email E] [--region us|eu] [--save-token]
python3 plaud_sync.py logout
python3 plaud_sync.py selftest
```

- `sync` writes to `./transcripts/` unless you pass a folder.
- `--limit 3` on the first run lets you spot-check fidelity against the Plaud app
  before pulling a large backlog.
- `--region` defaults to `us`; if your account lives in the EU cluster the API says
  so and the client switches automatically.
- If you sign in to Plaud with Google, set a password first (Forgot Password flow);
  the API authenticates with email and password.
- `selftest` runs the offline unit checks (no network, no credentials).

## Honest limitations

- **This uses Plaud's unofficial web API**, the same one their web app calls. It is
  not affiliated with or endorsed by Plaud, and it can break whenever Plaud changes
  their API. It sends a browser User-Agent because Plaud returns 403 to non-browser
  clients. It accesses only your own recordings, read-only, at a polite
  one-request-per-recording rate. If a run starts failing with 401/403, Plaud
  changed something; check the reference implementation for the current state of
  the API.
- Transcripts only. If you want audio export or an MCP server, use
  [plaud-toolkit](https://github.com/sergivalverde/plaud-toolkit); it does more,
  with the trade-offs noted above.

## Authorship

Built with [Claude Code](https://claude.com/claude-code). The audit of the reference
implementation, the security requirements (no password at rest, opt-in token cache,
zero dependencies), and the design decisions are mine; the AI wrote code to that
specification and I reviewed it. I think that division of labor is worth stating
plainly.

## License

MIT. See [LICENSE](LICENSE).
