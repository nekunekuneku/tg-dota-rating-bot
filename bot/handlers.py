"""Telegram commands. The bot only ever speaks when someone asks it to."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from . import render, us, us_text
from .opendota import OpenDotaError
from .scoring import MatchRating
from .service import Friend, Service, find_friend, find_friends, parse_match_id

log = logging.getLogger(__name__)
router = Router()

MAX_N = 30  # most games /last and /ourlast list
MAX_TEXT = 4000  # Telegram allows 4096 characters

HELP = (
    "<b>Who threw?</b> Match verdicts for the squad. I only post when you ask.\n\n"
    "/last <code>[name] [N]</code> – someone's last game, or last N games\n"
    "/ourlast <code>[names] [N]</code> – the squad's last game (2+ of you), or last N. "
    "Names: only games they all played\n"
    "/match <code>&lt;id&gt;</code> – rate any match\n"
    "/week, /month – leaderboard\n"
    "/us <code>names</code> – the story of you playing together (6 months). "
    "One name: their best duo partners. No names: the squad's best and worst duos\n"
    "/scoring – how the score is calculated\n\n"
    "In lists: R ranked · N normal · T turbo · AD ability draft.\n"
    "Examples: <code>/last nick</code>, <code>/last nick 5</code>, <code>/ourlast 5</code>, <code>/ourlast nick andrew 3</code>. "
    "Leave the name out and I'll show buttons to pick who."
)


# -- keyboards ---------------------------------------------------------------


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def kb_summary(m: MatchRating, heroes: dict[int, str], friends: dict[int, str]) -> InlineKeyboardMarkup:
    rows = [[btn("👥 All players", f"m:{m.match_id}:a")]]
    targets = sorted((r for r in m.players if r.account_id in friends), key=lambda r: -r.score)[:6]
    if not targets:
        targets = [r for r in (m.mvp, *m.threw[:1]) if r]
    why = [
        btn(f"🔍 {render.short(friends.get(r.account_id) or heroes.get(r.hero_id, '?'), 14)}", f"m:{m.match_id}:w{r.slot}")
        for r in targets
    ]
    for i in range(0, len(why), 3):
        rows.append(why[i : i + 3])
    if not m.parsed:
        rows.append([btn("🔄 Refresh", f"m:{m.match_id}:r")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_all(m: MatchRating, heroes: dict[int, str]) -> InlineKeyboardMarkup:
    rows = []
    for radiant in (True, False):
        team = sorted((r for r in m.players if r.is_radiant == radiant), key=lambda r: r.position)
        rows.append([btn(render.short(heroes.get(r.hero_id, "?"), 8), f"m:{m.match_id}:w{r.slot}") for r in team])
    rows.append([btn("⬅️ Back", f"m:{m.match_id}:s")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_back(m: MatchRating) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[btn("⬅️ Back", f"m:{m.match_id}:s")]])


def kb_pick(roster: list[Friend], n: int) -> InlineKeyboardMarkup:
    """Name buttons for /last without a name; n = how many games."""
    buttons = [btn(f.name, f"p:{i}:{n}") for i, f in enumerate(roster)]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i : i + 3] for i in range(0, len(buttons), 3)])


def kb_open(match_ids: list[int]) -> InlineKeyboardMarkup:
    """Numbered buttons that open each game's card."""
    buttons = [btn(str(i), f"o:{mid}") for i, mid in enumerate(match_ids, 1)]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i : i + 5] for i in range(0, len(buttons), 5)])


def kb_highlights(rows: list[dict], days: int) -> InlineKeyboardMarkup | None:
    """Buttons that open the game / shame of the week as full cards."""
    best, worst = render.highlights(rows)
    if not best:
        return None
    period = "week" if days <= 7 else "month"
    buttons = [btn(f"🏆 Game of the {period}", f"o:{best[1].match_id}")]
    if worst[1].match_id != best[1].match_id:
        buttons.append(btn(f"🤡 Shame of the {period}", f"o:{worst[1].match_id}"))
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def roster_ids(svc: Service, who: list[Friend]) -> str:
    return ".".join(str(svc.roster.index(f)) for f in who)


def kb_story(svc: Service, who: list[Friend], current: str = "o") -> InlineKeyboardMarkup:
    """Chapter buttons under a /us card; the open chapter is marked."""
    ids = roster_ids(svc, who)
    buttons = [btn(("· " if key == current else "") + label, f"u:{ids}:{key}") for key, label in us_text.CHAPTERS]
    if current != "o":
        buttons.append(btn("📖 Story", f"u:{ids}:o"))
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i : i + 3] for i in range(0, len(buttons), 3)])


