# Who threw? (Dota 2 verdict bot for Telegram)

[![CI/CD](https://github.com/nekunekuneku/tg-dota-rating-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/nekunekuneku/tg-dota-rating-bot/actions/workflows/ci.yml)

A small Telegram bot for a friend group. Ask it about a match and it tells you who carried and who threw.

- **Only speaks when asked.** No auto-posts, no weekly spam.
- **No sign-up.** The squad is a fixed list in `friends.json`.
- **Short cards.** One screen per match. Full tables and breakdowns are behind buttons.
- **Fast.** Uses OpenDota only and answers right away from the basic match data. The parsed replay adds wards and stuns later (🔄 button).
- **Transparent scoring.** Tap *Why?* on any player to see each component, its weight and the raw numbers. See [docs/SCORING.md](docs/SCORING.md).

## Commands

| Command | What it does |
|---|---|
| `/last [name] [N]` | Someone's last game. With N: a list of their last N games (max 30); tap a number to open one. No name → tap a name button |
| `/ourlast [names] [N]` | The squad's last game (2+ friends in it), or a list of the last N with everyone's average and who top-scored most (with two names: a head-to-head). With names: only games they all played |
| `/match <id>` | Rate any match |
| `/week`, `/month` | Leaderboard and awards |
| `/us <names>` | The story of 2+ friends playing together over 6 months: a story card, then chapters (heroes, nemesis, how you win and lose, better together?, who carries who, awards and habits, streaks and cursed nights, rivalry). One name: their best duo partners. No names: the squad's best and worst duos |
| `/scoring` | Short explanation of the formula |

Examples: `/last`, `/last nick`, `/last nick 5`, `/last 5` (then tap a name), `/ourlast 10`, `/ourlast nick andrew 3`, `/us nick mic`.

For `/us`, a game counts when all the named friends were on the same team (other friends may have been there too). The newest 30 of those games are fully rated for "who carries who" and the awards, so the first `/us` for a group can take a little while. Habits, form and hero droughts use all of each friend's games in the 6 months. The 🔮 line is a rough guess from how the group does at this time of day, on this weekday, and this deep into a night. Times of day use `BOT_TZ` (default `Asia/Singapore`). The jokes are in `bot/us_text.py`.
Names match loosely: `/last smurf` finds GS Smurf. An exact name wins, so `/last gs` means GS, not GS Smurf.

## Friend list

Edit `friends.json` and restart the bot:

```json
[
  {"id": 55775392, "name": "Nick"},
  {"id": 100648413, "name": "Andrew"}
]
```

`id` is the Dota Friend ID. Group commands look through each friend's 20 most recent matches first, then further back (up to 6 months) if that doesn't find enough games together.

Example card (only friends get comments):

```
❌ We lost as Radiant · 42–67 · 49:57
Ranked All Pick · #9082054125

Mic (Ember Spirit) · pos 2 · 3/14/22 · 43 (−0.14)
Andrew (Witch Doctor) · pos 5 · 7/19/18 · 30 (−0.39)

👎 Mic — 14 deaths, 2.8 per 10 min (pos 2 normal: 1.7)
🗑 Griefer: Andrew — 19 deaths, 3.8 per 10 min (pos 5 normal: 2.4)
[👥 All players] [🔍 Mic] [🔍 Andrew] [🔄 Refresh]
```

- **Win:** best friend is ⭐ MVP (if they're the match MVP: Dota's own MVP when known, via STRATZ) or 💪 best of us, with their best stat. Worst friend 🎒 got carried, plus their worst stat if they were below normal.
- **Loss:** everyone shows their worst stat, except the best friend if they were above normal (👍 best of us, with their best stat). Worst friend is 🗑 griefer.
- The stat picked is the one that moved their score most for their role.
- The stat comes with a joke built from the real numbers ("wasn't playing for 14 minutes"). In the 🔍 breakdown, players below normal get a roast under each weak stat. The jokes live in `bot/roasts.py`; add your own.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token. You can leave privacy mode on, because the bot only reacts to commands.
2. Put your squad in `friends.json`, and everyone turns on **Dota 2 → Settings → Social → Expose Public Match Data**.
3. Run it:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # put BOT_TOKEN in it
python -m bot
```

The bot uses long polling, so you don't need a public URL. Any small VPS, a Raspberry Pi or your PC works. Match data is cached in `bot.sqlite3` so repeat lookups are instant.

OpenDota goes down sometimes. With `STRATZ_API_KEY` in `.env` (free at [stratz.com/api](https://stratz.com/api)), the bot falls back to STRATZ for match lists and whole matches, and says so on the card ("came from STRATZ"). Scores from STRATZ are close but not identical: stuns are skipped (STRATZ counts them differently), and hero percentiles are rebuilt from games already in the cache. Use the key on one server only: STRATZ allows at most 2 IP addresses per account every 15 minutes.

The OpenDota free tier (no key) is enough for a friend group. The first `/month` call for a big group can take a minute because it fetches every match once. After that, matches come from the cache.

## Tests

```bash
pip install pytest
python -m pytest -q
```

## Deploying

GitHub Actions (`.github/workflows/ci.yml`) runs the tests on every push. When a
push to `master` passes, it SSHes into the server, which pulls the new code and
restarts the bot. If the tests fail, nothing is deployed.

On the server (Ubuntu, bot in `/home/ubuntu/tg-dota-rating-bot`, running as the
`dota-bot` systemd service), `/usr/local/bin/dota-autopull` does the update:
fast-forward to `origin/master`, reinstall requirements if they changed, restart.

The deploy SSH key is locked to that one script in `~/.ssh/authorized_keys`:

```
command="sudo /usr/local/bin/dota-autopull",restrict ssh-ed25519 AAAA... github-deploy
```

Repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | the server's static IP |
| `DEPLOY_SSH_KEY` | the private half of the deploy key |
| `DEPLOY_KNOWN_HOSTS` | `<ip> ssh-ed25519 AAAA...` from the server's `/etc/ssh/ssh_host_ed25519_key.pub` |

Without the secrets, the deploy step is skipped (tests still run).

## Layout

```
bot/scoring.py     rating formula (pure, no I/O) – the part to tweak
bot/benchmarks.py  fallback hero percentiles when OpenDota omits them
bot/role_factors.py per-position adjustment of hero benchmarks (generated, see scripts/)
bot/hero_stuns.py  normal stuns per minute for each hero
bot/opendota.py    API client + SQLite cache
bot/modes.py       which games count (no event/custom modes, bots or practice lobbies)
bot/service.py     glue: "last match of X", "games this week", ...
bot/render.py      message text
bot/roasts.py      the jokes
bot/us.py          /us: joins friends' match lists and works out the story
bot/us_text.py     /us: the story card and chapters (the words)
scripts/           rebuild role_factors.py from OpenDota data
bot/handlers.py    Telegram commands and buttons
bot/db.py          SQLite
```

Match data comes from [OpenDota](https://www.opendota.com).
