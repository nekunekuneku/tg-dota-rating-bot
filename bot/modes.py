"""Which games count. Event and custom modes (seasonal events, Overthrow and the like),
bot games and practice lobbies are left out everywhere: /last, /us, /week, the group views.

A whitelist, so a new event mode Valve invents is left out without a code change.
"""

from __future__ import annotations

REAL_MODES = {1, 2, 3, 4, 5, 16, 18, 22, 23}  # AP, CM, RD, SD, AR, CD, AD, ranked AP, turbo
SKIP_LOBBIES = {1, 4}  # practice lobbies, bots


def is_real_game(row: dict) -> bool:
    """For a match-list row or a match. A row that doesn't say its mode is kept."""
    mode, lobby = row.get("game_mode"), row.get("lobby_type")
    return (mode is None or mode in REAL_MODES) and lobby not in SKIP_LOBBIES