def kb_pairs(svc: Service, rows) -> InlineKeyboardMarkup | None:
    """One button per pair: opens that pair's story as a new message."""
    buttons = [btn(f"{a.name} + {b.name}", f"v:{roster_ids(svc, [a, b])}") for a, b, _ in rows[:12]]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i : i + 2] for i in range(0, len(buttons), 2)]) if buttons else None


# -- shared bits -------------------------------------------------------------


STALE_AFTER = 45 * 60  # a "latest" game older than this may mean OpenDota hasn't caught up


async def match_card(svc: Service, match_id: int, latest: bool = False) -> tuple[str, InlineKeyboardMarkup | None]:
    """latest=True: this was picked as someone's newest game, so warn if it looks old."""
    m = await svc.rate(match_id)
    if not m:
        asyncio.create_task(svc.od.request_parse(match_id))  # nudges OpenDota to fetch it
        return (
            "OpenDota doesn't have this match yet. New games usually show up a few minutes "
            "after they end. Try again soon, or check the match ID.",
            None,
        )
    if not m.parsed:
        asyncio.create_task(svc.od.request_parse(match_id))  # so Refresh has something to find later
    heroes = await svc.od.heroes()
    friends = svc.friends_map()
    text = render.summary(m, heroes, friends, await abilities_for(svc, m))
    if latest and time.time() - (m.start_time + m.duration) > STALE_AFTER:
        text += (
            f"\n\n🕐 <i>Newest game OpenDota has, ended {render.ago(m.start_time + m.duration)}. "
            "Played since? I've asked OpenDota to fetch it, try again in a minute or two.</i>"
        )
    return text, kb_summary(m, heroes, friends)


async def abilities_for(svc: Service, m: MatchRating) -> dict[int, str] | None:
    """Ability names, only fetched for Ability Draft games."""
    return await svc.od.ability_names() if m.game_mode == render.ABILITY_DRAFT else None


async def friend_card(svc: Service, f: Friend, n: int) -> tuple[str, InlineKeyboardMarkup | None]:
    """n == 1: that game's card. n > 1: a one-line-per-game list."""
    if n == 1:
        match_id = await svc.last_match_id(f.account_id)
        if not match_id:
            return f"No recent matches for {render.escape(f.name)}. Is Expose Public Match Data on?", None
        return await match_card(svc, match_id, latest=True)
    games = await svc.player_games(f.account_id, n, force=True)
    heroes = await svc.od.heroes()
    kb = kb_open([m.match_id for m, _ in games]) if games else None
    return render.history(f.name, games, heroes), kb


async def group_card(svc: Service, n: int, who: list[Friend] | None = None) -> tuple[str, InlineKeyboardMarkup | None]:
    """The squad's last game(s); with `who`, only games all of them played."""
    names = " + ".join(render.escape(f.name) for f in who or [])
    if who and len(who) > 1:
        empty = f"No game with {names} together in the last 6 months."
    elif who:
        empty = f"No game with {names} and another friend in the last 6 months."
    else:
        empty = "No game with 2+ of you together in the last 6 months."
    if n == 1:
        groups = await svc.group_matches(1, force=True, required=who)
        if not groups:
            return empty, None
        return await match_card(svc, groups[0].match_id, latest=True)
    items = await svc.group_history(n, force=True, required=who)
    if not items:
        return empty, None
    heroes = await svc.od.heroes()
    title = "Last game together" if len(items) == 1 else f"Last {len(items)} games together"
    if who:
        title += f" with {names}"
    kb = kb_open([g.match_id for g, _ in items])
    named = [f.account_id for f in who] if who else None
    return render.our_history(items, heroes, svc.friends_map(), title, named), kb


def parse_args(args: str | None) -> tuple[str, int]:
    """'nick 5' / '5 nick' / '5' / 'nick' -> (name, count). Small numbers are counts."""
    name, n = [], 1
    for word in (args or "").split():
        if word.isdigit() and int(word) <= 100:
            n = int(word)
        else:
            name.append(word)
    return " ".join(name), max(1, min(MAX_N, n))


def resolve(svc: Service, name: str) -> Friend | str | None:
    """Friend, an error message, or None if no name was given."""
    if not name.strip():
        return None
    hit = find_friend(svc.roster, name)
    if isinstance(hit, Friend):
        return hit
    if isinstance(hit, list):
        return "Did you mean " + " or ".join(render.escape(f.name) for f in hit) + "?"
    return f"No one called “{render.escape(name.strip())}” on the list."


