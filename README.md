<h1 align="center">▞▚ csage</h1>

<p align="center">
  <b>Every Claude Code account in one terminal: switch between them, watch their limits, and see how many tokens you have burnt.</b>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#dashboard">Dashboard</a> ·
  <a href="#token-burn">Token burn</a> ·
  <a href="#switch-and-watch">Switch and watch</a> ·
  <a href="#commands">Commands</a>
</p>

<p align="center">
  <img src="assets/burn.png" width="760" alt="csage burn: all-time token total, a daily chart, and a card per account with its 5-hour and weekly limits">
</p>

<p align="center"><sub>Screenshots use made-up sample data.</sub></p>

## Install

```bash
uv tool install git+https://github.com/MithunSidhaarth/csage
```

Needs Python 3.12+ (uv fetches it if missing) and Claude Code logged in. Don't have uv? [Install it first](https://docs.astral.sh/uv/getting-started/installation/).

To update, close any open `csage` window and run:

```bash
uv tool install --force --reinstall git+https://github.com/MithunSidhaarth/csage
```

## Quick start

```bash
csage add             # save the account you are logged in with
csage login           # sign in to another one (use a private window)
csage burn --watch    # limits and tokens for all of them, live
```

## Dashboard

Run `csage` on its own for everything in one place.

<img src="assets/dashboard.png" width="760" alt="csage dashboard: both accounts with their usage bars above a menu with switch, watch, token burn and account options">

| Key | Opens or does |
|---|---|
| `s` | Switch accounts |
| `w` | Watch all accounts |
| `b` | Token burn |
| `esc` | Go back |
| `q` | Quit |

## Token burn

```bash
csage burn              # one snapshot
csage burn --watch      # keep it open, Ctrl-C to quit
csage burn --days 60    # longer chart
csage burn --json       # for scripts
```

- **Limits** (5-hour and weekly) come from Anthropic and cover your whole account.
- **Tokens** come from Claude Code's logs on this computer only. Use on claude.ai or another machine is not counted.
- **By month** shows every month on record, further back than the daily chart.
- **History is kept for good** in `burn.db`, starting with whatever logs are still on disk at the first run.
- Only numbers, model names, times and account identities are stored. No prompts or replies.

### Tokens from before csage

Older tokens show up on the first run. A session is credited to an account when its log names that account. The rest appear as **earlier history, account unknown**, because the logs don't say who paid. If you know, say so:

```bash
csage burn --assign 1                      # all of it was account 1
csage burn --assign 2 --before 2026-11-01  # or split it by date
csage burn --assign 1 --since 2026-11-01
csage burn --unassign                      # undo
```

Logs that Claude Code had already deleted cannot be recovered.

## Switch and watch

Every account gets a card with its limits and the tokens it has burnt. `csage list` looks the same as the output of `switch`.

```bash
csage switch 2
```

<img src="assets/switch.png" width="760" alt="csage switch: a card per account with its usage bars and token totals">

```bash
csage watch     # s to switch, esc to go back, q to quit
```

<img src="assets/watch.png" width="760" alt="csage watch: live cards for every account, with the all-time token total">

## Commands

| Command | What it does |
|---|---|
| `csage` | Interactive dashboard |
| `csage add` / `login` | Save the current login, or sign in to another |
| `csage burn` | Limits and all-time tokens for every account |
| `csage burn --assign NUM` | Credit earlier history to an account |
| `csage watch` | Live view of every account |
| `csage list` | Every account with usage and reset times |
| `csage status` | The current account |
| `csage switch [NUM\|EMAIL\|ALIAS]` | Switch account, or rotate to the next |
| `csage switch --strategy best` | Switch to the one with the most quota left |
| `csage auto` | Switch automatically near a limit |
| `csage run NUM` | Run one account in this terminal only |
| `csage tokens` | Tokens per prompt, last 24 hours |
| `csage alias NUM NAME` | Name an account |
| `csage remove NUM` | Forget an account |
| `csage export FILE` / `import FILE` | Move accounts between machines |
| `csage purge` | Delete all csage data |

`csage --help` lists the rest. Details: [auto-switch](docs/auto-switch.md), [session mode](docs/session-mode.md), [desktop](docs/desktop.md), [menu bar](docs/menubar.md), [JSON output](docs/json-output.md).

## Before you auto-switch

Rotating between accounts to get past rate limits may breach Anthropic's terms. Check them first. csage is not affiliated with Anthropic.

## License

[MIT](LICENSE)