async def typing(message: Message) -> None:
    try:
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    except TelegramBadRequest:
        pass


def fit(text: str) -> str:
    """Cut a long list at a line break so Telegram takes it (lines are self-contained HTML)."""
    if len(text) <= MAX_TEXT:
        return text
    return text[: text.rfind("\n", 0, MAX_TEXT - 2)] + "\n…"


async def reply_with(message: Message, builder, *args) -> None:
    await typing(message)
    try:
        text, kb = await builder(*args)
    except OpenDotaError as e:
        text, kb = str(e), None
    await message.reply(fit(text), reply_markup=kb)


# -- commands ----------------------------------------------------------------


@router.message(CommandStart())
@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.reply(HELP)


@router.message(Command("scoring"))
async def cmd_scoring(message: Message) -> None:
    await message.reply(render.scoring_help())


@router.message(Command("last"))
async def cmd_last(message: Message, command: CommandObject, svc: Service) -> None:
    name, n = parse_args(command.args)
    target = resolve(svc, name)
    if target is None or isinstance(target, str):
        await message.reply(target or "Whose?", reply_markup=kb_pick(svc.roster, n))
        return
    await reply_with(message, friend_card, svc, target, n)


@router.message(Command("ourlast"))
async def cmd_ourlast(message: Message, command: CommandObject, svc: Service) -> None:
    names, n = parse_args(command.args)
    who = None
    if names:
        who = find_friends(svc.roster, names)
        if isinstance(who, str):
            await message.reply(render.escape(who))
            return
    await reply_with(message, group_card, svc, n, who)


@router.message(Command("match"))
async def cmd_match(message: Message, command: CommandObject, svc: Service) -> None:
    match_id = parse_match_id(command.args or "")
    if not match_id:
        await message.reply("Usage: <code>/match 8012345678</code>")
        return
    await typing(message)
    try:
        text, kb = await match_card(svc, match_id)
    except OpenDotaError as e:
        text, kb = str(e), None
    await message.reply(fit(text), reply_markup=kb)


async def period(message: Message, svc: Service, days: int) -> None:
    status = await message.reply(f"⏳ Crunching the last {days} days for {len(svc.roster)} players…")
    last_edit = time.monotonic()

    async def progress(done: int, total: int) -> None:
        # Uncached games take OpenDota a second or two each, so say how far along we are.
        nonlocal last_edit
        if done < total and time.monotonic() - last_edit > 4:
            last_edit = time.monotonic()
            with contextlib.suppress(Exception):
                await status.edit_text(f"⏳ Crunching the last {days} days… {done}/{total} games")

    try:
        rows = await svc.period(days, progress)
        heroes = await svc.od.heroes()
        await status.edit_text(render.week(rows, heroes, days), reply_markup=kb_highlights(rows, days))
    except OpenDotaError as e:
        await status.edit_text(str(e))


@router.message(Command("week"))
async def cmd_week(message: Message, svc: Service) -> None:
    await period(message, svc, 7)


@router.message(Command("month"))
async def cmd_month(message: Message, svc: Service) -> None:
    await period(message, svc, 30)


@router.message(Command("us"))
async def cmd_us(message: Message, command: CommandObject, svc: Service) -> None:
    text = (command.args or "").strip()
    who = find_friends(svc.roster, text) if text else []
    if isinstance(who, str):
        await message.reply(render.escape(who))
        return
    if len(who) >= 2:
        await story_reply(message, svc, who)
        return
    await typing(message)
    try:
        rows = await us.pairs(svc.od, svc.roster)
    except OpenDotaError as e:
        await message.reply(str(e))
        return
    if who:
        f = who[0]
        rows = us_text.sort_pairs([(a, b, r) if a == f else (b, a, r) for a, b, r in rows if f in (a, b)], 5)
        await message.reply(us_text.pairs_card(rows, f.name), reply_markup=kb_pairs(svc, rows))
    else:
        rows = us_text.sort_pairs(rows, 10)
        await message.reply(us_text.pairs_card(rows), reply_markup=kb_pairs(svc, rows))


async def story_reply(message: Message, svc: Service, who: list[Friend]) -> None:
    """Post a /us story card. The first one for a group can take a while (rates up to 30 games)."""
    label = " + ".join(f.name for f in who)
    status = await message.reply(f"📖 Reading 6 months of {render.escape(label)}…")
    last_edit = time.monotonic()

    async def progress(done: int, total: int) -> None:
        nonlocal last_edit
        if done < total and time.monotonic() - last_edit > 4:
            last_edit = time.monotonic()
            with contextlib.suppress(Exception):
                await status.edit_text(f"📖 Rating your last {total} games together… {done}/{total}")

    try:
        s = await us.build(svc.od, who, svc.roster, progress)
        heroes = await svc.od.heroes()
    except OpenDotaError as e:
        await status.edit_text(str(e))
        return
    kb = kb_story(svc, who) if s.record.n >= us_text.MIN_GAMES else None
    await status.edit_text(us_text.story(s, heroes), reply_markup=kb)


# -- buttons -----------------------------------------------------------------


async def edit(cb: CallbackQuery, text: str, kb: InlineKeyboardMarkup | None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            raise


@router.callback_query(F.data.startswith("p:"))
async def on_pick(cb: CallbackQuery, svc: Service) -> None:
    """A name was tapped under 'Whose?'."""
    try:
        _, idx, n = cb.data.split(":")
        friend, n = svc.roster[int(idx)], max(1, min(MAX_N, int(n)))
    except (ValueError, IndexError):
        await cb.answer()
        return
    await cb.answer(f"Loading {friend.name}…")
    try:
        text, kb = await friend_card(svc, friend, n)
    except OpenDotaError as e:
        text, kb = str(e), None
    await edit(cb, fit(text), kb)


@router.callback_query(F.data.startswith("o:"))
async def on_open(cb: CallbackQuery, svc: Service) -> None:
    """Number tapped under a history list: post that game's card as a reply."""
    try:
        match_id = int(cb.data.split(":")[1])
    except (ValueError, IndexError):
        await cb.answer()
        return
    await cb.answer()
    try:
        text, kb = await match_card(svc, match_id)
    except OpenDotaError as e:
        text, kb = str(e), None
    await cb.message.reply(fit(text), reply_markup=kb)


@router.callback_query(F.data.startswith("m:"))
async def on_match_button(cb: CallbackQuery, svc: Service) -> None:
    try:
        _, mid, view = cb.data.split(":", 2)
        match_id = int(mid)
    except ValueError:
        await cb.answer()
        return

    note = None
    try:
        if view == "r":
            # Don't wait on the parse request: OpenDota can sit on it for 30s+,
            # and Telegram drops a button answer after ~15s.
            asyncio.create_task(svc.od.request_parse(match_id))
            m = await svc.rate(match_id, force=True)
            if m and not m.parsed:
                note = "Not parsed yet. Asked OpenDota to parse it, try again in a few minutes."
            view = "s"
        else:
            m = await svc.rate(match_id)
    except OpenDotaError as e:
        await cb.answer(str(e), show_alert=True)
        return
    if not m:
        await cb.answer("Match not found", show_alert=True)
        return

    heroes = await svc.od.heroes()
    friends = svc.friends_map()
    if view == "a":
        text, kb = render.all_players(m, heroes, friends), kb_all(m, heroes)
    elif view.startswith("w"):
        r = m.player_by_slot(int(view[1:]))
        if not r:
            await cb.answer()
            return
        text, kb = render.why(m, r, heroes, friends), kb_back(m)
    else:
        text, kb = render.summary(m, heroes, friends, await abilities_for(svc, m)), kb_summary(m, heroes, friends)

    await edit(cb, text, kb)
    with contextlib.suppress(TelegramBadRequest):  # too late to answer: the card is updated anyway
        await cb.answer(note or None, show_alert=bool(note))


def parse_who(svc: Service, ids: str) -> list[Friend] | None:
    try:
        who = [svc.roster[int(i)] for i in ids.split(".")]
    except (ValueError, IndexError):
        return None
    return who if len(who) >= 2 else None


@router.callback_query(F.data.startswith("u:"))
async def on_us(cb: CallbackQuery, svc: Service) -> None:
    """A chapter button under a /us card: swap the card for that chapter."""
    _, ids, key = (cb.data.split(":") + ["", ""])[:3]
    who = parse_who(svc, ids)
    if not who:
        await cb.answer()
        return
    await cb.answer()  # building can take a moment if the cache went stale
    try:
        s = await us.build(svc.od, who, svc.roster)
        heroes = await svc.od.heroes()
    except OpenDotaError as e:
        await cb.message.reply(str(e))
        return
    text = us_text.story(s, heroes) if key == "o" else us_text.chapter(s, key, heroes)
    await edit(cb, text, kb_story(svc, who, key))


@router.callback_query(F.data.startswith("v:"))
async def on_pair(cb: CallbackQuery, svc: Service) -> None:
    """A pair tapped under /us: post their story."""
    who = parse_who(svc, cb.data[2:])
    await cb.answer()
    if who:
        await story_reply(cb.message, svc, who)
