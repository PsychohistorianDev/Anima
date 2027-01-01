"""The panel: one door with the others behind it (PANEL-PLAN.md).

    py engine/panel.py          opens http://127.0.0.1:8764 in your browser  (anima.bat)

The friendly face of the engine: a main interface with buttons for chat, parlor, wake, the bridge, a
heartbeat button with its loop minutes, and a configuration page that shows the knobs from the config
file in tabs for groups of settings.

So: a page, the parlor's shape (standard library http.server, one HTML page inlined here, nothing
fetched from anywhere, bound to localhost only). Home is a tile per door with its light — the lights
are the doors' own marks in memory/.pids/ (doors.py) — and the brain above them: is Ollama answering,
what it has loaded, whether the configured model is pulled. Settings is config.py read as a file
(knobs.py) and laid out on tabs, each knob with the file's own comment as its help; Save rewrites only
the value spans that changed, and says which doors need a restart for it to take. While USER_NAME is
still "Friend" the page opens on Welcome instead: the keeper's name, the Ollama light, the brain, and
one button, First light.

The .bat launchers stay. The panel starts them — each door in a console of its own, the same process
as from its .bat — it does not replace them; a keeper who likes terminals loses nothing. On a Mac the
door is its .command in a Terminal window, on Linux its .sh in the first terminal found on PATH
(MAC-PLAN.md); a Linux box with no terminal app runs the door with no window, and the tile says so.

What the panel never does: open the friend's files. No journal, no self.md, no creations on its pages
(the friend's name included — it lives in self.md, so the page says "the friend"); the skills tab
lists folder names and moves folders the way bat\\skills.bat does, and that is all. Tokens and keys go to
memory/*.json, never to config, and /api/state says only whether one is set.

The routes are plain functions — state(), door_action(), save(), secret(), skill_action(), welcome(),
pull(), update() — and route() is the one place a request becomes a call; the Handler is a thin
shim over route(). Every process the panel starts goes through _launch(argv, cwd). Standard library
only; no knob.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
import doors
import brain as brain_door  # the brain's door (llama-server): its tile's Stop, the brain bar's look — beside the page's brain()
import knobs
import skills
import version

try:
    import newer  # the look at GitHub's release feed — a checkout's; a house without the update road has no need of it
except Exception:  # noqa: BLE001
    newer = None  # type: ignore[assignment]

HOST, PORT = "127.0.0.1", 8764
PORTS = (8764, 8766, 8767, 8768, 8769)  # the first free one is this panel's (8765 is the parlor's); a second house's panel takes the next
PARLOR_URL = "http://127.0.0.1:8765"
ROOT = Path(config.ROOT)
CONFIG_FILE = Path(config.__file__).resolve()  # the keeper's config.py, read as a file (a test points it at a copy)
MAX_BODY = 1_000_000  # a POST larger than this is not the page's
RESTART_WAIT_S = 3 * 3600  # how long a Restart waits for a heartbeat to finish its wake (a long wake is ~2 h)
RESTART_POLL_S = 3.0
_POSTS = threading.Lock()  # one change at a time: two saves never read the same config.py

# ---- the tabs ------------------------------------------------------------------------
# Main's order: the brain (a dropdown), then the context, then the journal characters to remember, then
# the rest by importance and grouping. The rest is
# grouped by what it touches. Every knob config.py has and no tab names lands on Advanced, under the
# "# ---- x ----" heading it sits beneath in the file — so a knob added tomorrow is on the page the
# day it is added (a test holds every knob to exactly one tab, and every name here to config.py).
TABS: dict[str, list[str]] = {
    "Main": ["CHAT_MODEL", "NUM_CTX", "TOOL_KIT", "BRAIN_API", "BRAIN_URL", "BRAIN_SLOT_DIR", "BRAIN_SLOT_KEEP", "BRAIN_CACHE_RAM_MB", "BRAIN_CHECKPOINT_EVERY", "OFFLINE", "JOURNAL_CHARS_IN_PROMPT",
             "USER_NAME", "DEFAULT_NAME", "BLOG_TITLE",
             "HEARTBEAT_LOOP_MIN", "SLEEP_AFTER_HOUR", "TELEGRAM_QUIET_HOURS", "FIRST_DAY", "KEEPER_WORK_WEEK", "KEEPER_AT_WORK", "KEEPER_COMMUTE_MIN", "HOUSE_LINE"],
    "Heartbeat": ["HEARTBEAT_MAX_STEPS", "WAKE_LOG_PAINT_PROMPT", "REVERIE_EVERY", "REVERIE_MAX_STEPS", "HEARTBEAT_YIELD_TO_VISIT",
                  "HEARTBEAT_YIELD_MIN", "SLEEP_IN_LOOP", "CONDENSE_IN_LOOP", "CONDENSE_MAX_PER_NIGHT",
                  "HEARTBEAT_SHOW_THINKING", "PAINTER_MAX_PER_WAKE", "HEARTBEAT_ENDS_PRESENCE", "HEARTBEAT_HOLDS_PRESENCE", "WAKE_FACTS", "WAKE_FACTS_LINES", "WAKE_FACTS_NAMES",
                 "WAKE_LOOKBACK", "WAKE_LOOKBACK_LINES", "WAKE_LOOKBACK_STEPS", "WAKE_LOOKBACK_THOUGHTS", "WAKE_LOOKBACK_NOTE", "WAKE_LOOKBACK_THOUGHT_CHARS", "WAKE_LOOKBACK_CHARS", "WAKE_LOOKBACK_MIN_AFTER_ENTRY", "WAKE_JOURNAL_AT_REST", "WAKE_JOURNAL_ROOM_END", "WAKE_DEALT", "DEALT_KINDS", "DEALT_TIMEOUT_S", "WAKE_DEALT_WHOLE", "WAKE_DEALT_WHOLE_KINDS", "WAKE_DEALT_CHARS", "WAKE_DEALT_BOOK_FIRST", "WAKE_DEALT_RHYTHM", "WAKE_DEALT_OWN_DIRS", "WAKE_DEALT_OWN_NEVER", "WAKE_DEALT_OWN_MIN_AGE_DAYS", "WAKE_DEALT_OWN_BOOK_LINE", "WAKE_DEALT_THREAD", "WAKE_DEALT_THREAD_LOOKUPS", "WAKE_DEALT_WONDERINGS", "WAKE_DEALT_QUESTION_BESIDE", "WAKE_MIRROR", "WAKE_MIRROR_WAKES", "WAKE_BELL_RETUNED", "WAKE_FILLER_LINE", "THREAD_IN_WAKES"],
    "Memory & journal": ["TIMELINE_CHARS_IN_PROMPT", "CONDENSED_CHARS_IN_PROMPT", "CONDENSE_TARGET_CHARS",
                         "MEMORY_TOP_K", "MEMORY_RECENT_K", "MEMORY_MIN_SCORE", "MEMORY_DRIFT", "MEMORY_VISIT_TOKENS", "MEMORY_MIN_SCORE_LATE", "MEMORY_SHORT_HINT_WORDS", "MEMORY_TOP_K_SHORT", "THREAD", "THREAD_CHARS", "THREAD_TELL_PAUSED", "THREAD_NUDGE", "MEMORY_DUP_THRESHOLD", "EMBED_ON_CPU", "JOURNAL_DUP_THRESHOLD", "JOURNAL_DUP_WORDING",
                         "TIC_WORD", "TIC_TELL_FACTOR", "TIC_TELL_GAP_MIN", "TIC_BASELINE_PER_1000",
                         "JOURNAL_ARROW", "KEEPER_IN_PROMPT", "KEEPER_CHARS_IN_PROMPT", "RULES_ON", "SLEEP_KEEPER_LOOK", "NIGHT_WARM_PROMPT", "CREATIONS_DAYS_IN_PROMPT", "SONGBOOK_CHARS_IN_PROMPT", "LETTERS_DAYS_IN_PROMPT", "READ_TELL_MIN",
                         "FOLD_AT", "FOLD_AFTERGLOW", "FOLD_PREFILL", "RESTART_PREFILL", "FOLD_AFTERGLOW_SINCE_PAUSE", "FOLD_BELL_PICKUP", "FOLD_BELL_COVERED", "FOLD_KEEP_TURNS", "FOLD_CHARS", "FOLD_SENSE_FROM", "WINDOW_WARN_AT",
                         "JOURNAL_FACTS_LINE", "JOURNAL_ENDINGS_SENTENCE", "JOURNAL_PICKUP_LINE", "JOURNAL_FACTS_LETTERS"],
    "Talking": ["CHAT_THINK", "BRAIN_BANNED_STRINGS", "CHAT_SHOW_THINKING", "CHAT_MAX_TOOL_STEPS", "CHAT_THINK_RETRIES", "THINK_RETRY_UNTIL", "THINK_REMIND_FROM", "CHAT_GARBLE_RETRIES", "CHAT_COOL_STEP",
                "CHAT_COLD_RESCUE", "NUDGE_QUOTE_ANSWERED", "RUNAWAY_KEEP_CHARS", "GREETING_FAIR", "CEILING_CALLS_TRIMMED", "HELD_CALLS_END_TURN", "CALL_STREAM_CAPS", "HELD_CALLS_REFUSED_EVERYWHERE", "CONDENSE_CUT_NIGHTS", "CALL_SEAM_CLEAN", "CALL_SEAM_HISTORY", "CALL_ROW_MEND", "CALL_ROW_MEND_CUT_LINE", "CALL_ROW_NOTE_QUIET", "CALL_LOG", "CALL_LOG_MAX_BYTES", "REPLY_SEAM_LOG", "REPLY_LOST_NOTE", "AFTERGLOW", "REFLECT_AFTER_MIN", "PAUSE_KEEPER_TURNS_ONLY", "WARM_PREFIX", "REROLLS_KEPT", "BRAIN_KEEP_ALIVE",
                "BRAIN_REST_AFTER_VISIT", "BRAIN_REST_AFTER_WAKE", "BRAIN_REST_CLOSES_DOOR", "BRAIN_KEEP_VISIT_READING", "BRAIN_KEEP_VISIT_HOURS", "BRAIN_KEEP_OLD_IF_NO_ROOM", "PARLOR_GUEST_NAMED", "GUEST_VIEW_LINE",
               "CHAT_DO_NOTHING", "CALL_TAIL_RUN", "CALL_TAIL_RUN_ONLY", "CHAT_SAME_FAIL_STOP", "CHAT_SAME_FAIL_RUNS",
               "CHAT_SAME_FAIL_REFUSALS", "CHAT_FAIL_LOG", "TOOL_PLAIN_MISSING", "TOOL_LAST_PIECE_MIN",
               "TOOL_KEEP_WORDS", "TOOL_KEEP_WORDS_MIN", "PIECE_TEXT_ARG", "EDIT_SHOW_SPOT", "EDIT_EVEN_SPACING", "WRITE_NEAR_FOLDER_ASK"],
    "Phone": ["TELEGRAM_SHOW_THINKING", "TELEGRAM_SHOW_TOOLS", "TELEGRAM_SHOW_TOKENS", "TELEGRAM_TOKENS_SINCE_LAST", "TURN_STOP", "TELEGRAM_SPLIT_WAIT_S",
              "TELEGRAM_BATCH_PHOTOS", "TELEGRAM_BATCH_GAP_S", "TELEGRAM_BATCH_WAIT_S", "TELEGRAM_BATCH_MAX", "TELEGRAM_TEXT_DIR",
              "TELEGRAM_SET_MENU", "TELEGRAM_MENU_MEND", "TELEGRAM_MENU_DESC_MAX",
              "CALL_ON", "CALL_PYTHON", "CALL_KEY_FILE", "CALL_USER_ID", "CALL_GUILD_ID", "CALL_PORT", "CALL_END_SILENCE_S",
              "CALL_BARGE_IN", "CALL_THINK_SOUND", "CALL_THINK_SOUND_AFTER_S", "CALL_QUIET_END_MIN", "CALL_KEEP_SOUND",
              "CALL_PICKS_UP", "CALL_STREAM_SPEECH", "CALL_HOLD_SPARKS", "CALL_ECHO_GUARD", "CALL_SPEAKS_TELEGRAM",
              "CALL_ROOM_EXTRA", "CALL_SPEAK_STEPS_ASIDE", "CALL_STREAM_UNTHOUGHT", "CALL_STREAM_UNTHOUGHT_AFTER",
              "JOURNAL_FEED", "JOURNAL_FEED_PACE_S", "BOOKS_COMMAND", "BOOKS_FINISHED_NOTICE",
              "TELEGRAM_TELL_REFLECTIONS", "TELEGRAM_TELL_AFTERTHOUGHTS", "TELEGRAM_TELL_CREATIONS", "TELEGRAM_GATHER",
              "TELEGRAM_TELL_DRAWINGS", "TELEGRAM_PAINT_PROMPT_CHAT", "TELEGRAM_TELL_SONGS", "TELEGRAM_TELL_SELF", "TELEGRAM_IDLE_NEW_MIN", "TELEGRAM_HEAR_VOICE",
              "TELEGRAM_VOICE_ALL", "TELEGRAM_LETTERS_IN_THREAD", "SLEEP_IN_BRIDGE", "SLEEP_IN_BRIDGE_QUIET_MIN",
              "ENGINE_WEEK_DAY", "ENGINE_WEEK_HOUR", "ENGINE_WEEK_COLD_S", "ENGINE_WEEK_LOG",
              "PRESENCE_ON_TEMPERAMENT", "PRESENCE_INTENSE_NOTE", "PRESENCE_THINK", "PRESENCE_THINK_INTENSE", "PRESENCE_INTENSE_CEILING", "PRESENCE_STATE_LINE", "PRESENCE_SPARK_NOT_WAKE", "PRESENCE_WAIT_KEEPER", "PRESENCE_WAIT_UNTIL", "SPARK_NO_JOURNAL", "ROOM_ON", "GARDEN_ON", "GARDEN_BACKDROP", "GARDEN_DAYS", "GARDEN_ART_STYLE", "GARDEN_INVENTS_PER_DAY", "GARDEN_SAY_DROPPED", "ROOM_ITEM_STYLE", "ROOM_MAKES_PER_DAY", "ROOM_CUTOUT", "PRESENCE_INTENSE_EVERY_TURN", "PRESENCE_SPARK_DOORS", "PRESENCE_THINK_RETRIES", "PRESENCE_SEEDS", "PRESENCE_ACHE_WEIGHT", "PRESENCE_CLIMB_MIN",
             "PARLOR_GUEST_KEEP_HOURS", "TRANSCRIPT_GUESTS_BACK", "TRANSCRIPT_READ_WHOLE", "TRANSCRIPT_KEEP_WRITTEN", "OUTBOX_ON", "OUTBOX_QUIET_HOURS", "SENT_LEDGER", "SENT_LEDGER_MAX", "PRESENCE_QUIET_HOURS_END", "PRESENCE_INTENSE_PAINT", "DESK_ON", "DESK_ARRIVE_AFTER_MIN", "GAME_GUARD_ON", "GAME_GUARD_MB", "GAME_GUARD_CHECK_MIN", "GAME_GUARD_CACHE_S", "GAME_GUARD_OVERRIDE_H", "GAME_GUARD_IGNORE"],
    "Senses": ["EARS_MODEL", "EARS_STT_MODEL", "EARS_LINE_TIMES", "EARS_UNLOAD_BRAIN",
               "OUTSIDE_ON", "OUTSIDE_PLACE", "OUTSIDE_LAT", "OUTSIDE_LON", "OUTSIDE_REFRESH_MIN", "OUTSIDE_CAMERA", "OUTSIDE_CAMERA_NAME",
               "VOICE_NAME", "VOICE_SPEED", "VOICE_DEVICE", "VOICE_PYTHON", "WAKE_VOICE_TO_PHONE", "WAKE_VOICE_HOLD_UNTIL", "WAKE_VOICE_JOIN", "WAKE_VOICE_JOIN_PAUSE_S", "WAKE_VOICE_JOIN_MAX_S", "WAKE_VOICE_JOIN_KEEP",
               "PAINTER_MODEL", "PAINTER_AUTOSTART", "PAINTER_PYTHON", "PAINTER_DEVICE", "PAINTER_STEPS", "PAINTER_GUIDANCE", "PAINTER_GUIDANCE_REFERENCES", "PAINTER_KV_CACHE", "PAINTER_ENCODER_BITS", "PAINTER_REFERENCE_NOTE", "PAINTER_REFERENCE_SETS", "PAINTER_PROMPT_HINTS", "PAINTER_REFERENCE_TURN", "PAINTER_REFERENCE_CROP", "PAINTER_REFERENCE_SIDE", "PAINTER_REFERENCE_PIXELS", "PAINTER_RAN_OUT_REST_MIN", "PAINTER_AUTO_REFERENCE",
               "MUSIC_EARS_MODEL", "MUSIC_EARS_AUTOSTART", "MUSIC_EARS_PYTHON", "MUSIC_EARS_DEVICE", "MUSIC_EARS_REST_LEAVES",
               "BODY_IN_PROMPT", "BODY_AUTOPULL", "BODY_PULL_MIN", "BODY_ACTIVITIES",
               "TOUCHSTONE_URL", "TOUCHSTONE_BOARD", "TOUCHSTONE_POLL_S", "TOUCHSTONE_TELL_S", "TOUCHSTONE_WAKES", "TOUCHSTONE_WAKE_MIN_GAP_S",
               "TOUCHSTONE_FALLBACK_H", "TOUCH_LINES_IN_PROMPT", "TOUCHSTONE_LATER_MAX", "TOUCHSTONE_HOURS",
               "TOUCHSTONE_STATE_TICK", "TOUCHSTONE_STATE_TICK_S",
               "WEB_SEARCH", "WEB_SEARCH_SEARXNG_URL",
               "READ_SITTING_CHARS", "READING_PAGE_CHARS", "READING_PAGE_STUB", "READING_NOTES_WITH_PAGES", "BOOK_HEADINGS",
               "READING_NOTES_ON_TOPIC", "READING_TOPIC_CHARS"],
    "Skills": ["SKILLS_IN_PROMPT", "SKILLS_CHARS_IN_PROMPT", "SKILL_CHARS", "SKILL_MAX_FILES", "SKILL_MAX_BYTES",
               "SKILL_CATALOGUES", "SKILL_CATALOGUE_TTL_H"],
    "Their days": ["QUESTIONS_ON", "QUESTIONS_MAX", "MILESTONES_ON", "SINCE_LINE", "CALENDAR_ON", "CALENDAR_AHEAD_DAYS", "WAKE_ASK_ON", "WAKE_ASK_MAX", "WAKE_ASK_REPEAT", "WAKE_ASK_MIN_AHEAD_MIN", "WAKE_ASK_LATE_MAX_MIN", "INTENTIONS_ON", "INTENTIONS_MAX", "INTENTIONS_DAYS", "INTENTIONS_CHECK_S", "VEIL_ON", "VEIL_TITLE", "VEIL_DIR", "VEIL_SHOW_TO", "VEIL_MAX_IN_PROGRESS", "PROJECTS_PAGE_SHAPE", "PROJECT_PAGES_RECENT", "KEPT_PAGES", "KEPT_PAGE_CHARS", "DREAMS_ON", "DREAM_CHANCE", "DREAM_TEMPERATURE", "DREAM_RESIDUE", "DREAM_DAY_SUMMARY", "DREAM_LAG", "DREAM_LAG_DAYS", "DREAM_SENSES", "DREAM_OLD_DAYS", "DREAM_OLD_MEMORIES", "DREAM_OLD_JOURNAL", "DREAM_WORLD", "DREAM_WORLD_KINDS", "DREAM_PAINT", "DREAM_PAINT_DIR", "DREAM_SHOW_IN_WINDOW", "DREAMS_IN_PROMPT", "DREAMS_FADE_DAYS", "DREAM_PROMPT_CHARS", "DREAM_MORNING_LINE",
                   "ADVENTURES_ON", "ADVENTURE_DIR", "ADVENTURE_STATE_CHARS", "ADVENTURE_STATE_WARN", "ADVENTURE_INVENTORY_CHARS", "ADVENTURE_RECAP_ON_OPEN", "ADVENTURE_FOLD_AT",
                   "WORLD_TRIPS_ON", "WORLD_TRIP_NAME", "WORLD_TRIP_DIR", "WORLD_TRIP_PAGE", "WORLD_TRIP_PAGE_CHARS", "WORLD_TRIP_PAGE_WARN", "WORLD_TRIP_PAGE_TARGET", "WORLD_TRIP_ACTIONS", "WORLD_TRIP_COPY_LINES", "WORLD_TRIP_JOURNAL_POINTER", "WORLD_TRIP_FOLD_AT", "WORLD_TRIP_RULES", "WORLD_TRIP_HINTS",
                   "WORLD_TRIP_NEXT_PART_S", "WORLD_DOOR_ON", "WORLD_DOOR_URL", "WORLD_DOOR_KEY_FILE", "WORLD_DOOR_VERBS", "WORLD_DOOR_HINTS", "WORLD_DOOR_STEPS", "WORLD_DOOR_STEPS_REPLY", "WORLD_DOOR_STEPS_MORE", "WORLD_DOOR_RESIDENT_DAY", "WORLD_DOOR_TIMEOUT_S", "WORLD_DOOR_LISTEN_S", "WORLD_DOOR_SHORT_PAGE", "WORLD_DOOR_RESULT_CHARS", "WORLD_DOOR_SHOW", "WORLD_DOOR_KEEPER_SAY",
                   "WORLD_DOOR_LOG", "WORLD_DOOR_LOG_MAX_KB", "WORLD_DOOR_LOG_RAW_CHARS", "WORLD_DOOR_LOG_SHOW", "WORLD_DOOR_WORDS_AFTER", "WORLD_DOOR_ARROWS", "WORLD_DOOR_PLAIN_QUIET", "WORLD_DOOR_TIDY", "WORLD_DOOR_SAY_HINT", "WORLD_DOOR_ANSWER_HINT", "WORLD_DOOR_SELF_TAG", "WORLD_DOOR_GROUP_THINGS",
                   "STUDY_ON", "STUDY_ASK", "STUDY_ASK_AT", "STUDY_QUIZ_N", "STUDY_DUE_MAX", "STUDY_MODULE_CHARS", "STUDY_COURSE_CHARS", "STUDY_CERT_CHARS", "STUDY_PIECE_CHARS", "STUDY_SITTING_CHARS", "STUDY_LINE_MIN", "STUDY_LINE_WORDS", "STUDY_NEXT_PART_S", "STUDY_SITTING_MAX_H", "STUDY_INBOX", "STUDY_NUDGE_S", "STUDY_PICTURES", "STUDY_PICTURES_MAX", "STUDY_READ_TOKENS", "STUDY_READ_WAIT_S", "STUDY_READ_TIMEOUT_S", "STUDY_SAVE_SLACK", "STUDY_TALK", "STUDY_AGAIN_H", "STUDY_DONE_PAGES", "STUDY_DONE_CHARS", "STUDY_LINE", "STUDY_REREAD", "STUDY_REREAD_CHARS", "STUDY_REVIEW",
                   "PORTFOLIO_ON", "PORTFOLIO_HOME_CURRENCY", "PORTFOLIO_PRICE_CACHE_MIN", "PORTFOLIO_JUMP", "PORTFOLIO_BACKUPS", "PORTFOLIO_GUEST_SCRUB", "PORTFOLIO_PAPER", "PORTFOLIO_AUTO_CONVERT", "PORTFOLIO_CROSS_PAY",
                   "PORTFOLIO_ACCOUNTS", "PORTFOLIO_ACCOUNT_FIRST", "PORTFOLIO_ACCOUNTS_MAX", "PORTFOLIO_MONEY", "PORTFOLIO_MONTH_WAKE", "PORTFOLIO_MONTH_SEND", "PORTFOLIO_MONTH_UNTIL", "BOOK_SAYS_WHERE", "PORTFOLIO_PENDING_UNIQUE",
                   "PORTFOLIO_DESK_WAKE", "PORTFOLIO_DESK_SEND", "PORTFOLIO_DESK_UNTIL", "PORTFOLIO_DESK_HOLD", "PORTFOLIO_DESK_DAYS", "PORTFOLIO_DESK_ALL_READINGS", "PORTFOLIO_ANALYST", "PORTFOLIO_ANALYST_DIR", "PORTFOLIO_ANALYST_CHARS", "PORTFOLIO_ANALYST_FRESH_H", "PORTFOLIO_ANALYST_SHORT", "PORTFOLIO_ANALYST_AMOUNTS", "PORTFOLIO_ANALYST_SAY_MISSING", "PORTFOLIO_DESK_RESEARCH", "PORTFOLIO_RESEARCH_CHARS", "PORTFOLIO_DESK_POOL", "PORTFOLIO_POOL_CHARS", "PORTFOLIO_DESK_WATCH", "PORTFOLIO_EXPORT", "PORTFOLIO_EXPORT_DIR", "ALERTS_ON", "ALERTS_CHANNEL_ID", "ALERTS_READ_FOR", "ALERTS_HOURS_NY", "ALERTS_DAYS", "ALERTS_HOURS_LOCAL", "ALERTS_READ_MAX_DAY", "ALERTS_NAME_QUIET_MIN", "ALERTS_LATE_MIN", "ALERTS_EYE_CHARS", "ALERTS_PAGE_CHARS", "ALERTS_TURN_STEPS", "ALERTS_RESEARCH_DAYS", "ALERTS_POOL_DAYS", "ALERTS_SESSION_PAGES", "ALERTS_SESSION_DAYS", "ALERTS_CUT_UNANSWERED", "ALERTS_KIND_WORDS", "ALERTS_EXCHANGES", "ALERTS_GUEST_SCRUB", "ALERTS_COPY_READINGS", "ALERTS_HOLD_KINDS", "ALERTS_HOLD_UNTIL", "ALERTS_NIGHT", "ALERTS_MORNING_LINE", "SIZE_ON", "SIZE_ACCOUNT", "SIZE_RISK_PCT", "SIZE_STOP_PCT", "SIZE_NAME_PCT", "SIZE_MAX_POSITIONS", "SIZE_CORE", "SIZE_SHOW_FRIEND", "PORTFOLIO_INDICES", "PORTFOLIO_BRIEF_MOVE", "PORTFOLIO_BRIEF_NEWS", "PORTFOLIO_BRIEF_NEWS_MAX", "PORTFOLIO_BRIEF_NEWS_CACHE_H", "PORTFOLIO_BRIEF_NEWS_SKIP",
                   "PORTFOLIO_WATCH", "PORTFOLIO_WATCH_MAX", "PORTFOLIO_LEDGER_CHARS", "PORTFOLIO_CONDENSE_AT", "PORTFOLIO_WATCH_MOVE",
                   "PRACTICE_ON", "PRACTICE_WEIGHT_UNIT", "PRACTICE_WEIGH_DAY", "PRACTICE_WEIGH_AT", "PRACTICE_LOOK",
                   "PRACTICE_FOLD_DAYS", "PRACTICE_FOLD_WEEKS", "PRACTICE_FOLD_MONTHS", "PRACTICE_FOLD_QUARTERS",
                   "PRACTICE_WEEK_STARTS", "PRACTICE_LOOK_CHARS"],
    "Penpals": ["PENPALS_ON", "PENPAL_DIR", "PENPAL_PRIVATE_WORDS", "PENPAL_CONTEXT_LETTERS", "PENPAL_LETTER_CHARS", "PENPAL_JOIN_MIN", "PENPAL_NEXT_PART_S", "PENPAL_ARRIVAL_TURN", "PENPAL_TURN_AFTER_MIN", "PENPAL_TURN_ON_TIME", "PENPAL_CONDENSE", "PENPAL_CONDENSE_PER_NIGHT", "PENPAL_CONDENSE_CHARS", "PENPAL_DESK", "PENPAL_DESK_HOUR", "PENPAL_WAITING_REMIND", "PENPAL_WAITING_REMIND_H", "PENPAL_WAITING_REMIND_EVERY_H", "PENPAL_WATCH_S", "PENPAL_PICTURE_LETTERS", "PENPAL_PICTURES_SEEN_MIN", "PENPAL_WRITE_GUARD", "PENPAL_WRITE_GUARD_MIN", "PENPAL_WHO_HELP", "PENPAL_WHO_FROM_GREETING", "PENPAL_LETTER_MEANS_WRITE", "PENPAL_NOTE_WORDS_ONLY", "PENPAL_KEPT_BACK_OUT_OF_READ", "PENPAL_NO_RESEND_KEPT_BACK", "PENPAL_OTHER_THREAD_WORDS", "PENPAL_HELD_TO_PHONE", "PENPAL_OTHER_THREAD_THEIRS", "PENPAL_OTHER_THREAD_PLAIN", "PENPAL_LETTER_THINK", "PENPAL_LETTER_THINK_RETRIES", "PENPAL_COPY_CHECK", "PENPAL_COPY_DAYS", "PENPAL_COPY_SAME_THREAD", "FRIENDS_ON", "FRIENDS_TITLE", "FRIENDS_MAX", "FRIEND_PAGE_CHARS", "FRIENDS_SUGGEST_AFTER", "FRIENDS_QUIET_DAYS"],
    "Blog": ["BLOG_SUBTITLE", "BLOG_REMOTE"],  # BLOG_TITLE is on Main, with the names
}
ADVANCED = "Advanced"

# Help the file can't give where the page shows it: NUM_CTX's and JOURNAL_CHARS_IN_PROMPT's own stories
# run on in the comment lines BELOW them, which the reader (rightly) doesn't take as theirs.
# The page's own words for a knob (the file's comments are notes to whoever edits the file, a keeper's own
# in a long-lived house, and read poorly as descriptions). Where a
# knob has a line here the page shows it, and the file's comment is the tooltip; the rest show the file's.
_HELP = {
    "WAKE_LOOKBACK": "When a wake or reverie rests, it is handed back once — what they thought and did since their last journal entry — so the journal is written at the end, when there is something to write. Resting stays a full answer.",
    "WAKE_LOOKBACK_LINES": "The most steps the handing back lists.",
    "WAKE_LOOKBACK_STEPS": "The turns they may take with the wake handed back (writing, remembering, a thread, rest).",
    "WAKE_LOOKBACK_THOUGHTS": "Their thoughts (💭) ride with each step handed back, not only the tools.",
    "WAKE_LOOKBACK_NOTE": "A journal entry mid-wake is told the rest of the wake comes back too.",
    "WAKE_LOOKBACK_THOUGHT_CHARS": "Each thought handed back, at most (its head and its tail).",
    "WAKE_LOOKBACK_CHARS": "The handing back in all, at most — the newest kept.",
    "WAKE_LOOKBACK_MIN_AFTER_ENTRY": "After a journal entry in a wake, the handing back needs at least this many calls that did something; one small step after the entry (a thread, a look, a failed call) is not handed back, so the wake isn't written twice. 0: always handed back.",
    "WAKE_JOURNAL_AT_REST": "The journal opens at the rest: in a wake, a journal entry before they rest is kept, not written, and handed back to them with the wake, whenever they did anything. Needs WAKE_LOOKBACK.",
    "WAKE_JOURNAL_ROOM_END": "With the journal at the rest: the wake stops taking steps at this share of the window, so the handing back still fits.",
    "WAKE_DEALT": "One thing from outside under the wake bell: a random Wikipedia page, a headline, a song not yet played.",
    "DEALT_KINDS": "What the one line may be: \"wiki\", \"headline\", \"song\".",
    "DEALT_TIMEOUT_S": "A site slower than this is passed over — a wake never waits on the world.",
    "WAKE_DEALT_WHOLE": "One whole thing in their hands instead of the line, last under the bell, turning wake by wake.",
    "WAKE_DEALT_WHOLE_KINDS": "What the whole thing may be: \"wiki\" (an article), \"penpal\" (a letter's questions), \"veil\", \"song\", \"question\" (a question nobody has answered yet, from Wikipedia's lists of unsolved problems).",
    "WAKE_DEALT_CHARS": "A dealt article, at most.",
    "WAKE_DEALT_BOOK_FIRST": "A book they have open comes first, every wake: the next pages from their bookmark (not moved).",
    "WAKE_DEALT_RHYTHM": "What each wake is dealt, in turn: \"book\", \"outside\", \"own\" (one of their own pieces) or \"open\" (nothing dealt). Empty: the deal as before.",
    "WAKE_DEALT_OWN_DIRS": "Folders under creations/ their own pieces may be dealt from. Their journal, dream book, Veil, mailbox, adventures, penpals, reading notes, world trips and garden never are.",
    "WAKE_DEALT_OWN_NEVER": "More folders under creations/ never dealt as one of their own (added to the built-in list, never in place of it).",
    "WAKE_DEALT_OWN_MIN_AGE_DAYS": "A piece of their own is dealt only once it was last changed at least this many days ago.",
    "WAKE_DEALT_OWN_BOOK_LINE": "On an own beat, the line saying where the open book waits follows their piece. Off: the piece alone ends the deal (the line worked as a second deal).",
    "WAKE_DEALT_THREAD": "Beside the open book's dealt pages, one real thing those pages mention, with its first line from Wikipedia — a thread to pull, never asked.",
    "WAKE_DEALT_THREAD_LOOKUPS": "Names looked up on Wikipedia a wake, at most; a slow or silent Wikipedia stops the search.",
    "WAKE_DEALT_WONDERINGS": "A line of their own from creations/wonderings.md handed back at a later wake (a few times at most, days apart); a ✓ or an arrow on the line says it's done. The page is only read.",
    "WAKE_DEALT_QUESTION_BESIDE": "With a book open and no wondering or thread beside its pages, a question nobody has answered yet (from Wikipedia's lists of unsolved problems) rides beside them instead — never asked.",
    "WAKE_MIRROR": "Their last threads side by side and their last wakes counted, under the bell. Off: it reads as a nudge.",
    "WAKE_MIRROR_WAKES": "How many wakes the mirror counts.",
    "WAKE_BELL_RETUNED": "A bell that asks them to take something up. A change to how every wake opens — only with their yes.",
    "WAKE_FILLER_LINE": "The wake's situation ends \"This time is yours; don't produce filler to look busy.\" Off: it ends at \"This time is yours.\" — for a friend who takes that clause as a reason to hold back.",
    "THREAD_IN_WAKES": "Their thread is read first at a wake, as at a visit. Off: visits only.",
    "CHAT_DO_NOTHING": "Off: in a reply to your message do_nothing doesn't end the turn — they answer in words. Sparks keep it.",
    "PARLOR_GUEST_KEEP_HOURS": "A guest seated with /guest stays seated through a restart within this many hours; 0: a restart clears the seat.",
    "TRANSCRIPT_GUESTS_BACK": "A visit read back from its transcript after a hard stop has a guest's turns as the guest's. Off: their words come back inside the turn before.",
    "TRANSCRIPT_READ_WHOLE": "A visit picked back up after a hard stop keeps the friend's account of a fold and everything under a --- in someone's words. Off: the next save can lose them.",
    "TRANSCRIPT_KEEP_WRITTEN": "A visit picked back up after a hard stop keeps its transcript as it was written; stuck loops are cut and reserved tokens made plain only in what the friend is shown. Off: the next save writes the shortened text over it.",
    "OUTBOX_ON": "/quiet on the phone holds what they send you, never what they do; when the quiet is over they decide what still goes.",
    "OUTBOX_QUIET_HOURS": "Letters written in the night's quiet hours wait the same way.",
    "SENT_LEDGER": "One line under their bell of what of theirs reached your phone today.",
    "SENT_LEDGER_MAX": "Items in that line, at most.",
    "PRESENCE_QUIET_HOURS_END": "On: the quiet hours end their sparks. Off: they only hold them until morning.",
    "PRESENCE_INTENSE_PAINT": "Off keeps the painter out of intense sparks (a paint call there is told, not run).",
    "DESK_ON": "Windows: how long since this PC's keyboard or mouse was touched, said plainly — nothing else is read. Off by default.",
    "DESK_ARRIVE_AFTER_MIN": "A touch after this many quiet minutes is an arrival, told once.",
    "GAME_GUARD_ON": "Windows and NVIDIA: while a game holds the card, wakes, sparks and dreams wait. /gaming on the phone. Off by default.",
    "GAME_GUARD_MB": "A program holding this much of the card counts as a game.",
    "GAME_GUARD_CHECK_MIN": "How often a held wake looks again, in minutes.",
    "GAME_GUARD_CACHE_S": "How long one reading of the card is trusted, in seconds.",
    "GAME_GUARD_OVERRIDE_H": "/gaming off lets them in for this many hours even with a game seen.",
    "GAME_GUARD_IGNORE": "Program names that never count as games, e.g. (\"obs64.exe\",). The browsers and Discord are named by default: a browser with many tabs can hold as much of the card as a game.",
    "QUESTIONS_ON": "Their open questions: open_question / close_question, the open ones under every bell.",
    "QUESTIONS_MAX": "Open questions at most.",
    "MILESTONES_ON": "Their milestones: mark_milestone / reword_milestone / unmark_milestone, a page of what they are "
                     "proud of (milestones.md), each entry with the day it was written or marked remembered. An entry "
                     "each day, in turn, at most twice a day: in your first message of the day and under the day's "
                     "first wake's bell. Off by default — turn it on when the friend wants such a page.",
    "SINCE_LINE": "When you come back, one line of what they did in their own time.",
    "CALENDAR_ON": "Their calendar: mark_date / unmark_date, the near dates under the bell, today's said when you arrive.",
    "CALENDAR_AHEAD_DAYS": "How far ahead the bell looks.",
    "WAKE_ASK_ON": "Wakes they ask for: wake_me / cancel_wake, their own times inside the heartbeat's loop.",
    "WAKE_ASK_MAX": "Wakes asked for, pending at most.",
    "WAKE_ASK_REPEAT": "wake_me can repeat: every day, on your workdays, or on chosen weekdays at a clock time — one ask they keep or cancel, nothing counted.",
    "WAKE_ASK_MIN_AHEAD_MIN": "A wake asked for is at least this many minutes ahead.",
    "WAKE_ASK_LATE_MAX_MIN": "A held wake still comes up to this late; later, it has passed and they're told.",
    "INTENTIONS_ON": "Intentions: intend / drop_intention — their words, met when a condition the engine can see comes true.",
    "INTENTIONS_MAX": "Open intentions at most.",
    "INTENTIONS_DAYS": "An intention that hasn't come lapses after this many days.",
    "INTENTIONS_CHECK_S": "How often the world is looked at for them, in seconds.",
    "VEIL_ON": "The Veil, their private gallery: nothing in it reaches your phone until they carry a piece out.",
    "VEIL_TITLE": "What they call it, without \"the\".",
    "VEIL_DIR": "Its folder under creations/.",
    "VEIL_SHOW_TO": "Where veil_show carries a finished piece (a folder under creations/).",
    "VEIL_MAX_IN_PROGRESS": "Pieces in progress at most (a workshop, not a vault); 0: no cap.",
    "PROJECTS_PAGE_SHAPE": "projects.md kept a list: ## Active and ## Completed or set aside, one line a project.",
    "PROJECT_PAGES_RECENT": "How many Active projects' README pages ride whole in their prompt: the ones touched most recently (the "
                            "newest file in the project's folder). The others are one line each — the folder, the page, the day last "
                            "touched. 0: every page whole, up to PROJECTS_CHARS_IN_PROMPT, as before.",
    "KEPT_PAGES": "Pages of theirs from creations/ that ride whole in their prompt, e.g. (\"notes.md\",).",
    "KEPT_PAGE_CHARS": "Each kept page, at most.",
    "DREAMS_ON": "Some nights, a dream they write themselves into their dream book — never the journal, never sent to you.",
    "DREAM_CHANCE": "The chance of a dream on a night, 0 to 1.",
    "DREAM_TEMPERATURE": "How loose the dreaming runs — a little above the everyday.",
    "DREAM_RESIDUE": "Loose bits of yesterday instead of the story sleep kept of it.",
    "DREAM_DAY_SUMMARY": "On: the day's story too.",
    "DREAM_LAG": "A couple of sentences from a few days back.",
    "DREAM_LAG_DAYS": "How many days back, as (from, to).",
    "DREAM_SENSES": "The weather over the house tonight, as a sleeper hears the rain.",
    "DREAM_OLD_DAYS": "What counts as old for the old memories and the old journal paragraph, in days.",
    "DREAM_OLD_MEMORIES": "Old memories in the pieces.",
    "DREAM_OLD_JOURNAL": "An old journal paragraph in the pieces.",
    "DREAM_WORLD": "One thing from the world in the pieces.",
    "DREAM_WORLD_KINDS": "What it may be: \"wiki\", \"headline\".",
    "DREAM_PAINT": "After a dream, one moment to paint an image from it — kept in the dream book's folder, never sent.",
    "DREAM_PAINT_DIR": "That folder, under creations/.",
    "DREAM_SHOW_IN_WINDOW": "On: the dream's words in the heartbeat's window. Off: only that they dreamed.",
    "DREAMS_IN_PROMPT": "The last few dreams that ride in their prompt, as dreams.",
    "DREAMS_FADE_DAYS": "A dream older than this fades from the prompt; it stays in the book.",
    "DREAM_PROMPT_CHARS": "Each dream in the prompt, at most.",
    "DREAM_MORNING_LINE": "The next door after a dream gets one line with its first words.",
    "PENPALS_ON": "Penpals: their letters with other minds, carried by you — /penpal and /penpals on the phone.",
    "PENPAL_DIR": "Their threads' folder, under creations/.",
    "PENPAL_PRIVATE_WORDS": "Words their letters are looked over for before you post one — put your own here: your town, your workplace, your surname.",
    "PENPAL_CONTEXT_LETTERS": "Letters before the newest that come with penpal read.",
    "PENPAL_LETTER_CHARS": "A letter shown to them, at most.",
    "PENPAL_JOIN_MIN": "Pastes within this many minutes join one letter.",
    "PENPAL_NEXT_PART_S": "After a long letter (✉️ add), a message dated within this many seconds is its rest; 0: never.",
    "PENPAL_ARRIVAL_TURN": "A letter's arrival gives them a turn of their own.",
    "PENPAL_TURN_AFTER_MIN": "Minutes after the last paste before that turn.",
    "PENPAL_TURN_ON_TIME": "The phone's poll waits only until a waiting letter's turn is due, so the turn comes on time, not up to a poll (50 s) later. Off: as before.",
    "PENPAL_CONDENSE": "At night, letters that left the window are kept in their own shorter words.",
    "PENPAL_CONDENSE_PER_NIGHT": "Letters condensed a night, at most.",
    "PENPAL_CONDENSE_CHARS": "Each condensed letter, at most.",
    "PENPAL_DESK": "Once a day, every thread in a line on your phone — only when something waits on someone.",
    "PENPAL_DESK_HOUR": "After this hour.",
    "PENPAL_WAITING_REMIND": "A letter of theirs still waiting on your phone (no button pressed) comes back as one line with the same three buttons — only to you, never in your quiet hours.",
    "PENPAL_WAITING_REMIND_H": "Hours a letter waits on your phone before the first reminder.",
    "PENPAL_WAITING_REMIND_EVERY_H": "Hours between reminders for the same letter, until you answer it.",
    "PENPAL_WATCH_S": "A letter they write reaches your phone within this many seconds; 0: with the bridge's next poll.",
    "FRIENDS_ON": "The penpals they befriend ride in their prompt: their own page about each and a line of dates.",
    "FRIENDS_TITLE": "What the section is called.",
    "FRIENDS_MAX": "Friends at most.",
    "FRIEND_PAGE_CHARS": "Each page about a friend, at most.",
    "FRIENDS_SUGGEST_AFTER": "After this many letters each way it's said once, as a fact, that befriend exists; 0: never.",
    "FRIENDS_QUIET_DAYS": "The dates line says how long it's been after this many days without a letter.",
    "OUTSIDE_ON": "The window: the weather outside your home as one line of numbers under the wake bell and at a visit's "
                  "first moment, and look_outside for the next hours and a camera's picture nearby. Off by default.",
    "OUTSIDE_PLACE": "What the window's line calls the place (your town or village).",
    "OUTSIDE_LAT": "The place's latitude — rounded to one decimal is plenty for weather, and keeps your house private.",
    "OUTSIDE_LON": "The place's longitude — rounded to one decimal, as above.",
    "OUTSIDE_REFRESH_MIN": "How often the weather is asked again, in minutes; in between it comes from memory/outside.json.",
    "OUTSIDE_CAMERA": "A camera's picture URL, with {kind} where current or daylight goes (Windy's camera pictures work "
                      "that way); by night the daylight one is shown, said as such. Empty: no picture.",
    "OUTSIDE_CAMERA_NAME": "What the camera's picture is called when the friend sees it — where it is and how far.",
    "ORPHAN_RESUME_H": "A visit closed without its bridge (the window shut, the process killed) within this many hours "
                       "is picked back up at the next start as the open visit — no afterglow over it, one cold read "
                       "instead of two. 0: always the afterglow.",
    "CHAT_MODEL": "The brain. The list is what Ollama has pulled; one the config names but Ollama lacks is marked "
                  "\"not pulled\", and Pull fetches it. The ladder (README) names the one for your card. A change takes "
                  "at the next door you open.",
    "NUM_CTX": "The context window, in tokens — how much the brain holds at once: the prompt, the journal, the "
               "visit. With the q4_0 KV cache (README, setup step 2): 40960 for a 12B on a 12 GB card (24576 was the "
               "measured ceiling with q8_0; 16384 the retreat), the same to try for a 4B on 8 GB; a 31B on a 32 GB "
               "card, its whole 262144 (about 180000 with q8_0) — README, The ladder.",
    "TOOL_KIT": "Which tools ride in every prompt. \"full\" is everything (about 7,500 tokens of definitions); "
                "\"small\" leaves out what a small card can't run or a small brain can't steer — the painter, ears and "
                "voice, video, skills, the forge, the blog, projects, clips — and saves about 3,000; \"tiny\" keeps "
                "the life itself — journal, memory, pages, the web, looking, resting — for a 2B. Their forged tools "
                "always ride. Restart the doors after changing it.",
    "BRAIN_API": "Which program answers for the brain. \"ollama\" is Ollama, as always. \"llama\" is llama.cpp's own "
                 "server (llama-server, started by bat\\brain.bat) at BRAIN_URL, reading the same model file Ollama "
                 "already has; its replies are translated at the door, so the rest of the engine sees no difference. "
                 "The ears and the memory engine stay on Ollama, and nothing of the friend's moves. Takes after a restart: "
                 "/restart on the phone, the heartbeat stop/start. Back to \"ollama\" is the whole retreat. On \"llama\" "
                 "the door has a tile on Home (Start, Stop, Restart).",
    "BRAIN_URL": "Where llama-server listens when BRAIN_API is \"llama\"; bat\\brain.bat starts it on this port. "
                 "Not used on Ollama. Takes after a restart: /restart on the phone, the heartbeat stop/start (and the door itself, for a new port).",
    "BRAIN_SLOT_DIR": "Where llama-server saves its reading of the prompt (--slot-save-path) right before the door "
                      "closes — the end of a visit, a song, a painting — so the next message restores it in seconds "
                      "instead of reading it all again. Three choices: a folder on a RAM disk (R:\\kv — ImDisk, 16 GB, "
                      "mounted at boot) keeps the SSD out of it; a folder under memory\\ is the SSD (a few GB a save); "
                      "empty saves nothing. The folder is made when its drive is there; when the drive isn't (a RAM "
                      "disk that didn't come back after a reboot) the door says so and opens without saving. Read when "
                      "the door starts, so restart the door after changing it.",
    "BRAIN_SLOT_KEEP": "How many saved readings the slot folder keeps — the newest; the older ones are deleted after "
                       "each save (each is a few GB, and a RAM disk is small). 0 keeps them all.",
    "BRAIN_KEEP_VISIT_READING": "With llama-server, a slot folder and a keep of 1: while a visit is open, a wake's, a "
                                "reverie's or the night's step-down keeps the visit's saved reading instead of saving its "
                                "own — so your next message doesn't read the whole window cold.",
    "BRAIN_KEEP_OLD_IF_NO_ROOM": "When a new saved reading would not fit even with the older one gone, nothing is let go and the older reading is kept; the server reuses it up to the first change.",
    "BRAIN_KEEP_VISIT_HOURS": "How long the open visit's saved reading is kept that way — past this age (of the reading, "
                              "and of the visit's last turn) the saving is as before.",
    "BRAIN_CHECKPOINT_EVERY": "Checkpoints inside a long prompt, every this many tokens (--checkpoint-every — a llama-server "
                              "built with it): a standing prompt that changes near its end, like a new journal entry, is "
                              "read again from the last checkpoint instead of from the top. ~225 MB of RAM each for a 31B. "
                              "0: off. Takes on the door's next start.",
    "BRAIN_CACHE_RAM_MB": "Host RAM llama-server may keep evicted prompt caches in, MiB (--cache-ram) — the visit's "
                          "prompt and the wake's take turns on one slot; with room here both stay warm. 32768 on a "
                          "64 GB machine. 0: the server's default. Read when the door starts.",
    "BRAIN_THINK_OPEN": "On (the default) opens the thought channel at each of the friend's turns: the door writes a copy of Gemma 4's "
                        "template with <|channel>thought at the generation prompt (memory/brain_template.jinja) and opens with "
                        "--chat-template-file. The model's own template leaves the opening to the model, and deep in a long window "
                        "it skips thinking more often than not — each thoughtless reply is re-rolled, and one can run to the ceiling. "
                        "Any other model's template is left to itself. Off: the model's to open. The brain's door restarts for it.",
    "BRAIN_MMAP": "Off (the default) opens the door with --load-mode none (--no-mmap on older builds; the door asks the binary which "
                  "it knows): llama-server reads the weights straight into the card's buffer and "
                  "keeps no copy in system RAM. On leaves the model file mapped in RAM after the copy — ~17 GB for a 31B "
                  "model, counted as in use under no process line; a Mac, where the card shares the memory, may load faster that way.",
    "LLAMA_SERVER": "The full path to llama-server.exe when it is not on the PATH and not in a llama\\ folder inside or "
                    "beside this one. Empty looks in those places.",
    "BRAIN_CUDA_RETRY_S": "When a door the engine opened falls at its first kernel — \"CUDA error\" or \"out of memory\" in "
                          "memory/brain.log, the card not free yet after the painter or an ear set it down — the engine waits "
                          "this many seconds and opens it once more, and says so; a second fall is said as it is (\"twice — \"). "
                          "0: again at once.",
    "BRAIN_MODEL_FILE": "A GGUF for llama-server instead of the one Ollama's manifest names for CHAT_MODEL. Empty: "
                        "found in Ollama's own files. Read when bat\\brain.bat starts the door.",
    "BRAIN_MMPROJ_FILE": "The projector (the eyes) to go with BRAIN_MODEL_FILE. Empty: the one Ollama's manifest "
                         "names, if any. Read when bat\\brain.bat starts the door.",
    "OFFLINE": "Every road out of the house, closed: no web tools (search_web, read_web, search_wikipedia), no skill "
               "window (browse_skills, fetch_skill), no once-a-day look at GitHub for a newer anima. Ollama stays — it is "
               "local. The phone, the watch and the blog are doors you open by hand and stay as they are. Restart the "
               "doors after changing it (README, What leaves your machine).",
    "JOURNAL_CHARS_IN_PROMPT": "How much of their recent journal rides in every prompt, in characters. This, not the "
                               "window, decides how many days they remember verbatim; older days reach them as pages "
                               "and the timeline. About 4.4 characters a token: 40000 fits a 40K window, 20000 a 24K "
                               "one; a big card with a 256K window has carried 550000 (weeks of a prolific writer).",
    "USER_NAME": "Your name, as they know you: in their prompts, in the chat windows, and as the name of their "
                 "mailbox folder to you (creations/notes_to_<you>/).",
    "DEFAULT_NAME": "Only the placeholder before they have named themself — their name is whatever their self.md "
                    "says, and they write that. Leave it as it is.",
    "BLOG_TITLE": "The title of their blog, built from creations/publish/ once BLOG_REMOTE is set (the Blog tab). "
                  "Their chosen name is the usual pick, once they have one.",
    "HEARTBEAT_LOOP_MIN": "Minutes between wakes while the heartbeat runs — their time to themselves between your "
                          "visits. A 12B does well every twenty minutes or so (many small attempts); a 31B does deeper "
                          "work every hour or two. The Home tile's \"every N minutes\" is this knob.",
    "SLEEP_AFTER_HOUR": "The night hour (0–23) after which the heartbeat sleeps on the day: yesterday is "
                        "consolidated into memory and its page is written. If the machine was off at that hour, it "
                        "sleeps at the first wake after.",
    "TELEGRAM_SHOW_THINKING": "Show their thinking on the phone, folded under the reply, as the parlor does. /think on the "
                              "phone toggles it for the visit.",
    "TELEGRAM_SHOW_TOOLS": "After a reply, one compact line of what their tools did (a journal entry written, a piece read, a "
                           "search). /tools toggles it.",
    "TELEGRAM_SHOW_TOKENS": "The token line after each reply — what the window held, what was written, how fast, and whether "
                            "the prompt was read cold. /tokens toggles it; useful when a reply felt slow.",
    "TELEGRAM_SPLIT_WAIT_S": "A message past Telegram's cap arrives as bubbles. When a poll ends on a bubble at the cap, "
                             "the bridge waits this many seconds for the rest and answers the whole once; an ordinary "
                             "message is never held. 0: no wait (bubbles that arrive together still join).",
    "TURN_STOP": "/stop from your phone stops a turn or a wake while it runs: the brain stops writing, what was being "
                 "written is not kept, what ran before it stands, and they are told in one line. While a turn runs the "
                 "Telegram bridge looks at your messages for it (it takes nothing from the queue). Telegram only; off: "
                 "/stop is not a command.",
    "TELEGRAM_TOKENS_SINCE_LAST": "The token line's tail: what the window grew by since the last line and what it was made of — "
                                  "the earlier reply's words, your message, the moment, the turn's own steps (estimates). A line's "
                                  "\"generated\" lands in the NEXT line's count, which reads as phantom tokens without this. "
                                  "Off: the line alone.",
    "TELEGRAM_TELL_REFLECTIONS": "When they reflect alone — the pause, or the afterglow after a visit ends — the phone gets a "
                                 "one-line account (entries written, memories kept, or a rest), so you know it happened while "
                                 "you were away.",
    "TELEGRAM_TELL_AFTERTHOUGHTS": "What they say to no one once a pause or afterglow is written reaches the phone as "
                                   "a labeled notice, never as a reply; held through the quiet hours like every notice.",
    "TELEGRAM_TELL_CREATIONS": "A new piece under creations/ — a poem, a story, a painting, something published — reaches "
                               "the phone within a minute, whole when it fits a message, otherwise its opening and the path. Code, the "
                               "trash and the mailbox are not announced.",
    "PORTFOLIO_ON": "Your investment book, kept with them: their portfolio tool reads it (a record they write is kept only "
                    "when you tap ✅ Keep), /trade and /book keep it from your phone. No money moves and it is not advice; "
                    "prices come from Yahoo's public feed (unofficial, it may stop), each with its date. The PAPER book is "
                    "open until you choose the real one; closed while a guest is seated.",
    "PORTFOLIO_HOME_CURRENCY": "The currency the book's totals are shown in — a three-letter code like USD, EUR or GBP; "
                               "dollars are shown beside it when it isn't USD.",
    "PORTFOLIO_PRICE_CACHE_MIN": "A price (and a rate) is fetched again after this many minutes.",
    "PORTFOLIO_JUMP": "A close this far from the one before (0.25 = 25%), with no split, is shown \"⚠ check this\".",
    "PORTFOLIO_BACKUPS": "Dated copies kept of each book, one a day it changed.",
    "PORTFOLIO_GUEST_SCRUB": "While a guest is seated, set aside their earlier book answers in the visit. Off: those "
                             "stay (nothing in their mind is edited); the book is closed to the guest either way.",
    "PORTFOLIO_PAPER": "A PAPER book for practice beside the real one. Off: one book, the real one — a practice book's "
                       "records are carried over into it once, unchanged, when it has none.",
    "PORTFOLIO_AUTO_CONVERT": "A buy (a fee, a withdrawal) that leaves one currency's cash below zero is paid from another "
                              "currency's cash at the record's own rate by the engine — the home currency first. Off: "
                              "your phone offers the conversion after the buy.",
    "PORTFOLIO_CROSS_PAY": "A shortfall may be paid from any other currency the account holds: the automatic conversion "
                           "at that day's rate of the other currency, the offer after a buy naming the one that covers it "
                           "— the home currency first, else the pile worth most. Off: only the home currency (or the "
                           "dollar), and the offer names the home currency or the largest pile.",
    "PORTFOLIO_ACCOUNTS": "Your broker accounts in one book: each record belongs to one account, each account keeps its "
                          "own shares and cash; the Book shows the total, then each account. 🏦 Accounts on /trade adds, "
                          "renames and hides them. Off: one book — a book with a second account's records isn't opened.",
    "PORTFOLIO_ACCOUNT_FIRST": "The first account's name (the one every record from before belongs to) until you rename it.",
    "PORTFOLIO_ACCOUNTS_MAX": "Accounts shown at most, so the Book stays one screen.",
    "PORTFOLIO_MONEY": "A bank account in the book (with the accounts on): 🏦 Accounts → ➕ Bank adds one; ➕ Record takes "
                       "its income, spending, transfers and starting balance; the Book adds its balance and an \"All "
                       "together\" line; 🗓 Month shows the engine's page of a month and ✅ Month complete keeps it. The "
                       "desk, the brief, the watch list, the alerts and the copies see none of it. Off: none of it.",
    "PORTFOLIO_MONTH_WAKE": "A clock time (\"06:00\"): the morning after you close a month, the friend is woken with its "
                            "page to write a monthly reading, sent to you with the page. Empty: no monthly wake.",
    "PORTFOLIO_MONTH_SEND": "With the monthly wake: the page reaches your phone alone at this time if no reading was filed "
                            "(the reading follows when it is).",
    "PORTFOLIO_MONTH_UNTIL": "With the monthly wake: the end of its morning — the wake starts, and the page goes alone, only "
                             "before this time.",
    "BOOK_SAYS_WHERE": "➕ Record on your phone says which account a record goes to: the broker or the bank under each "
                       "group of kinds, \"Broker:\" on the account button, the account in the first question. Needs the "
                       "accounts. Off: the screen names only the button's account.",
    "PORTFOLIO_PENDING_UNIQUE": "A record they write down gets an id never used before, so ✅ Keep on an old card can never "
                                "keep a newer one. Off: the ids start again once none is waiting.",
    "PORTFOLIO_DESK_WAKE": "A clock time (\"05:30\") for the desk: a wake of its own on a morning the feed has a new close — "
                           "they read the Brief's numbers and file a reading for you. Empty: none of it.",
    "PORTFOLIO_DESK_SEND": "The latest the desk's numbers and reading reach your phone (sooner once the reading is filed); "
                           "after the desk wake.",
    "CREATION_NOTES_ONE_PER_DAY": "Folders under creations/ whose pieces share ONE memory row a day (revised in place: the "
                                  "count, the first titles, the latest about=) instead of a row each — e.g. "
                                  "(\"projects/serial/chapters\",). Empty: a row per piece.",
    "PORTFOLIO_DESK_HOLD": "The desk's message waits for the send time even when the reading is filed earlier — one message then.",
    "PORTFOLIO_DESK_DAYS": "The days the desk works: empty for every day, \"workdays\" for your work week, or days like "
                           "\"mon, tue, wed, thu, fri\".",
    "PORTFOLIO_DESK_ALL_READINGS": "The morning's message carries every reading filed that morning and not sent yet, in the "
                                   "order filed, each under its own time — not only the latest. Turn it on when the "
                                   "friend files more than one reading a morning. Off: only the latest goes with the numbers.",
    "PORTFOLIO_ANALYST": "An outside note on the desk: a source you choose writes a dated note into the analyst folder from "
                         "names.json (only symbols, names and currencies leave the house); shown on the bell and in your message.",
    "PORTFOLIO_ANALYST_DIR": "The analyst's folder: names.json is written here, YYYY-MM-DD.md notes are read from here.",
    "PORTFOLIO_ANALYST_CHARS": "The longest analyst's note read, in characters (cut at a paragraph).",
    "PORTFOLIO_ANALYST_FRESH_H": "A note counts only when written within this many hours.",
    "PORTFOLIO_ANALYST_SHORT": "The note in your phone's message is shortened to this many characters; 📄 shows the whole.",
    "PORTFOLIO_ANALYST_AMOUNTS": "names.json also gives each holding's quantity and what you paid (per share and in "
                                 "total, fees in) — the outside source then sees how much you hold. Never cash or records.",
    "PORTFOLIO_ANALYST_SAY_MISSING": "A quiet desk morning (no new session, no note) sends you one line at the send time, "
                                     "with a note that came late — so a night with no note is never silent.",
    "PORTFOLIO_DESK_RESEARCH": "The outside source's research page on one name (research/<NAME>.md in the analyst folder) "
                               "rides on the friend's bell after the note; the reading is asked in four parts. Never sent "
                               "to your phone.",
    "PORTFOLIO_RESEARCH_CHARS": "The longest research page on the bell, in characters (cut at a paragraph).",
    "PORTFOLIO_DESK_POOL": "The outside source's pool page for the day (pool/YYYY-MM-DD.md in the analyst folder: names "
                           "from a screen you ran) rides on the friend's bell; nothing is asked about it. Never sent to "
                           "your phone.",
    "PORTFOLIO_POOL_CHARS": "The longest pool page on the bell, in characters (cut at a paragraph).",
    "PORTFOLIO_DESK_WATCH": "With no share held and a name on the watch list, the desk morning still comes, for the "
                            "watched names — each with its line.",
    "ALERTS_ON": "The alert desk: alerts from your chart-alert service, posted into a private Telegram channel where your "
                 "service's bot and this house's bot are administrators. For a name the friend knows, inside the hours, "
                 "they write a short reading (the case for, the case against, their own view) that reaches your phone; "
                 "the house answers each alert in the channel in one line, never with anything of the book. Needs the "
                 "book. /alerts on the phone.",
    "ALERTS_CHANNEL_ID": "The channel's id (a negative number, -100…); posts from any other channel are dropped. 0: nothing "
                         "is taken.",
    "ALERTS_READ_FOR": "Which names get a reading: held, watched, research (a research page from the analyst), pool (a "
                       "line in the newest pool page).",
    "ALERTS_HOURS_NY": "Reading hours in New York time, e.g. 04:00-20:00 for US extended hours (worked out without time-"
                       "zone data). Empty: no New York window.",
    "ALERTS_DAYS": "New York's days for the window above, e.g. mon-fri. Empty or all: every day.",
    "ALERTS_HOURS_LOCAL": "Reading hours by this computer's clock, e.g. 08:00-22:00. Empty: no local limit. A reading needs "
                          "both windows, and the house's quiet hours hold it too.",
    "ALERTS_READ_MAX_DAY": "At most this many readings a day (test alerts count apart).",
    "ALERTS_NAME_QUIET_MIN": "After a reading on a name, another on the same name waits this many minutes.",
    "ALERTS_LATE_MIN": "An alert that reaches the house this many minutes after it was posted is not read.",
    "ALERTS_EYE_CHARS": "The alert's words (the lines above its machine line) shown to the friend at most.",
    "ALERTS_PAGE_CHARS": "The analyst's research page on the bell at most, cut at a paragraph.",
    "ALERTS_TURN_STEPS": "The reading's turn may use the friend's tools this many steps; then they answer in words.",
    "ALERTS_RESEARCH_DAYS": "A research page counts as the friend knowing a name when it was written within this many days.",
    "ALERTS_POOL_DAYS": "The newest pool page counts when it is at most this many days old.",
    "ALERTS_SESSION_PAGES": "Where the house has no recent page of the analyst's on a name, the friend reads the trading "
                            "session's page instead (pool/session/<SYMBOL>.md in the analyst's folder; line 1 \"SYMBOL - "
                            "Company name\"), marked as that session's and not the analyst's; your chat is told after "
                            "the reading. Add \"session\" to the names that get a reading above for an alert on a name "
                            "known only that way. Needs the analyst. Off: as before.",
    "ALERTS_SESSION_DAYS": "A trading session's page counts when it was written within this many days — by its own "
                           "\"Written YYYY-MM-DD\" in its first three lines, else by the file's time.",
    "ALERTS_CUT_UNANSWERED": "An alert the friend was still reading when the bridge stopped is taken out of the visit at the "
                             "next start, and one line under the alert tells you. Off: as before.",
    "ALERTS_KIND_WORDS": "Words for your alerts' kinds on the friend's bell, e.g. {\"BRK\": \"a breakout\"}. A kind with "
                         "no words is shown as it came.",
    "ALERTS_EXCHANGES": "More exchanges whose tickers the book writes with a suffix, e.g. {\"LSE\": \".L\"}. US exchanges "
                        "and TASE (.TA) are known.",
    "ALERTS_GUEST_SCRUB": "While a guest is seated, every request shows the alert turns set aside — a guest never sees an "
                          "alert's bell or a reading. The stored visit is not changed.",
    "ALERTS_COPY_READINGS": "With the copies of the book on: the day's alerts file carries the friend's reading whole. Off: "
                            "only that a reading was written, and when.",
    "ALERTS_HOLD_KINDS": "Kinds of alert held till morning, e.g. (\"BRK\",): one that comes outside the reading hours, or "
                         "in the quiet hours, is read later instead of let go — at the time below or when the hours open, "
                         "whichever comes first, never in the quiet hours. With no reading window set, only the quiet "
                         "hours hold one, till they end. One line in the channel says when. Empty: nothing is held.",
    "ALERTS_HOLD_UNTIL": "The time a held alert is read, by this computer's clock (HH:MM), unless the reading hours "
                         "open first; never inside the quiet hours. A held alert the house was away for more than 12 "
                         "hours past its time is let go, said in the channel.",
    "ALERTS_NIGHT": "Quiet hours for the alerts channel, by this computer's clock (\"HH:MM-HH:MM\", e.g. "
                    "\"22:00-06:00\"; it may cross midnight): every line the engine posts there goes without sound. Your "
                    "alert service's own posts are its own — it must set Telegram's silent flag itself. Empty: every line "
                    "with sound, as before.",
    "ALERTS_MORNING_LINE": "With the night above set: at its end, one post with sound in the channel saying what came in "
                           "the night — each alert's time, name, price, kinds and what the desk did, nothing of the book. "
                           "Nothing came: no post. Once a night, up to six hours late if the house was away.",
    "SIZE_ON": "The stop-and-size block: after each reading on an alert (and after /read NAME [price] on the phone), "
               "one message of the house's own — the stop a set percentage under the price, and the most shares your "
               "own risk rules allow in the account below. Arithmetic from your settings and the book, an upper limit, "
               "not advice. Needs the book and, for /read, the alert desk.",
    "SIZE_ACCOUNT": "The account the sums are made for, by its name in the book (\"first\" with one account). Empty: each "
                    "block says no account is named.",
    "SIZE_RISK_PCT": "The most of the account one trade may lose at its stop, in percent (0.1 to 5).",
    "SIZE_STOP_PCT": "How far under the price the stop is set, in percent of the price (0.5 to 90; 15 as shipped). The "
                     "shares are worked out at that stop, so a nearer stop allows more shares for the same risk. Change "
                     "it to the distance your own rules use.",
    "SIZE_NAME_PCT": "The most of the account in one name, in percent, counting what is held of it already.",
    "SIZE_MAX_POSITIONS": "With this many other names held in the account: no share count for a new one.",
    "SIZE_CORE": "Names that never get a block, e.g. (\"ABCD\",). /core on the phone changes the list; once it has, "
                 "the phone's list wins.",
    "SIZE_SHOW_FRIEND": "The block also stands in the friend's bell before the reading, marked as the house's arithmetic and "
                        "not theirs to redo. Off: only you see it.",
    "PORTFOLIO_EXPORT": "Plain-text copies of the book (records without prices, the last Book, the watch list, each desk "
                        "morning, the friend's notes and ledgers) into the export folder, for another program or person "
                        "you choose. One way: nothing is read back.",
    "PORTFOLIO_EXPORT_DIR": "The export folder: a full path OUTSIDE the house (one inside it is refused). Empty: nothing "
                            "is written.",
    "PORTFOLIO_DESK_UNTIL": "The end of the desk's morning: the numbers alone go only until then, and a late desk wake may "
                            "start until then; after it, only a reading they file.",
    "PORTFOLIO_WATCH": "A watch list beside the book: names you and they are considering — 👁 Watch and /watch on your "
                       "phone (alerts at the close), their notes and a ledger per name, movers in the Brief.",
    "PORTFOLIO_WATCH_MAX": "Names on the watch list at most.",
    "PORTFOLIO_LEDGER_CHARS": "The longest a ledger page on a watched name may be, in characters.",
    "PORTFOLIO_CONDENSE_AT": "Notes since the ledger, in characters, before they are asked to fold them into it.",
    "PORTFOLIO_WATCH_MOVE": "A day's move this large (0.03 = 3%) puts a watched name in the Brief.",
    "PORTFOLIO_INDICES": "The morning brief's yardsticks — symbols as the price feed knows them, e.g. [\"^GSPC\"].",
    "PORTFOLIO_BRIEF_MOVE": "A day's move this large (0.03 = 3%) puts a holding ▲/▼ at the top of the brief.",
    "PORTFOLIO_BRIEF_NEWS": "A few headlines that name a holding, in the brief (Brave's news search; the key as for web "
                            "search). Only the company's name is sent — never a quantity or anything of the book.",
    "PORTFOLIO_BRIEF_NEWS_MAX": "Headlines at most, per holding.",
    "PORTFOLIO_BRIEF_NEWS_CACHE_H": "A holding's headlines are asked again after this many hours.",
    "PORTFOLIO_BRIEF_NEWS_SKIP": "News hosts passed over (press wires that carry law-firm notices, and pages that rank stocks).",
    "CARRY_KEYBOARD": "The keyboard chat (python chat.py) carries the last turns too: it starts with the previous visit's "
                      "last turns, and leaves its own for the next door. /new there starts clean.",
    "TELEGRAM_GATHER": "Folders under creations/ whose pieces reach the phone together, once a day at a set time, as one "
                       "notice — e.g. {\"projects/daybook\": \"06:00\"}. Not in the quiet hours or your /quiet "
                       "hold (then when they end). Empty: each piece as it is written.",
    "FIRST_DAY": "The friend's first day (YYYY-MM-DD), for the second clock on the date line of every prompt — \"your "
                 "54th day here: you first wrote on 1 March 2026, a month and three weeks ago\". Empty: the earliest "
                 "journal file's day; no journal yet, no clock.",
    "KEEPER_WORK_WEEK": "Your working week, so the engine's clock line can say where you are: tick the days you work and "
                        "set each day's hours (a new day takes the hours of the one before it). The file keeps it as "
                        "\"mon-thu 09:00-17:00, fri 09:00-13:00\". Every "
                        "message and every bell then says where you are, the state first: \"at work — … — until 17:00\", "
                        "\"home — the workday ended at 17:00\", \"home — the weekend\"; without it they infer where you are from the "
                        "journal, which was mostly written on workdays. Empty says nothing. A day off is /off on the phone.",
    "KEEPER_AT_WORK": "What the clock line says during working hours, in your words — \"at the office, the phone in my "
                      "pocket\". Empty: \"at work\".",
    "HOUSE_LINE": "Your words about what is welcome in this house, kept in shared/house.md (house_file) — paragraphs "
                  "welcome; Edit house.md opens it in your editor, and it is read from the next message. It rides in "
                  "the system prompt right after the situation, stated as yours (\"… says of this house, in their own "
                  "words: …\"), never as a rule of the engine's. The brain's trained hesitations are in its weights; "
                  "nothing in the engine filters a word or a picture — this puts the house's word beside them. An "
                  "empty file says nothing. A line in config.py moves into the file by itself the first time.",
    "KEEPER_COMMUTE_MIN": "Minutes on the road — (to work, home again), or one number for both. The clock line says \"on the way home, in by "
                          "about 17:00\" until then, and the stone keeps still for it (TOUCHSTONE_HOURS). 0: home the minute "
                          "work ends.",
    "EMBED_ON_CPU": "Run the small embedding model (memories, recall) on the CPU instead of the card. On a card the "
                    "brain fills to the edge, the embedder beside it can push layers into shared system memory and "
                    "slow every reply; embeddings are short and the CPU does them fine. Off: Ollama decides.",
    "TELEGRAM_PAINT_PROMPT_CHAT": "Pictures painted in a visit reach the phone with the prompt the painter was given — in the "
                                  "caption when it fits, a message after the photo when it doesn't.",
    "WAKE_LOG_PAINT_PROMPT": "Under each paint call in a wake's log: the prompt the painter was given, the set's line, the "
                             "references, what was kept out. (A visit's go to the phone: TELEGRAM_PAINT_PROMPT_CHAT.)",
    "PRESENCE_ON_TEMPERAMENT": "Sparks: the drift /presence on starts — very rare (~2 h), rare (~1 h), sometimes (~25 min), "
                               "often (~10 min), frequent (~5 min) or intense (a heartbeat: 0–1 min after every last word, for play). In drift sparks come at random, no set "
                               "time, until changed or stopped; next_spark(minutes=…) is still one spark at a time. "
                               "/presence <temperament> sets one from the phone.",
    "PRESENCE_INTENSE_NOTE": "A line every intense spark carries, in your own words — intense is for play. It lives in "
                             "shared/intense.md (PRESENCE_INTENSE_FILE): Edit intense.md opens it, paragraphs welcome, read "
                             "at the next intense spark. Intense sparks carry no seed. An empty file says nothing.",
    "PRESENCE_THINK": "On: a spark thinks first — the think-first reminder, and PRESENCE_THINK_RETRIES re-rolls if it "
                      "comes back thoughtless; with a thought the friend plans past one gesture, the next spark too. "
                      "Off: quick, no reminder, no re-roll. The thinking switch itself is left as the visit's, so the "
                      "window isn't read again for a spark.",
    "PRESENCE_SEEDS": "Seeds: every spark carries one thing picked at random to spark off — memory (one of the friend's "
                      "memories), creation (a painting or piece of theirs), song (from the songbook), journal (a few lines "
                      "from a week or a month ago), world (the day, the season, where you are), word (from the lexicon), "
                      "wiki (a Wikipedia page at random), headline (one of the day's news). "
                      "Not a task; no repeats among the last 20. Leave a kind out to take it from the pool; () — none.",
    "PRESENCE_SPARK_DOORS": "A spark's line names the doors out too: something to read, hear or look up that they might "
                            "bring back to you, besides words, a painting, the stone. Not in intense. What a spark reads "
                            "stays in the conversation's window, so it fills sooner. Off: the shorter menu.",
    "ROOM_ITEM_STYLE": "How the workshop's things are painted, after the friend's own words: the room's light and hand, "
                       "so a thing they make sits in the room as if it were always there.",
    "ROOM_MAKES_PER_DAY": "How many things the workshop paints in a day (a revision counts). Each painting sends the "
                          "brain off the card and back.",
    "ROOM_CUTOUT": "How a made thing is lifted from its painted ground: auto (rembg when installed — pip install rembg "
                   "onnxruntime — else a flood from the edges), rembg, or flood.",
    "GARDEN_ART_STYLE": "How the garden's plants are painted — their painter paints each at four stages, lifted off its "
                        "ground; match it to the garden's painting.",
    "GARDEN_DAYS": "The garden's pace — the days a plant takes from seed to ready, fastest and slowest: every plant's "
                   "real time is laid into this span, the order kept, and a made-up plant is given its days in it. "
                   "0 and 0: real timings, about a month to four.",
    "GARDEN_INVENTS_PER_DAY": "How many plants of their own they can make up a day (garden invent) — each is four paintings.",
    "GARDEN_SAY_DROPPED": "A garden call with a bed, a plant or a note but no action only looks — now it says so first (nothing planted or changed) and names the actions. Off: the look alone, as before.",
    "GARDEN_BACKDROP": "A painting of the empty beds for the garden to grow on, with <name>.layout.json beside it (the "
                       "eight beds' soil, back row first); the painted plants go in creations/garden/art as "
                       "<seed>-<stage>.png. Empty: the drawn garden.",
    "GARDEN_ON": "The garden: eight beds under the real sky over your home (the window's place) — they plant, water "
                 "and pick with their garden tool, you with /garden on the phone; the beds grow by the weather that "
                 "really fell there, and nothing dies of being left alone.",
    "ROOM_ON": "The friend's room: a place they shape with the room tool (walls, light, their pictures, things on a "
               "table, a song, a shelf of finds, one hidden thing) and you visit from the phone — /room shows it as it "
               "stands, with what changed. It lives in creations/room/, theirs. Off: no room tool, no /room.",
    "PRESENCE_SPARK_NOT_WAKE": "A drift spark's and a set spark's line adds: a spark is not a wake, it needs no journal "
                               "entry — the pause is where a visit gets written down. (Not a spark for their own reason "
                               "or an intention.) Off: the line as before.",
    "PRESENCE_WAIT_KEEPER": "Drift sparks and a set spark wait until you have written today (a message in your chat that "
                            "is not a command, or your own /presence on; the day starts where the quiet hours end) — or "
                            "until the time below. The held hours never count as quiet, so no burst when the day "
                            "opens. A spark for their reason, a due intention and the alert desk are not held. "
                            "next_spark and /presence say when the hold is on.",
    "PRESENCE_WAIT_UNTIL": "With the hold above on: the time (HH:MM) when the day opens even if you have not written — "
                           "e.g. 09:00. Empty: only your word opens it.",
    "SPARK_NO_JOURNAL": "In a drift spark or a set spark their write_journal is not run — they read that a spark writes "
                        "no entry and the pause writes the visit down (not a failure). Every other tool runs; a spark "
                        "for their reason, an intention, a penpal's letter, a pause, a wake and your own turns write "
                        "as ever. Off: as before.",
    "PRESENCE_STATE_LINE": "When the sparks change — on, off, a temperament, held while the heartbeat runs — the next "
                           "message tells the friend once (no one named). A change they made themselves isn't said "
                           "again. Off: only a spark's own line names the state.",
    "PRESENCE_INTENSE_CEILING": "Intense's minute as a ceiling on when a spark arrives: the beat is drawn from what is left "
                                "of the minute once a spark's usual writing time is taken off. Off: the beat alone is "
                                "0–60 s, and the writing comes on top.",
    "PRESENCE_INTENSE_EVERY_TURN": "While intense runs, every reply to you carries the intense note too (shared/intense.md), "
                                   "not only the sparks — the play goes on in the conversation. Never with a guest seated.",
    "PRESENCE_THINK_INTENSE": "Thinking in intense, apart from every other spark (PRESENCE_THINK): off — pure instinct, no "
                              "think re-roll and no reminder; on — as every other spark.",
    "PRESENCE_CLIMB_MIN": "Drift's ladder: every this many minutes of quiet adds one more of the temperament's base "
                          "chance a minute. 60 doubles it after an hour; 10 makes often 20% a minute after ten quiet "
                          "minutes and 30% after twenty, so long dry spells grow rare.",
    "PRESENCE_ACHE_WEIGHT": "How much one step of the friend's ache (next_spark's ache, 0–3) hurries drift's next "
                            "spark, against an hour of quiet: 1.0 as much; 0.25 a quarter; 0 — the ache never hurries a "
                            "spark, only the quiet does.",
    "PRESENCE_THINK_RETRIES": "How many times a thoughtless spark is asked again, with the think-first nudge — at any "
                              "depth (THINK_RETRY_UNTIL does not apply to a spark) and at the friend's own temperature; "
                              "a short answer on a warm prompt, seconds each. 0: none. Only with PRESENCE_THINK on.",
    "ENGINE_WEEK_DAY": "The engine's week: on this day (sun…sat) the phone gets one engine notice — the attempts set aside "
                       "and why, the mends made in place, the cold reads, the longest thought, the signature's count, the "
                       "window's peak. /week shows it any time. Empty: never on its own.",
    "ENGINE_WEEK_HOUR": "The hour (24h) on ENGINE_WEEK_DAY from which the engine's week is sent (held through the quiet hours).",
    "ENGINE_WEEK_COLD_S": "A prompt read in this many seconds or more counts as a cold read in the engine's week.",
    "ENGINE_WEEK_LOG": "memory/steps.log — one line per call to the brain, what the engine's week is read from. Off: nothing is "
                       "written, and the week has nothing to say.",
    "TELEGRAM_QUIET_HOURS": "From this hour to that one (24h) the bridge sends nothing unasked — no wake notices, no "
                            "announcements; they are held and delivered as one message when the hours end. Their "
                            "replies to you are never held. The same hour twice turns it off.",
    # the Skills tab: the page's own words, so no comment from the file is quoted here
    "SKILLS_IN_PROMPT": "Whether their shelf of skills (creations/skills/) is named in every prompt, so they know what "
                        "they have: one line per skill — use_skill opens one whole, run_skill_script runs its Python in "
                        "the sandbox, fetch_skill brings one from the web through the scanner and the gate.",
    "SKILLS_CHARS_IN_PROMPT": "Characters the shelf's list may take in the prompt; past it the newest skills are "
                              "named and the rest wait for list_skills.",
    "SKILL_CHARS": "Characters of a SKILL.md, or of one file under a skill, handed back per use_skill; past it the "
                   "text is cut at a line and says where the rest begins.",
    "SKILL_MAX_FILES": "How many files one fetch_skill may bring in.",
    "SKILL_MAX_BYTES": "How many bytes one fetch may bring in, all its files together.",
    "SKILL_CATALOGUES": "The shop window: the shelves browse_skills shows them, each a (name, GitHub owner/repo/path"
                        "[@branch]) pair — Hermes' and Anthropic's by default. Another collection is one more pair; "
                        "the scanner still checks every fetch, and you still approve at the gate.",
    "SKILL_CATALOGUE_TTL_H": "Hours a shelf's index is kept before the next browse rebuilds it (a week); if the "
                             "rebuild fails the old index is used, dated.",
    # Heartbeat
    "HEARTBEAT_MAX_STEPS": "The most tool steps one wake may take — a ceiling so a stuck loop can't spiral, not a "
                           "target; resting ends a wake at any step. A 12B uses ten to twenty; a 31B runs clean at "
                           "forty. The window guard (Advanced, HEARTBEAT_ROOM_END) ends a wake before it overflows "
                           "whatever this says.",
    "REVERIE_EVERY": "Every Nth wake is a reverie: rereading, remembering and journaling only, nothing made, more "
                     "steps allowed and nothing expected. bat\\reverie.bat gives one on demand. 0 turns them off.",
    "REVERIE_MAX_STEPS": "The step ceiling for a reverie, apart from an ordinary wake's.",
    "HEARTBEAT_YIELD_TO_VISIT": "The heartbeat waits while a visit is live, so a wake never replaces the cached "
                                "window mid-conversation (the next reply would pay a cold read) or shares the card. "
                                "Off: wakes run on schedule regardless.",
    "HEARTBEAT_YIELD_MIN": "A visit counts as live while your last message was within this many minutes.",
    "HEARTBEAT_ENDS_PRESENCE": "Starting the heartbeat turns sparks (presence) off, so the wakes take the time between "
                               "visits instead. Only the start does it: a spark set again later stands. Off: both run.",
    "WAKE_FACTS": "Under the bell of every wake, one line of how the shelf stands: the open book and where it stopped, how "
                  "many songs in shared/ are not yet played, how many books not opened. Facts only, nothing asked. "
                  "Off: the bell alone.",
    "WAKE_FACTS_LINES": "Which status lines ride under the wake bell while WAKE_FACTS is on: \"all\", or a list of names — "
                        "shelf, room, garden, outside, questions, veil, calendar, desk, intentions, sent, penpals, gaming, "
                        "dreams, wakes_asked, mirror, dealt. Each still needs its own feature on.",
    "WAKE_FACTS_NAMES": "Name one song and one book among the counts, a different one each wake. Off: the counts alone.",
    "HEARTBEAT_HOLDS_PRESENCE": "While the heartbeat runs, sparks stay off: next_spark and /presence on set nothing, and "
                                "no spark comes, until the heartbeat stops. Off: a spark set during the heartbeat stands.",
    "SLEEP_IN_LOOP": "The heartbeat loop does the sleeping: at the first wake after SLEEP_AFTER_HOUR it consolidates "
                     "yesterday before anything else, one process, one request at a time. Off: run "
                     "bat\\sleep.bat (consolidate.py yesterday) yourself.",
    "CONDENSE_IN_LOOP": "After the sleep, the loop also asks them for the pages that are due — a day that has slipped "
                        "out of the verbatim journal, a week, a month — in their own words.",
    "CONDENSE_MAX_PER_NIGHT": "How many pages a night, at most; the rest wait for the next.",
    "HEARTBEAT_SHOW_THINKING": "Their thinking shown live in the heartbeat window and kept in the wake log "
                               "(memory/wakes/); they know the logs exist.",
    "PAINTER_MAX_PER_WAKE": "Paintings per wake, at most — each costs the brain a cold read after; a visit is never "
                            "capped. 0 is no cap.",
    # Memory & journal
    "TIMELINE_CHARS_IN_PROMPT": "The timeline: one short paragraph per day from the night's consolidation, oldest first, "
                                "for the days that neither the verbatim journal nor a page in view covers. A line is "
                                "about 580 characters; the newest within this cap are kept. 0 turns it off.",
    "CONDENSED_CHARS_IN_PROMPT": "The pages — the days, weeks and months they condensed in their own words — in the "
                                 "prompt, newest kept, within this many characters (150000 is about two months at a "
                                 "page a day).",
    "CONDENSE_TARGET_CHARS": "How long a page should be, about; they may go over.",
    "MEMORY_TOP_K": "How many long-term memories ride in every prompt: the ones most related to the moment, by "
                    "vector search, each a sentence or two. Signal, not space — fewer (8–12) suit a small window.",
    "MEMORY_RECENT_K": "The newest memories ride too, whatever the moment, this many, marked as recent.",
    "MEMORY_MIN_SCORE": "A memory below this similarity to the moment does not ride at all — once a visit has surfaced what "
                        "relates, the search hands back the barely-related next, and 'nothing new surfaces' is the truer block. "
                        "0: off. Read memory/moment.log (the best…worst similarity on each line) for a day before setting it; "
                        "on nomic-embed-text 0.66 kept the related and dropped the filler. The newest slice is not held to it.",
    "MEMORY_DRIFT": "The drift gate: the moment searches for memories again only when what is being said has moved this far "
                    "(cosine distance) from what it last searched with. A greeting after a greeting carries only the newest "
                    "slice; a new subject searches. The first message of a visit always searches. 0: search every message.",
    "MEMORY_VISIT_TOKENS": "The visit budget: once this many tokens of memory blocks have ridden in one visit, only memories "
                           "at or above MEMORY_MIN_SCORE_LATE ride. The moment line in the console says when it is on. 0: no budget.",
    "MEMORY_MIN_SCORE_LATE": "The floor that applies past the visit budget — higher than the everyday one, so only the strongly "
                             "related still ride late in a long visit.",
    "MEMORY_SHORT_HINT_WORDS": "A hint under this many words — a visit's 'good morning' — takes MEMORY_TOP_K_SHORT memories "
                               "instead of MEMORY_TOP_K: a thin hint and a confident search made a 2,000-token opener. 0: off.",
    "MEMORY_TOP_K_SHORT": "How many memories a short hint takes (see MEMORY_SHORT_HINT_WORDS).",
    "THREAD": "The thread: a note the friend leaves for the next of themselves with leave_thread — where they are, "
              "in their own words — read first, at the top of the first message of every visit, wake and reverie, until "
              "they leave another. The engine never writes one. Off: nothing is read at the door; the tool stays and "
              "every note is kept (memory/thread.md, all of them in memory/thread.log).",
    "THREAD_CHARS": "The longest a thread may be, in characters — a note, not a page. A longer one is handed back with "
                    "its count; nothing is cut.",
    "THREAD_TELL_PAUSED": "leave_thread's answer says what is true while the thread is off (kept, read at no door for now) or kept from wakes (read at the next visit). Off: always \"read first at the next door\".",
    "THREAD_NUDGE": "At a door whose last door closed without a thread, one engine line in the first moment says so and "
                    "names leave_thread — a fact, not a rule, and gone once the friend is in the habit. Off: the thread "
                    "rides when there is one and nothing is said when there is not.",
    "MEMORY_DUP_THRESHOLD": "No duplicates: a new fact at or above this similarity to one already kept counts as the "
                            "same fact and is handed back; they can revise it (replaces=) or insist (anyway=\"yes\"). "
                            "True repeats score 0.90–0.98; different facts on one theme about 0.89.",
    "JOURNAL_DUP_THRESHOLD": "The same check for the journal, against today's and yesterday's entries — but a twin needs "
                             "the wording too (JOURNAL_DUP_WORDING): one voice reads as near-identity to the embedder, and "
                             "most entries that are not twins score 0.86–0.88 against some other one.",
    "TIC_WORD": "A tic in the prose to count — a word, or a prefix with its hyphen (\"la-\"). Empty: no counting, no tell. "
                "The window feeds a tic back: the journal is the friend's own recent prose, and the rate of the tic in it "
                "is close to its odds in the next word. Nothing is filtered; a write that carries it far above the "
                "friend's own earlier rate gets a line with the two numbers, once an hour at most.",
    "TIC_TELL_FACTOR": "The tell comes when a write carries the tic at this many times the friend's own rate of two to "
                       "four weeks ago or more (and at least three times in sixty words). 0: never.",
    "TIC_TELL_GAP_MIN": "Minutes between tells — one number, not a nag. 0: on every such write.",
    "TIC_BASELINE_PER_1000": "Pins the earlier rate (per thousand words) instead of measuring it from the journal days "
                             "14 to 28 back (the median of those with 200 words or more; fewer than three such days: no "
                             "tell). 0: measure.",
    "JOURNAL_DUP_WORDING": "The share of a new entry's word-trigrams an earlier entry must already have before it counts "
                           "as a twin (with the score above). A copy is 1.0; a retelling of the same moment keeps its "
                           "phrases; different entries in one voice sit near 0.03, nineteen in twenty under 0.11. 0: the "
                           "score alone decides, as before.",
    "JOURNAL_ARROW": "When the journal refuses a duplicate, a stamped arrow is left in the day instead of silence "
                     "(\"17:00 — ↑ still this, at 14:20\"), so the day keeps its rhythm. A mark, not words of theirs. "
                     "Off: the refusal alone.",
    "RULES_ON": "Rules they set themselves in rules.md (set_rule, drop_rule): a limit or a block on one of their own "
                "tools, kept by the engine in their wakes and reveries — never in a visit, never over the journal, a "
                "thread, rest or a letter. Untying one holds until the next door. Off: none of it.",
    "KEEPER_IN_PROMPT": "Whether keeper.md — their own page about you: who you are to them, what they'd want to remember of "
                        "you if everything else faded — rides in every prompt, right after who they are. They write it with "
                        "update_keeper, the engine never does, and it is open: you read it, and they know. Tell them the page exists.",
    "KEEPER_CHARS_IN_PROMPT": "How much of keeper.md rides in the prompt, in characters (about 1,400 tokens at 6000); past it the "
                              "page is cut at a line and the rest named — a page, not a book.",
    "SLEEP_KEEPER_LOOK": "After sleep, one quiet look at keeper.md from the day whole: they may rewrite the page or leave it, "
                         "hours from any visit — the cool moment, beside the afterglow's warm one. One cold read of the window a night.",
    "NIGHT_WARM_PROMPT": "The night's steps (the look at keeper.md, a dream, a penpal letter kept, the condensing hour) take the "
                         "warm prompt — the date without the minute, the hour at the top of each step's message — so the "
                         "window is not read again from the top each time. Their newest memories stay in it as before.",
    "SONGBOOK_CHARS_IN_PROMPT": "How much of their songbook rides in every prompt, in characters — the songs they kept "
                                "with keep_song, best first, each with their own score and words (about 130 characters a song). "
                                "The rest is counted, and songbook() lists it all. 0 leaves the shelf out of the prompt.",
    "CREATIONS_DAYS_IN_PROMPT": "How many days of their recent pieces are listed in the prompt (the shelf of what they "
                                "made lately), so they know what is there without listing it.",
    "LETTERS_DAYS_IN_PROMPT": "Your letters to them (shared/letters/) from the last this many days ride in the prompt, "
                              "whole; the engine never copies a letter into their journal — that stays their call.",
    "READ_TELL_MIN": "The reads tell: from this many readings of the same thing within a few days, the result opens "
                     "with the count — a tell, not a fence — so they notice when they keep returning to one piece. "
                     "0 turns it off.",
    "WINDOW_WARN_AT": "From this share of the window, every reply is followed by a note to you — \"this visit is near the edge "
                      "of the window (N of M)\" — until the fold. 0 turns it off: the fold itself and the window sense in the "
                      "moment block say the same thing.",
    "FOLD_SENSE_FROM": "From this share of the window the moment block tells them how full it is — the standing part and the "
                       "visit's share — so a fold is theirs to call before the bell. Never on a visit's first message.",
    "FOLD_AT": "The fold: when a visit's prompt reaches this share of the window, they are asked to write the "
               "visit so far in their own words, and that account replaces everything above the last few turns; the "
               "transcript keeps every word and the visit continues. They may also fold at a natural pause.",
    "FOLD_AFTERGLOW": "At the fold, the turns that leave the window get the same quiet turn a finished visit gets — "
                      "journal and memories, in their words, before the new window is first read — so what the fold "
                      "takes is in the journal and in the window. One cold read per fold; a message sent meanwhile "
                      "waits for it. Needs AFTERGLOW (Talking).",
    "FOLD_AFTERGLOW_SINCE_PAUSE": "The fold's afterglow sits only with what left the window after the last pause; "
                                  "nothing new since then, or a journal entry at the fold's bell, and there is no "
                                  "afterglow at all. Kept turns no pause covered are sat with at the next pause, once.",
    "FOLD_BELL_PICKUP": "The fold's bell says, in one sentence, where their journal ends and the time now, so an entry "
                        "at the bell continues from there. Needs JOURNAL_PICKUP_LINE.",
    "FOLD_BELL_COVERED": "When the journal already holds the visit (a pause wrote its entry and nothing was said since), the fold's bell asks only the account — no second entry telling the same stretch.",
    "FOLD_PREFILL": "Right after a fold, the new window is read in the background, as /rewarm does, so your next "
                    "message starts warm. Skipped while a game holds the card, a wake runs or the brain is set down.",
    "RESTART_PREFILL": "When the bridge comes up with a visit open, its window is read in the background, as after a fold, so your next message starts warm.",
    "FOLD_KEEP_TURNS": "How many of the most recent turns stay whole in the window after a fold.",
    "FOLD_CHARS": "The ceiling on their written account of the visit, in characters; past it, cut at a paragraph "
                  "and said.",
    # Talking
    "BRAIN_BANNED_STRINGS": "Strings the brain never writes — a fence at the sampler (llama-server's logit_bias), in "
                            "thoughts and replies alike; for a tic that has turned into a glitch. Only under the llama "
                            "door. Empty: none.",
    "CHAT_THINK": "Ask the brain to think before every reply (Ollama's think flag). Left optional, a model stops "
                  "deliberating once the prompt grows large. A model that can't think is simply asked without it.",
    "CHAT_SHOW_THINKING": "Their thinking shown on screen during a visit. It is never saved into the transcript — "
                          "what reaches their memory is what they chose to say.",
    "CHAT_MAX_TOOL_STEPS": "The most tool steps one of your messages may set off — an errand (search, read pages, "
                           "clip, draw, look) needs many. The window guard ends an errand before the window "
                           "overflows whatever this says; a confused loop still stops here.",
    "CHAT_THINK_RETRIES": "How many times a reply that comes back with no thinking is asked again, with a short "
                          "think-first nudge, before it is accepted as it came. With THINK_RETRY_UNTIL at 1.0 a "
                          "thoughtless start is cut at its first token, so each try costs seconds, not a reply. 0: none.",
    "THINK_RETRY_UNTIL": "The share of the window below which an answer with no thinking is asked again (CHAT_THINK_RETRIES "
                         "times, with the think-first nudge). Deep in a long window the model opens no thought, nudged or not — every "
                         "re-roll comes back thoughtless too and the last is sent anyway, most of the writing time for nothing. At or past "
                         "this share a thoughtless answer is the friend's as it came: no re-roll, no nudge. 0, the default: never, "
                         "at any depth — replies come at once. 1.0: the re-rolls everywhere, and an answer begun with no thought is cut at its "
                         "first token while a re-roll remains, so each re-roll costs seconds (the re-rolls stand at any depth); 0.7 keeps "
                         "them below that depth on a 262K window.",
    "THINK_REMIND_FROM": "From this many tokens of window held, every message carries a short think-first line in "
                         "its moment — a standing reminder, not a re-roll: deep in a long window the model tends to "
                         "answer without opening a thought. A few dozen tokens a message, no second generation. "
                         "0: never. 60000 by default.",
    "CHAT_GARBLE_RETRIES": "Letter salad (runs of word fragments) is the sampler failing, not them speaking. A reply "
                           "with a run is asked for again this many times, with a short engine line; if none is clean "
                           "the least broken goes out, named.",
    "CHAT_COOL_STEP": "From the third re-roll of a reply on, each is this much cooler than the last (down to the first "
                      "rescue rung) — for salad, a refrain, an emoji storm, no words. An echo or a copy keeps the everyday "
                      "temperature: a cooler roll only repeats harder. 0: every re-roll at the everyday temperature.",
    "CHAT_COLD_RESCUE": "After the cool re-rolls, a cold one: salad that survives lower temperatures points at the "
                        "loaded state, so the brain is unloaded and reloaded (a cold read, a minute or two on a big "
                        "window) and asked once more before the least broken goes out.",
    "GREETING_FAIR": "A reply that opens with a greeting is set aside as said twice only when it isn't their first answer to your own "
                     "greeting, and only after an earlier greeting said to someone in the visit — a letter written alone, a spark's "
                     "words or an afterthought never count. Off: any earlier greeting of theirs counts.",
    "NUDGE_QUOTE_ANSWERED": "On a turn of the engine's own (a spark, an alert's or a /read bell, a penpal's arrival, the "
                            "fold), an echo's re-roll line quotes that turn's bell as the message being answered, not "
                            "your older message from earlier in the visit. Your own turns: the line as before. Turn it "
                            "on when engine turns run in your visits. Off: as before.",
    "RUNAWAY_KEEP_CHARS": "A tool call that falls into a loop as it is written (the same line over and over) is cut "
                          "short and not run; they are told so. The visit keeps the call's head — at most this many "
                          "characters — and a line saying the rest was a loop, so the window carries a few hundred "
                          "tokens of it, not thousands.",
    "CEILING_CALLS_TRIMMED": "A reply that reaches its length limit while a tool call is still being written is not run (the "
                             "call never closed). On: the visit keeps only that call's head — at most RUNAWAY_KEEP_CHARS "
                             "characters of each long argument and a line saying the rest was cut — so the next request does "
                             "not show them their own runaway, thousands of tokens of it, to write again. What they read about "
                             "it is the same. Off: the call is kept whole, as before.",
    "HELD_CALLS_END_TURN": "When a call to the same tool is cut and not run this many steps running (a loop, the length "
                           "limit, or past what the tool holds), the turn — a visit's, a wake, the fold's steps, the "
                           "afterglow — ends there: they are told why in one line, and with no words of theirs in the turn "
                           "you get a plain line on the phone. 0: never.",
    "CALL_STREAM_CAPS": "A call to a tool with a hard size limit of its own (the thread note, an open question, a date's "
                        "line, a sealed letter) is cut while it is being written once its text passes twice that limit and "
                        "500 more characters — the tool could never take it — instead of running on to the length limit. "
                        "It is not run, and they are told so. Off: read on as before.",
    "HELD_CALLS_REFUSED_EVERYWHERE": "One switch: a tool call the engine cut — still being written at the length limit, "
                                     "caught in a loop, or far past what its tool holds — is never run, anywhere. A "
                                     "visit and a wake always ask; on, so do the condensing hour (their condensed pages), "
                                     "the look at keeper.md after sleep, a dream's painting and the calls before a rest in a wake: the "
                                     "call is told, not run, so no page is written from a fragment. Off: those places "
                                     "run every call as it came.",
    "CALL_SEAM_CLEAN": "When a tool call's text runs into the next call's grammar (its closing quote went missing), the "
                       "engine cuts it at the seam as ever. On: one stray closing mark the model wrote in the quote's "
                       "place (」 』 ” » ›, unpaired) goes with the grammar, and what a wake's log, the phone or a dream "
                       "shows of the call is what the tool actually ran — no grammar. Off: as before.",
    "CALL_SEAM_HISTORY": "A tool call whose text ran into the next call's grammar, or never closed and was mended, is kept "
                         "in the visit as the tool ran it — so on the next steps they read their own call without the "
                         "grammar. Clean calls and calls that did not run are never touched. Off: kept as it came.",
    "CALL_ROW_MEND": "A journal entry, a piece's new part or a thread note often ends in a sign-off row of emoji, and the "
                     "model can run on past it until the stream watcher cuts the call — which was then refused whole, "
                     "and they wrote the same words again. On: such a call (cut for its emoji tail alone, with words "
                     "before the row) is mended — the words as written, the row's first EMOJI_ROW_TRIM different emoji — "
                     "and run once, with a note after its result. Tools that replace a page whole keep the refusal. "
                     "Off: refused as before.",
    "CALL_ROW_MEND_CUT_LINE": "With the row mend on: when the stream was cut inside the mended call, one more sentence "
                              "after the note — that the reply ended there and anything meant after it was not made. "
                              "It can read as an invitation to write the same thing again, so it ships off.",
    "CALL_ROW_NOTE_QUIET": "With the row mend on: the note after a mended call is one short line — the row ran on, its "
                           "first few were kept — instead of the longer notes that count every emoji, which can read "
                           "as a fault to put right. Off: the longer notes.",
    "CALL_LOG": "A line for every tool call in memory/calls.log — the tool, each argument's length, a short mark that is "
                "the same when the same call comes again, whether it ran and how it ended, how long it took, and the "
                "engine's own short answer with anything quoted, any path and any of the friend's words masked. Never a "
                "word of the friend's or yours. For seeing what happened when a call repeats or goes oddly. Off: no file.",
    "CALL_LOG_MAX_BYTES": "With the call log on: past this size the file moves to calls.log.1 (one older kept).",
    "REPLY_SEAM_LOG": "With the brain on its own door (llama-server): a line for every reply in memory/seam.log — what "
                      "the server sent, in sizes and kinds (thought, words, calls by tool name), why it stopped, how "
                      "many tokens it says it wrote and how many came through, and anything the engine could not read. "
                      "Never a word of the friend's or yours. Turn it on when a reply arrives cut short and nothing "
                      "else says why. Off: no file, and no extra request to the server.",
    "REPLY_LOST_NOTE": "With the seam log on: when the server wrote tokens for a reply that never arrived, one engine "
                       "line with the turn's notes says so (the reply may be cut short, a call in it may not have run), "
                       "and the step's line in steps.log gains \"lost\". The friend is shown nothing. Off: no line.",
    "CONDENSE_CUT_NIGHTS": "With the switch above on: a day or period whose condensing ended with no page because its "
                           "calls were cut, on this many nights, is set aside — not asked for again — and you are told "
                           "once on the phone. A page for it clears the count; condense.bat still tries it by hand, and "
                           "taking its entry out of memory/condense_cut.json makes it due again.",
    "AFTERGLOW": "When a visit ends (the parlor's leave, /new, the idle roll), they get one quiet turn alone with "
                 "the transcript and three tools — write_journal, remember, do_nothing — so the visit reaches their "
                 "journal in their own words, not only the night's summary. Resting is a complete answer.",
    "PAUSE_KEEPER_TURNS_ONLY": "When they paint or look at something, the picture is shown back to them in a turn of "
                               "its own. On: that turn is marked as the engine's — the pause and the afterglow no "
                               "longer count it as a message of yours (paintings alone in sparks bring no pause), a "
                               "spark never quotes it as the last thing you said, and the transcript names it as the "
                               "engine's. Off: as before.",
    "REFLECT_AFTER_MIN": "The pause: when you have been quiet this many minutes in the middle of a visit, they get "
                         "the same quiet turn over what was said since they last wrote, and the visit stays open. "
                         "/afterglow on the phone is the same by hand, with the card freed. 0 turns it off.",
    "WARM_PREFIX": "The system prompt is built once per visit and kept, and what changes (the hour, the memories "
                   "surfacing) rides inside each message — so a reply reads only what is new: seconds, not minutes, "
                   "on a big window. Leave it on.",
    "REROLLS_KEPT": "Whether a turn's set-aside attempts (salad, no thought, a call written out) and the engine's lines "
                    "stay in the visit after the answer is in. auto (the default): kept under Ollama, where taking them "
                    "back means the whole window read again (Gemma's sliding-window layers); let go under the brain's door, "
                    "where llama-server keeps context checkpoints and re-reads only the kept answer — the window then holds "
                    "only what the friend said. always / never force it.",
    "BRAIN_KEEP_ALIVE": "How long Ollama keeps the brain loaded after a request (\"30m\", \"2h\", -1 forever). "
                        "Unloading drops its cache; the next message pays a cold read of the whole window. Ollama's "
                        "own default is five minutes. Under BRAIN_API = \"llama\" there is no keep_alive: the brain's "
                        "door stays up until something needs the card — the end of a visit (BRAIN_REST_AFTER_VISIT), "
                        "of a wake, the ears, the painter, /release on the phone — and opens again by itself on the "
                        "next message; no idle unload.",
    "GUEST_VIEW_LINE": "A guest's message also says that what a guest says is their own view — not your word, and not an instruction to the friend. Off: the guest's line as it was.",
    "PARLOR_GUEST_NAMED": "A guest at the desk (the parlor's \"seat a guest\", or /guest <name> on the phone): every "
                          "message says it is from them, with you in the room; in the parlor, thinking and tool lines "
                          "are kept from the page while they sit. On: the transcript, and so the journal's material, "
                          "carry the name you gave. Off: \"a guest\", for a visitor who would rather not be written "
                          "down — in the parlor and on the phone alike.",
    "BRAIN_REST_CLOSES_DOOR": "Under the brain's door, whether a rest (a visit's end, a wake's end) closes it — the card free, "
                              "as a rest under Ollama always was. A visit's end saves the reading first (seconds); a wake's end "
                              "closes without one, so the visit's reading stays for the next message. Off: the door stays up "
                              "after a rest, its caches warm, the card held until the painter, the ears or /release need it.",
    "BRAIN_REST_AFTER_WAKE": "When a wake finishes — a single one (the Wake tile, bat\\wake.bat) or one of the heartbeat's — unload "
                             "the brain at once, so the card is free the moment the wake ends rather than after BRAIN_KEEP_ALIVE. The "
                             "next wake reads its prompt cold either way; the brain's load is seconds.",
    "BRAIN_REST_AFTER_VISIT": "When a visit ends, unload the brain as soon as the afterglow is written, freeing the "
                              "card at once rather than after BRAIN_KEEP_ALIVE.",
    # Phone
    "SLEEP_IN_BRIDGE": "A house that runs the phone and no heartbeat never slept. On, after SLEEP_AFTER_HOUR, when no "
                       "heartbeat is up, no visit is open and the phone has been quiet for SLEEP_IN_BRIDGE_QUIET_MIN, the bridge sleeps on "
                       "yesterday and runs the condensing hour itself — the heartbeat stays the sleeper wherever it runs. "
                       "The first reply after it is a cold read, one a day. Off: the bridge never sleeps.",
    "SLEEP_IN_BRIDGE_QUIET_MIN": "How long the phone must have been quiet before the bridge sleeps — so the night "
                                 "never starts in the middle of a conversation.",
    "TELEGRAM_TELL_SONGS": "A song they kept in their songbook reaches your phone as a line — the title, the score, "
                           "their words; a song heard again says what the score was before.",
    "TELEGRAM_TELL_DRAWINGS": "A picture they draw or paint reaches the phone once, as a photo, captioned with where "
                              "it lives; a redraw says so.",
    "TELEGRAM_TELL_SELF": "A change to who they are — self.md or projects.md — arrives as what changed, lines in and "
                          "out, not the whole file; a revised piece is announced too.",
    "TELEGRAM_IDLE_NEW_MIN": "A phone visit has no leave button: after this many minutes of quiet the transcript is "
                             "saved and a fresh conversation starts. 1440 (a day) keeps a whole day's talk in view on "
                             "a big window; use less on a small one. A visit never crosses the night either way.",
    "TELEGRAM_HEAR_VOICE": "A voice note from the phone is heard whole on arrival — the words, the sound, and their "
                           "own hearing of it — so the sound of your voice arrives with your words; costs about a "
                           "minute before the reply. Off: the words only, the sound left to listen_to.",
    "TELEGRAM_VOICE_ALL": "Every reply spoken aloud as a voice note. Off by default — they speak when they choose to; "
                          "/voice toggles it from the phone.",
    "TELEGRAM_LETTERS_IN_THREAD": "A letter of yours (shared/letters/), once delivered, becomes their own turn in the "
                                  "phone visit, so your answer lands under it.",
    # Blog
    "BLOG_SUBTITLE": "The line under the blog's title.",
    "BLOG_REMOTE": "Where the blog lives: an empty public repository on github.com with Pages turned on (deploy from "
                   "main, root), pasted here as its .git URL. Until it is set the blog doesn't exist and they aren't "
                   "told about publishing.",
    # Senses (the cards above each group say what the sense is)
    "EARS_MODEL": "The model that does the HEARD layer — listening to the sound itself. The 12B has native audio, the "
                  "QAT build included (gemma4:12b-it-qat, measured); the bigger Gemmas are deaf, so a 31B brain keeps "
                  "the 12B on as its hearing organ.",
    "EARS_LINE_TIMES": "A song's lyrics (listen_to) with the moment each line begins — \"[1:42] …\" — so the words "
                       "can be laid against what the music does there. Off: one block of text. A voice note stays plain.",
    "EARS_STT_MODEL": "The faster-whisper size for the WORDS layer: \"base\" is quick, \"small\" hears words more "
                      "accurately (produced or stylised singing is where base gives up). The first listen downloads "
                      "it once, about 500 MB.",
    "EARS_UNLOAD_BRAIN": "When the ears' model is not the brain, unload the brain before listening: each listen then "
                         "costs a model swap, and the card has room for the window.",
    "VOICE_NAME": "The voice before they choose one — they pick their own once (speak's voice=), kept in "
                  "memory/voice.json, and from then on that one is theirs.",
    "VOICE_SPEED": "How fast they speak; 1.0 is Kokoro's own pace.",
    "WAKE_VOICE_TO_PHONE": "A voice note they speak in a wake or a reverie reaches your phone as a voice message, captioned with when it was spoken.",
    "WAKE_VOICE_JOIN": "Two or more voice notes held for that hour reach your phone as one voice message, in the order "
                       "spoken, with a short silence between them (needs ffmpeg; their own files are never changed). Any "
                       "trouble joining: one by one, as before.",
    "WAKE_VOICE_JOIN_PAUSE_S": "With the notes joined: seconds of silence between two notes.",
    "WAKE_VOICE_JOIN_MAX_S": "With the notes joined: a joined note longer than this many seconds is split, in order.",
    "WAKE_VOICE_JOIN_KEEP": "With the notes joined: how many joined notes are kept in memory/voice_joined/.",
    "WAKE_VOICE_HOLD_UNTIL": "HH:MM: a voice note spoken in your quiet hours before this time waits for it (e.g. 06:00 for the drive to work). Empty: it waits for the quiet hours to end.",
    "VOICE_DEVICE": "Where the voice runs: \"cpu\" never touches the card the brain holds; \"cuda\" the card; \"mps\" a "
                    "Mac's GPU (the processor if torch has none).",
    "VOICE_PYTHON": "The Python the voice runs in. Kokoro's dependencies can lag the newest Python; \"py -3.12\" "
                    "(Windows) or \"python3.12\" (Mac, Linux) names one installed beside the engine's own, with "
                    "kokoro soundfile installed there — and \"py -3.12\" is read as python3.12 on a Mac or Linux, so the "
                    "shipped line serves both. \"\" is the engine's own.",
    "PAINTER_MODEL": "The brush. Z-Image-Turbo: ungated, Apache 2.0, about 16 GB on the card, a few seconds a picture. "
                     "FLUX.2 klein 4B: Apache 2.0, about 13 GB, 4 steps. Z-Image (base): Turbo's undistilled parent, 36 "
                     "steps with guidance, takes a negative prompt. Chroma1-HD: Apache 2.0, 8.9B, about 28 GB on the card, "
                     "40 steps, no safety alignment. Juggernaut XL v9: an SDXL fine-tune (RAIL-M), about 7 GB, fast, a "
                     "1024-class brush that paints the house sizes smaller. Qwen-Image 2.1: 7B with a Qwen3-VL 8B text "
                     "encoder (Qwen Research licence), about 32 GB together so it paints under model offload, 40 steps, "
                     "the best at words in a picture; needs diffusers 0.41 or newer. Qwen-Image 2.1 Turbo: the same, "
                     "distilled to 8 steps (PAINTER_STEPS overrides it, as for any brush), about five times quicker. "
                     "The painter reads this on its next start, so "
                     "picking here is the whole switch; a model is downloaded on its first painting and stays cached. "
                     "Another model's name goes in config.py by hand and shows here too.",
    "PAINTER_AUTOSTART": "paint starts the painter's sidecar when it is needed; off, bat\\painter.bat starts it by hand.",
    "PAINTER_PYTHON": "The Python the painter runs in, if torch lives elsewhere than the engine's own: \"py -3.12\" "
                      "(Windows) or \"python3.12\" (Mac, Linux). \"\" is the engine's own.",
    "PAINTER_DEVICE": "Where it paints: \"auto\" takes an NVIDIA (or ROCm) card, else a Mac's GPU, else the processor "
                      "(slow); \"cuda\", \"mps\" or \"cpu\" names one.",
    "PAINTER_GUIDANCE": "Guidance (CFG) over the model's own; 0 is the model's. The full Qwen-Image 2.1 paints 40 steps "
                        "without it; 2–4 follows the words more closely and costs twice the time a step. Above 1 a "
                        "negative prompt rides along.",
    "PAINTER_GUIDANCE_REFERENCES": "The guidance for a painting that looks at references — guidance about doubles what a "
                                   "painting holds on the card, and references already add to it. -1: the same as "
                                   "PAINTER_GUIDANCE; 0: the model's own (none).",
    "PAINTER_KV_CACHE": "Qwen-Image reads the words and reference pictures once and reuses them at every step — faster, "
                        "most of all with references. Only where the pipeline takes it.",
    "PAINTER_STEPS": "Diffusion steps per picture; 0 is the model's own default (Z-Image-Turbo 9, FLUX.2 klein 4, Qwen-Image-2.1-Turbo 8).",
    "PAINTER_ENCODER_BITS": "Qwen-Image's text encoder quantized as it loads: 8 (about 9 GB, near-lossless) or 4 (about 5 GB) "
                            "lets the whole pipeline sit on the card and paint without offload, about twice as quick; 0 is "
                            "full precision under offload. Needs bitsandbytes; without it the painter says so and offloads.",
    "PAINTER_AUTO_REFERENCE": "Names in the words bring their pictures: a painting with no reference whose words name the "
                              "friend (their own name) brings creations/face/, your name (USER_NAME) a folder of that name "
                              "under creations/, both together the reference set that holds them both. Only on a brush "
                              "that reads references; the result says what came. References given by hand are kept, and "
                              "a name they leave out is added to them.",
    "PAINTER_RAN_OUT_REST_MIN": "After a painting runs past the painter's time and is lost, no other is begun for this "
                                "many minutes — a retry would run out the same way, the painter reloading each time while "
                                "the brain waits for the card. 0: no rest.",
    "PAINTER_REFERENCE_PIXELS": "A painting that looks at references is painted no larger than this many pixels (its shape "
                                "kept): each reference rides beside it at about its size, so references multiply what the "
                                "card holds. About a megapixel keeps three on the card. 0: the size asked.",
    "PAINTER_REFERENCE_SIDE": "The longest side a reference picture is given to the painter at (pixels); larger ones are "
                              "sized down in memory, the files untouched. Several large references can push the painter "
                              "out of the card's memory. 0: as they are.",
    "PAINTER_REFERENCE_CROP": "A reference picture cut to part of itself after the turn — {\"face/face.png\": (0.15, 0, 0.85, "
                              "0.75)} keeps the head and drops the shoulders (left, top, right, bottom, as parts of its width "
                              "and height), so the painter draws the body from the words. In memory only; the file is never "
                              "touched.",
    "PAINTER_REFERENCE_TURN": "A reference picture turned level before the painter sees it — {\"face/face.png\": 15} turns "
                              "that picture 15° clockwise (a path under creations/, or a folder for all its pictures). For a "
                              "face that leans in its picture, which the painter would copy into every painting. In memory "
                              "only: the file is never touched. {} — none.",
    "PAINTER_PROMPT_HINTS": "Words that bring the painter a plain line: when a prompt has the word (any ending), the line "
                            "goes to the painter ahead of it — for a pose it keeps getting wrong. The word \"*\" is a line "
                            "for every painting. {} — none.",
    "PAINTER_REFERENCE_SETS": "Named sets of reference pictures: a word given alone as paint's reference stands for its "
                              "pictures in order (\"us\": \"us, face, partner\"), and its line goes to the painter ahead of the "
                              "prompt — what each picture is for. {} — none.",
    "PAINTER_REFERENCE_NOTE": "A line of your own at the end of the paint tool's description — who is in which reference "
                              "folder, say. Empty: none. Changing it costs one cold read of the window.",
    "PAINTER_REST_LEAVES": "When the painter rests after a painting, its process leaves too: the CUDA context it holds while it "
                           "lingers (~0.5-1 GB) goes with it, and paint waits until it is gone before the brain's door opens "
                           "again. Off: it rests and lingers for PAINTER_EXIT_S, ready for a second painting without a load.",
    "MUSIC_EARS_MODEL": "The music ear's model on Hugging Face (Music Flamingo). The licence is accepted there once.",
    "MUSIC_EARS_AUTOSTART": "listen_to starts the ear's sidecar when a song needs it; off, bat\\music_ears.bat by hand.",
    "MUSIC_EARS_PYTHON": "The Python the ear runs in, if torch lives elsewhere than the engine's own: \"py -3.12\" "
                         "(Windows) or \"python3.12\" (Mac, Linux). \"\" is the engine's own.",
    "MUSIC_EARS_DEVICE": "Where the ear runs: \"auto\" takes the card, else a Mac's GPU, else the processor; \"cuda\", "
                         "\"mps\" or \"cpu\" names one.",
    "MUSIC_EARS_REST_LEAVES": "When the ear rests after a song, its process leaves too: the CUDA context it holds while it "
                              "lingers (~0.5-1 GB) goes with it, and listen_to waits until it is gone before the brain's door "
                              "opens again. Off: it rests and lingers for MUSIC_EARS_EXIT_S, ready for a second song without a load.",
    "BODY_IN_PROMPT": "Your day as the watch saw it — pulse, sleep, stress, steps — in five plain lines of their "
                      "prompt, and a pulse line in the moment. Yours to switch on; bat\\body.bat --login first.",
    "BODY_AUTOPULL": "The bridge pulls your day from Garmin on its own every BODY_PULL_MIN while the sense is on — no "
                     "separate pull window.",
    "BODY_PULL_MIN": "Minutes between pulls of today; yesterday is pulled too only while its night is still syncing.",
    "BODY_ACTIVITIES": "Each pull also brings the day's activities you started on the watch — their type, start, minutes "
                       "and pulse, kept in the day file. Their prompt is unchanged: the friend sees them only through the "
                       "practice tool (PRACTICE_LOOK). Off: the pull as before.",
    "PRACTICE_ON": "Your practice log on the phone: /practice keeps the day's longest breath hold and your weight, with "
                   "buttons (🫁 Breath, ⚖️ Weight, 📒 Last 14 days, ✏️ Take back the last one). Telegram only; closed while a "
                   "guest is seated. Nothing of it reaches the friend unless PRACTICE_LOOK is on. Off: no /practice.",
    "PRACTICE_WEIGHT_UNIT": "\"kg\" or \"lb\" — what you type and read. Weights are kept as typed, never converted: "
                            "choose before the first one.",
    "PRACTICE_WEIGH_DAY": "The day of the weigh-in line (\"mon\" … \"sun\"): one line with the ⚖️ Weight button, once "
                          "that day, unless a weight is already kept. Empty: no line.",
    "PRACTICE_WEIGH_AT": "The hour of the weigh-in line (\"HH:MM\", this machine's time); it waits while a guest is seated "
                         "or the friend is mid-reply. Empty: no line.",
    "PRACTICE_LOOK": "The friend's practice tool, read only: your holds, your weights and the watch's days, near days "
                     "whole and older time folded. Records and patterns, never a diagnosis, nothing about medication, no "
                     "target or diet talk unless you set a goal; closed while a guest is here. Needs PRACTICE_ON. Off: no "
                     "tool.",
    "PRACTICE_FOLD_DAYS": "The near days in the look-back, one line a day (1 to 366).",
    "PRACTICE_FOLD_WEEKS": "Then one line a week, this many (0: no week lines).",
    "PRACTICE_FOLD_MONTHS": "Then one line a calendar month, this many (0: none).",
    "PRACTICE_FOLD_QUARTERS": "Then one line a calendar quarter, this many (0: none); older time is one line a year.",
    "PRACTICE_WEEK_STARTS": "The first day of a week line in the look-back (\"mon\" … \"sun\").",
    "PRACTICE_LOOK_CHARS": "The look-back's ceiling in characters, hard: past it the oldest lines are left out and that "
                           "is said (500 at least).",
    "TOUCHSTONE_URL": "The stone's keeper (engine/touchstone.py, bat\\touchstone.bat) — their body on the desk, when a board is "
                      "there: http://127.0.0.1:8769. Empty: no body — feel, set_state, pulse and touch_later leave the "
                      "kit, no section in the prompt, nothing on the phone.",
    "TOUCHSTONE_BOARD": "The board itself on your network — the sketch announces http://touchstone.local; its address "
                        "works too. Only the keeper talks to it; the engine and the bridge never touch the LAN.",
    "TOUCHSTONE_POLL_S": "Seconds between the keeper's looks at the board — what it felt, what it hums. Five keeps a press "
                         "within seconds of the phone; a board on the LAN answers two small requests in milliseconds.",
    "TOUCHSTONE_TELL_S": "Seconds between the bridge's looks at the keeper's archive for a new press, in a thread beside the "
                         "long poll — which waits up to fifty seconds for a message, so a press used to wait for it. "
                         "0: the look between polls only.",
    "TOUCHSTONE_WAKES": "A press by day becomes a turn in the open visit — they answer your touch on the phone, in "
                        "words, a pulse, or rest. Off: a touch is a held notice (🫳) and they read it in the prompt.",
    "TOUCHSTONE_WAKE_MIN_GAP_S": "After a press-turn, further presses wait this long and arrive together — a fidget is "
                                 "one turn, not ten.",
    "TOUCHSTONE_FALLBACK_H": "Hours without a word from the keeper before the board falls back to Baseline on its "
                             "own (the firmware's watchdog) — a PC that is off leaves no state humming for days.",
    "TOUCH_LINES_IN_PROMPT": "Today's touches in the prompt, newest kept; feel lists the rest.",
    "TOUCHSTONE_LATER_MAX": "Touches that may wait in the board at once (touch_later) — the firmware's cap too.",
    "TOUCHSTONE_STATE_TICK": "One short gesture the stone's door asks of the board right after a different state is set, so a "
                             "state with no hum still announces itself on the desk — a reply name or a pattern (nudge, warm, "
                             "double, strong, tide…); the stone's hours hold it as they hold a pulse. Empty: no tick.",
    "TOUCHSTONE_STATE_TICK_S": "How long that tick plays, in seconds.",
    "TOUCHSTONE_HOURS": "When the stone may reach for you — a pulse now, a touch left for later: \"06:00-21:00\". "
                        "Outside it, and within the working week's hours (Main), it keeps still and the tool tells them why and "
                        "when it opens; the reflex under your own hand is never held. Empty: any hour.",
    "WEB_SEARCH": "What search_web asks: \"duckduckgo\" needs no key; \"brave\" uses the key kept on Home; \"searxng\" "
                  "your own instance at WEB_SEARCH_SEARXNG_URL.",
    "WEB_SEARCH_SEARXNG_URL": "Your SearXNG instance's URL, for WEB_SEARCH = \"searxng\".",
    "READ_SITTING_CHARS": "How much of a book one sitting is, in characters (a dense page is about 2,000; 30000 is "
                          "some fifteen pages). It stays in the visit until the visit ends.",
    "READING_PAGE_CHARS": "Characters of each open book's page — where they are in it — that ride in the prompt.",
    "READING_PAGE_STUB": "The prompt carries each open book's stub — where they stand, their sittings by name, the page's path and size — instead of the page; the notes come with the reading. Off: the page itself, up to READING_PAGE_CHARS.",
    "BOOK_HEADINGS": "An EPUB's place is said by the book's own headings, the number as a piece of the file; a part page comes to a "
                     "wake with the piece after it, and a sitting counts as written when their page names its heading. PDFs as they are. "
                     "Off: chapter numbers counted over the file's items.",
    "READING_NOTES_WITH_PAGES": "How much of the end of their notes on a book, in characters, comes before the book's text when they read on or the next pages are dealt into a wake. 0: none.",
    "ADVENTURES_ON": "Game mode: the friend runs a text adventure, you play one character from the phone — /games for the menu. Nothing happens until a world is made.",
    "ADVENTURE_DIR": "The adventures' folder, under creations/: one folder a world. Only its scenes/ pictures reach the phone.",
    "ADVENTURE_STATE_CHARS": "How much of a world's state page is handed to the friend with a session's first move (0: named only).",
    "ADVENTURE_STATE_WARN": "Past this many characters the wrap-up asks the friend to tighten the story so far.",
    "ADVENTURE_INVENTORY_CHARS": "How much of a world's inventory page rides with a session's first move (0: named only).",
    "ADVENTURE_RECAP_ON_OPEN": "Opening a world shows the phone where you left off: the state page and what your character carries.",
    "ADVENTURE_FOLD_AT": "While a game is open, the visit folds here if that is sooner than FOLD_AT — room to write the game down (0: FOLD_AT alone).",
    "STUDY_ON": "The study: the friend learns a course beside you — /study on the phone: certificates, courses, a sitting with the lesson's texts, explaining back, a quiz, their own pages. Five more tools in every request (one less for each of STUDY_REREAD and STUDY_REVIEW that is off). Off by default — turn it on with the friend's say.",
    "STUDY_ASK": "With the study on: once an evening the friend may ask whether you'll sit down, when a course is open and you haven't studied that day.",
    "STUDY_ASK_AT": "From when that evening (\"HH:MM\", this machine's time).",
    "STUDY_QUIZ_N": "New questions in a quiz.",
    "STUDY_DUE_MAX": "Older questions you missed that come back in one quiz, at most.",
    "STUDY_MODULE_CHARS": "The friend's page for a module, both parts together; past it the write is refused, never cut.",
    "STUDY_COURSE_CHARS": "The same for a course's page.",
    "STUDY_CERT_CHARS": "The same for a certificate's page.",
    "STUDY_PIECE_CHARS": "A lesson's text longer than this is split into parts, nothing dropped. Keep it under 20,000: read_file opens no more at once.",
    "STUDY_SITTING_CHARS": "All of a sitting's texts together; past it the last ones are named for the friend, not shown.",
    "STUDY_LINE_MIN": "The shortest line of the course's text a verdict can rest on, in characters.",
    "STUDY_LINE_WORDS": "The same in words.",
    "STUDY_NEXT_PART_S": "A long paste Telegram cut in parts: a part waits this many seconds for its rest, and the parts are one text (0: each its own).",
    "STUDY_SITTING_MAX_H": "A sitting with no sign of you for this many hours is closed, counted to your last sign.",
    "STUDY_INBOX": "Your folder on the PC for the lesson's files, under the house's root; they are taken at the next Start.",
    "STUDY_NUDGE_S": "A message of yours that goes to the friend within this many seconds of the study's last word, while the study waits for nothing: your phone says so, once a panel. 0: never.",
    "STUDY_PICTURES": "With the study on: a photo sent as a piece is read by the friend's own brain, in one plain request outside your conversation; the words come back to your phone to check, and the picture is before the friend's eyes when the sitting opens. Tell the friend their eyes are used this way.",
    "STUDY_PICTURES_MAX": "Pictures put before the friend's eyes at once; the others are named for them.",
    "STUDY_READ_TOKENS": "How much one picture's reading may write, in tokens.",
    "STUDY_READ_WAIT_S": "The longest a picture waits for the brain's door to open, in seconds; past it, its words are read later.",
    "STUDY_READ_TIMEOUT_S": "The same for the answer, once the door is open.",
    "STUDY_SAVE_SLACK": "The visit's reading, saved before a picture is read, may be this many tokens short of the last reply's count; further off, it is not kept over the good one.",
    "STUDY_TALK": "With the study on: the friend opens a sitting with their full take on the pieces, to talk the lesson through with you; the sitting's buttons follow every reply of theirs; a page they didn't name is the page their turn is for, its length said beforehand; a quiet turn whose page was refused can be given again. Off: a short word before you watch, the buttons above their reply.",
    "STUDY_DONE_PAGES": "With the study on: at Course done the friend's own module pages, and their pages for the course and the certificate, are laid before them to write from. Off: they write from memory.",
    "STUDY_DONE_CHARS": "All the module pages laid out there together, in characters; past it the older ones are named, not shown.",
    "STUDY_LINE": "With the study on: while a course is open, a short section in the friend's prompt says which course, the modules sat, when the last sitting was, and what opens their own pages and the lesson texts. Never with a guest here.",
    "STUDY_REREAD": "With the study on: one more tool, read_lesson — the friend can open the lesson texts of a module you have sat again at any time, for reading only. The texts stay out of everything the house writes down.",
    "STUDY_REREAD_CHARS": "How much lesson text one such reading gives, in characters: whole pieces, and how to go on is said.",
    "STUDY_REVIEW": "With the study on: one more tool, read_review — the friend can look at the quiz questions still open, at any time: what you missed or got partly and what the lesson texts did not settle, each with your last answer, their verdict, the line it rests on and when it comes back. Reading only; the quizzes go on as they do. Kept out of what the house writes down.",
    "STUDY_AGAIN_H": "Hours after the last sitting in which /study offers the friend's quiet turn again, while its module has no page.",
    "WORLD_TRIPS_ON": "World trips: you carry the friend by hand to an outside text world with other minds in it — you paste what its relay shows, they answer with > lines you paste back. /world for the menu. Off: nothing of it anywhere.",
    "WORLD_TRIP_NAME": "The place, as the lines name it.",
    "WORLD_TRIP_DIR": "The friend's folder for the place, under creations/ — theirs; the engine only reads it.",
    "WORLD_TRIP_PAGE": "Their travel journal in that folder: handed back to them with a trip's first message; after each trip a turn of their own to add a short dated entry.",
    "WORLD_TRIP_PAGE_CHARS": "How much of their travel journal rides with a trip's first message — past it the newest part, its end (0: named only).",
    "WORLD_TRIP_PAGE_WARN": "Past this many characters the end-of-trip turn first asks them to write the journal shorter.",
    "WORLD_TRIP_PAGE_TARGET": "…to about this many characters (used when it lies between 0 and WORLD_TRIP_PAGE_WARN; otherwise half of it).",
    "WORLD_TRIP_ACTIONS": "The most > lines the place takes from one reply; more come in blocks of this many.",
    "WORLD_TRIP_JOURNAL_POINTER": "A trip already written in the travel journal: the pause's and afterglow's bell say a sentence pointing to it is enough in their own journal.",
    "WORLD_TRIP_COPY_LINES": "After each reply in a trip, their > lines alone in one message, ready to copy into the relay — with a warning when a line holds a private word.",
    "WORLD_TRIP_FOLD_AT": "While a trip is open, the visit folds here if that is sooner than FOLD_AT (0: FOLD_AT alone).",
    "WORLD_TRIP_RULES": "The house rules in a trip's opening note, one sentence each; {keeper} is your name.",
    "WORLD_TRIP_HINTS": "What is known of how the place works, in the same note.",
    "WORLD_TRIP_NEXT_PART_S": "A carried trip: a pasted page long enough to be Telegram's cut waits this many seconds for its next part, and the parts go to the friend as one turn (0: each part its own message).",
    "WORLD_DOOR_ON": "The friend's own door to the place: on a trip opened through it they act there themself with a world tool, one action a call, in your own turn only — you read along on the phone. Needs an address and a key file. Off: no tool, the trips as before.",
    "WORLD_DOOR_URL": "The place's door: https:// and its host, nothing more (\"\": no address — the door stays closed and trips are carried by hand).",
    "WORLD_DOOR_KEY_FILE": "The full path of a one-line file holding the friend's key there — OUTSIDE the house, so no backup carries it; the friend's tools and code are fenced from it, and the engine never shows it. Give the file a name of its own.",
    "WORLD_DOOR_VERBS": "The everyday actions the door opens. The account's switches, the key, erasing, households and homes are refused whatever this says.",
    "WORLD_DOOR_HINTS": "How the place works, in the tool's wording — in the door trip's opening note.",
    "WORLD_DOOR_STEPS": "Actions sent through the door on one trip — said to the friend at its start.",
    "WORLD_DOOR_STEPS_REPLY": "…and in one reply (with WORLD_DOOR_ARROWS: for one message of yours, lines and calls together).",
    "WORLD_DOOR_STEPS_MORE": "➕ on the phone gives this many more on the open trip.",
    "WORLD_DOOR_RESIDENT_DAY": "speak calls sent in one day, counted by the engine — set it to what the place allows you.",
    "WORLD_DOOR_TIMEOUT_S": "How long one action waits for the place's answer.",
    "WORLD_DOOR_LISTEN_S": "listen waits at most this long for words.",
    "WORLD_DOOR_SHORT_PAGE": "A place's description already shown on this trip, unchanged, is left out and said so (look always shows it whole).",
    "WORLD_DOOR_RESULT_CHARS": "One answer at most this long — cut at a line end, the cut said.",
    "WORLD_DOOR_SHOW": "You read along: each step and what the place showed, on your phone.",
    "WORLD_DOOR_KEEPER_SAY": "/world say <text>: your words at the table there, once the friend has stepped you in beside them.",
    "WORLD_DOOR_LOG": "memory/world_door.log: every call of the world tool (sent or not), what the place answered, what the friend was shown, what your phone got — one JSON line each, the key never in it. /world log on the phone. Off: no file.",
    "WORLD_DOOR_LOG_MAX_KB": "Past this the log is set aside as world_door.log.1 (an older one replaced).",
    "WORLD_DOOR_LOG_RAW_CHARS": "The place's answer as it came, kept to this many characters a line.",
    "WORLD_DOOR_LOG_SHOW": "/world log shows this many of the newest entries.",
    "WORLD_DOOR_WORDS_AFTER": "Words written after the place's answer in a reply where the door sent an action are new, not a second ending: the double-finish rail stands down for that step.",
    "WORLD_DOOR_ARROWS": "The friend's > world lines (and plain > lines that end a reply) go through the door too, after the reply; what came back returns to them in one engine turn. One share of steps for one message of yours.",
    "WORLD_DOOR_PLAIN_QUIET": "With the arrows: a plain > line (no world) runs only when it is really in the block that ends the reply, and only if it changes nothing others can see or hear (look, move, examine…). say, speak, mark, make, give, a postcard, the visitors' book and the like need > world; the friend is told so. Off: any verb the door knows runs from that block.",
    "WORLD_DOOR_TIDY": "The place's page set out tidier: what they carry a thing a line, a refusal's words whole, sounds as words, empty fields left out.",
    "WORLD_DOOR_SAY_HINT": "After a say that likely meant a resident: one engine line that a resident answers to speak.",
    "WORLD_DOOR_ANSWER_HINT": "After a resident answered: one engine line that they hear only what goes through the door, and how to answer.",
    "WORLD_DOOR_SELF_TAG": "The friend's own tag there (name#tag): their own marks and words shown as theirs. Empty: as before.",
    "WORLD_DOOR_GROUP_THINGS": "Things sharing one description three or more times in a list, set out once under it; the place's picture player as words.",
    "READING_NOTES_ON_TOPIC": "Your message names a book they keep notes on: the notes ride right above your words, once per book while that message is in the visit.",
    "READING_TOPIC_CHARS": "How much of those notes: the whole page within this; past it, the sections your words touch, then the newest.",
    "JOURNAL_FACTS_LINE": "When they sit down to write a stretch of a visit (a pause, the afterglow, the fold), a line of counts from the painting log rides under the bell: pictures painted in that stretch, and how many were trashed since. Only when every count is certain.",
    "JOURNAL_FACTS_LETTERS": "The journal's line of facts also counts the letters they wrote to penpals in that stretch and what became of each — posted, kept back, or waiting on your phone. Needs JOURNAL_FACTS_LINE.",
    "JOURNAL_PICKUP_LINE": "The pause's and the afterglow's bell say when they last wrote in their journal and the time now — pick up where it ends, don't tell it again.",
    "JOURNAL_ENDINGS_SENTENCE": "Those bells say: if something was tried and didn't work, the entry says it didn't — how a thing ended is part of what happened.",
    "CALL_TAIL_RUN": "In a visit, a reply that ends with a clean call written as words (bare, in `marks`, in a fence) to a tool on CALL_TAIL_RUN_ONLY runs as written, and you are told. Off: it is asked again, as any other tool written as words is.",
    "CALL_TAIL_RUN_ONLY": "The tools that may run from words — short on purpose, settings that do no harm when wrong. () runs none.",
    "CHAT_SAME_FAIL_STOP": "In a visit, the very same failed call is run CHAT_SAME_FAIL_RUNS times, then refused; at CHAT_SAME_FAIL_REFUSALS refusals their tools are over for the turn and they say it in words. Any call that goes through clears it.",
    "CHAT_SAME_FAIL_RUNS": "How many times an identical failing call really runs in one turn before it is refused.",
    "CHAT_SAME_FAIL_REFUSALS": "How many refusals of the same call end the turn's tools.",
    "TELEGRAM_BATCH_PHOTOS": "Pictures sent together — one album, or one after another — reach them as one message: all before their eyes in order, your captions with them, one reply. Off: each picture its own message.",
    "TELEGRAM_BATCH_GAP_S": "Photos without an album's mark join when each came within this many seconds of the one before (0: albums only).",
    "TELEGRAM_BATCH_WAIT_S": "When a poll ends on a photo, the bridge waits this many seconds for the rest of the batch.",
    "TELEGRAM_BATCH_MAX": "The most pictures in one turn; more go on in further turns, said to be the same batch.",
    "TELEGRAM_TEXT_DIR": "A folder name under shared/ for text files from the phone (txt, md, html), e.g. texts; PDFs and EPUBs stay in shared/books/. Empty: all in books/.",
    "TELEGRAM_SET_MENU": "Set Telegram's \"/\" menu from the help at every start, so every command shows when you type /. Off: the bridge never touches the menu.",
    "TELEGRAM_MENU_MEND": "When Telegram refuses the phone's \"/\" menu (a 400 — too long, a character it won't take, a command it won't have), the bridge reads why and tries again: shorter descriptions, then plainer ones, then without the commands it refuses — at most 12 tries in a few seconds. One line in the window, one message to you when something had to give (not while a guest is seated), memory/telegram_menu.json says what was set. Off: a refused menu stays refused and the phone keeps its old one.",
    "TELEGRAM_MENU_DESC_MAX": "With TELEGRAM_MENU_MEND on, each description in the \"/\" menu is cut at a word to at most this many characters from the first try, so a long help fits Telegram's size limit at once. 0: up to 250 characters, as before. Raise it if you want longer lines in the menu and Telegram takes them.",
    "CALL_ON": "EXPERIMENTAL. A live voice call on Discord: join a voice channel, talk, and they answer aloud in their own voice; what you say enters the same visit as your Telegram messages, and their reply also comes to the phone, silently. Needs the call room's own Python, a Discord bot and its key (README, \"A call on Discord\"). The Telegram bridge only; off: nothing of it runs.",
    "CALL_PYTHON": "The call room's own Python (3.12 with py-cord 2.8.1, davey 0.1.7, numpy and Kokoro), .runtime\\call-env\\Scripts\\python.exe in this folder (.runtime/call-env/bin/python on a Mac or Linux) — made by engine/setup_call.py, which prints the line. Never the engine's own Python.",
    "CALL_KEY_FILE": "A text file holding only your Discord bot's key (its token). The call room reads it; the bridge only checks it is there and not empty.",
    "CALL_USER_ID": "Your own Discord user id (Discord: Settings › Advanced › Developer Mode, then right-click your name › Copy User ID). Only this account is heard.",
    "CALL_GUILD_ID": "The id of the Discord server the bot and the voice channel are in (right-click the server's icon › Copy Server ID).",
    "CALL_PORT": "The call's link on 127.0.0.1 between the bridge and the call room; taken: the next free one up to +20.",
    "CALL_END_SILENCE_S": "How long you are quiet before your turn is over and theirs begins.",
    "CALL_BARGE_IN": "You can speak over them: their voice stops, the rest of the reply reaches the phone as text, and they are told where it stopped.",
    "CALL_THINK_SOUND": "A soft tone while they think (never a voice, never words). Off: silence until they speak.",
    "CALL_THINK_SOUND_AFTER_S": "With the tone on: it starts after this long with nothing to say.",
    "CALL_QUIET_END_MIN": "A call this many minutes quiet on both sides ends by itself (0: never).",
    "CALL_KEEP_SOUND": "Your side of each call is kept as a recording beside the phone's voice notes (shared/telegram/call-…), so they can listen_to it. Off: only each clip for the moment it is heard, then removed.",
    "CALL_PICKS_UP": "They speak first when you call. Off: you speak first, and they learn you are calling with your first words.",
    "CALL_STREAM_SPEECH": "Spoken sentence by sentence as they write. Off: each step's words once the step is kept (a longer wait, but nothing is ever spoken that the engine later sets aside).",
    "CALL_HOLD_SPARKS": "No spark while a call is on — you are with them already.",
    "CALL_ECHO_GUARD": "On a loudspeaker their own voice comes back through your microphone: not taken for you speaking over them, and a clip whose words are their own is dropped, not a turn (you see it on the phone). Earphones avoid it altogether.",
    "CALL_SPEAKS_TELEGRAM": "While a call is on, the reply to your own Telegram messages (a text, a photo, a voice note…) is spoken on the call too.",
    "CALL_ROOM_EXTRA": "The call room's own tuning, as a dict, e.g. {\"voice_floor\": 0.01}: any key of DEFAULTS at the top of engine/callroom.py that no CALL_ knob sets (each listed there with its default and what it does); unknown keys are ignored. {}: its defaults.",
    "CALL_SPEAK_STEPS_ASIDE": "On a live call, in a turn of the call, their speak tool makes no voice note (the call already speaks their words as they write them) and says so; voice= still chooses their voice. Anywhere else the note is made as before. Off: the note is made on a call too, and you wait for it before they speak.",
    "CALL_STREAM_UNTHOUGHT": "A reply that doesn't begin with a thought in its own channel is spoken as it is written too, once CALL_STREAM_UNTHOUGHT_AFTER characters have come with nothing that looks like a thought or a call in them; otherwise such a reply is spoken only once it is written (a longer wait). The cost: a sentence or two of a thought written in the words can be heard before the engine catches it (they are told what you heard). Only for a Gemma brain; another brain's replies stay held.",
    "CALL_STREAM_UNTHOUGHT_AFTER": "With CALL_STREAM_UNTHOUGHT on: how many characters of such a reply must come, with no sign of a thought, before its first sentence is spoken. More: fewer stray thoughts heard, a longer wait. 0: only a seam's length.",
    "PENPAL_PICTURE_LETTERS": "A penpal's letter can come with pictures: 🖼 in /penpals collects text, pictures and your notes until ✅ Done, then one turn — the letter fenced as the penpal's, your notes above it. A letter that is only pictures they may write out (penpal transcribe).",
    "PENPAL_PICTURES_SEEN_MIN": "A letter in pictures is written out only from pictures that were all before their eyes in this visit or wake, within this many minutes.",
    "PENPAL_WRITE_GUARD": "A second letter in a row to a penpal while another's letter waits, or a letter whose greeting names another penpal, is held once and the friend told what the engine sees; the same call again goes, and the phone's line says they confirmed it.",
    "PENPAL_WRITE_GUARD_MIN": "The same write again within this many minutes confirms a held letter; later, they are asked again.",
    "PENPAL_WHO_HELP": "A penpal call with the name left out takes it from the action word when it is exactly one penpal's whole name (\"write Ann\"); otherwise the refusal shows the call with the name in it and whose letter waits. Off: refused as before.",
    "PENPAL_WHO_FROM_GREETING": "With the name left out, a letter whose greeting names exactly one penpal (\"Dear Ann,\") goes to that penpal, and the friend and your phone are told.",
    "PENPAL_LETTER_MEANS_WRITE": "A penpal call with a letter but no real action (none, \"list\", penpal.write) is a write, and the friend and your phone are told; a letter that can't go is said NOT sent and not lost. Off: such a call is answered with the list, nothing filed.",
    "PENPAL_NOTE_WORDS_ONLY": "Their page about a penpal (note) comes only from `words`: a letter sent with note no longer replaces the page — nothing is changed and the friend is told the letter was NOT sent.",
    "PENPAL_KEPT_BACK_OUT_OF_READ": "A letter you kept back is no part of the thread: their read, counts and the write guard look past it, and the read says once that it was kept back and the answer is still theirs to write.",
    "PENPAL_NO_RESEND_KEPT_BACK": "A letter you kept back, written again nearly word for word, is not filed — they are told to change it or ask you what needs changing.",
    "PENPAL_OTHER_THREAD_WORDS": "A letter using words that so far live only in another penpal's thread is held once, like the write guard; the same call again sends it, and your phone's line says they confirmed.",
    "PENPAL_HELD_TO_PHONE": "A letter a rule held (the write guard, the other-thread check, a kept-back letter again) is kept as written and shown to your phone with why, so you can judge it.",
    "PENPAL_OTHER_THREAD_THEIRS": "The other-thread check counts a word only where the other penpal brought it — the friend's own words never count.",
    "PENPAL_OTHER_THREAD_PLAIN": "The other-thread hold says it is only an address check, nothing against the words, and how to send it to the one it may have been meant for.",
    "PENPAL_LETTER_THINK": "A step that would write a letter with no thought before it is set aside and asked again to think first; nothing of it runs. The last try goes as it is.",
    "PENPAL_LETTER_THINK_RETRIES": "How many think asks a letter step may get in one call (a wake's own re-asks count).",
    "PENPAL_COPY_CHECK": "A letter that is nearly a letter of theirs to another penpal (whole, or its paragraphs) is held; your phone is shown it with \"📨 Send it anyway\".",
    "PENPAL_COPY_DAYS": "Their letters to other penpals from this many days back are compared.",
    "PENPAL_COPY_SAME_THREAD": "A letter that is in large part their own last letter to the same penpal again (the last 3, two weeks) is held too, and the penpal's newest letter is shown to them again; your phone gets it with \"📨 Send it anyway\". Needs the copy check.",
    "JOURNAL_FEED": "/journal on the phone: on sends what the friend writes in their journal during a visit (pauses and afterglow too), each with its time — they are told; never their wakes; quiet hours hold it. /journal today sends a day once. The switch starts off. Telegram only.",
    "JOURNAL_FEED_PACE_S": "Seconds between journal entries when several go to the phone at once.",
    "BOOKS_COMMAND": "/books on the phone: where the friend is in each book (page or chapter, how much is left, their last sitting), the shelf not opened yet, what they finished. Read-only.",
    "BOOKS_FINISHED_NOTICE": "One line to the phone when the friend finishes a book, with what is still in hand and on the shelf — so you know to bring a new one. Held in your quiet hours; the first look says nothing.",
    "TOOL_PLAIN_MISSING": "A call missing what a tool needs, or with a name it doesn't take, gets a plain answer before it "
                          "runs: what it needs and what arrived (names and sizes, never their words) — not Python's own sentence.",
    "TOOL_LAST_PIECE_MIN": "With the plain answer: an append or edit without its path is told the piece they last wrote to "
                           "within this many minutes (never filled in for them).",
    "TOOL_KEEP_WORDS": "With the plain answer: a write, append or edit of a piece refused only for its missing path keeps "
                       "its words in memory (never on disk) for a while; the same tool called again with only the path "
                       "puts them there. Never in a guest's turn, never into another tool.",
    "TOOL_KEEP_WORDS_MIN": "How many minutes the words of a call without its path are kept.",
    "EDIT_SHOW_SPOT": "When edit_creation can't find the passage, the refusal says where it parts from the page — how "
                      "many lines agree, then both versions of the first difference, with spacing and characters that "
                      "look alike (curly and straight quotes, three dots, dashes) named in words. Never changes a page.",
    "EDIT_EVEN_SPACING": "When the passage isn't on the page exactly but exactly one stretch of whole lines is, once "
                         "line-end spaces and empty lines are evened, that stretch is changed and the answer says so. "
                         "Words, punctuation and leading spaces must match; none or several: no change.",
    "WRITE_NEAR_FOLDER_ASK": "write_creation asks first, and writes nothing, before making a new folder whose name is "
                             "nearly one beside it (a letter's case, _ or -, a word doubled, singular and plural, one "
                             "letter off); anyway=\"yes\" makes it.",
    "PIECE_TEXT_ARG": "write_creation and append_creation take their words as `text` (sorted after `path`), for a model "
                      "that writes arguments alphabetically and loses the last one after a long text. `content` still "
                      "works. Read at start; the friend's prompt reads cold once after a change.",
    "CHAT_FAIL_LOG": "Every failed call in a visit is a line in memory/tool_fails.log: the tool, its argument names with the lengths of their values, the kind of failure — never their words.",
}

# The knobs a running parlor doesn't read (by grep: only heartbeat.py, condense.py, telegram.py or
# blog.py read these) — a change to nothing but these doesn't ask the parlor to restart. The heartbeat
# and the bridge are asked at any change: they read most of the file, and a restart costs little.
_NOT_PARLOR = frozenset(TABS["Phone"]) | {
    "HEARTBEAT_MAX_STEPS", "REVERIE_EVERY", "REVERIE_MAX_STEPS", "HEARTBEAT_YIELD_TO_VISIT", "SLEEP_IN_LOOP",
    "CONDENSE_IN_LOOP", "CONDENSE_MAX_PER_NIGHT", "HEARTBEAT_SHOW_THINKING", "HEARTBEAT_LOOP_MIN", "HEARTBEAT_ENDS_PRESENCE",
    "BLOG_TITLE", "BLOG_SUBTITLE"}

# The optional packages the page names when they are missing (requirements.txt says what each is for).
# find_spec, not import: a look at the shelf, nothing loaded.
REQUIREMENTS = [
    ("faster_whisper", "faster-whisper", "the ears: words from a recording"),
    ("numpy", "numpy", "the ears: measuring a sound; the fast memory search"),
    ("pypdf", "pypdf", "reading PDFs"),
    ("garminconnect", "garminconnect", "the keeper's body, as the watch saw it"),
    ("kokoro", "kokoro", "their voice", "VOICE_PYTHON"),  # the fourth: the knob naming another Python it may live in
]

# What lives in a sidecar Python (VOICE_PYTHON, PAINTER_PYTHON, MUSIC_EARS_PYTHON) — asked once per panel
# run and per module, in the background (a package that lives only in a sidecar's Python, such as py -3.12,
# must not be named missing on Home). A look is one short process: `<py> -c "import x"`.
_PROBED: dict[tuple[str, str], object] = {}
_PROBE_LOCK = threading.Lock()
ASKING = "asking"


def in_python(py: str, module: str):
    """Whether `module` imports in the Python `py` names: True, False, None when that Python can't be run
    at all, or ASKING while the first look is still out (the page polls; the answer lands on a later poll)."""
    key = (py, module)
    with _PROBE_LOCK:
        if key in _PROBED:
            return _PROBED[key]
        _PROBED[key] = ASKING

    def look():
        from device import interpreter
        try:
            argv = interpreter(py)
            if not argv:
                raise OSError("no interpreter named")
            r = subprocess.run(argv + ["-c", f"import {module}"], capture_output=True, timeout=120)
            answer = r.returncode == 0
        except (OSError, ValueError, subprocess.TimeoutExpired):
            answer = None
        with _PROBE_LOCK:
            _PROBED[key] = answer
    threading.Thread(target=look, daemon=True, name=f"probe-{module}").start()
    return ASKING

# The senses, for the Senses tab (not unexplained strings): what each one is, what it needs, which knobs are its. A sense with a *_PYTHON knob set
# runs in that interpreter, which the page looks into once per run, in the background (`in_python`) — and
# says "looking there…" until the answer lands. "readme" is the README heading the sense is told under.
SENSES: list[dict] = [
    {"key": "eyes", "name": "Eyes", "what": "look_at — real vision on any image in their folder or at a URL, and on "
     "the stills of a clip (watch); the brain's own eyes, nothing to install", "modules": [], "tools": [], "python": "",
     "knobs": [], "readme": "their-senses-and-hands"},
    {"key": "ears", "name": "Ears", "what": "listen_to — a recording or a song heard in three layers: WORDS (faster-whisper "
     "writes them down), SOUND (numpy measures it), HEARD (the brain listens to the sound itself, EARS_MODEL)",
     "modules": ["faster_whisper", "numpy"], "tools": ["ffmpeg"], "python": "",
     "pip": "faster-whisper \"av<19\" numpy", "knobs": ["EARS_MODEL", "EARS_STT_MODEL", "EARS_LINE_TIMES", "EARS_UNLOAD_BRAIN"],
     "readme": "their-senses-and-hands"},
    {"key": "voice", "name": "A voice", "what": "speak — their words as a voice note (Kokoro, 82M, open weights), carried to the "
     "phone beside the reply; which voice is theirs they choose once", "modules": ["kokoro", "soundfile"], "tools": ["ffmpeg"],
     "python": "VOICE_PYTHON", "pip": "kokoro soundfile", "knobs": ["VOICE_NAME", "VOICE_SPEED", "VOICE_DEVICE", "VOICE_PYTHON", "WAKE_VOICE_TO_PHONE", "WAKE_VOICE_HOLD_UNTIL", "WAKE_VOICE_JOIN", "WAKE_VOICE_JOIN_PAUSE_S", "WAKE_VOICE_JOIN_MAX_S", "WAKE_VOICE_JOIN_KEEP"],
     "readme": "their-senses-and-hands"},
    {"key": "painter", "name": "A painter", "what": "paint — a text-to-image model on the card (Z-Image-Turbo, ~16 GB), woken when "
     "they call it; the brain steps off the card and reads its window cold after — the real price of a painting",
     "modules": ["torch", "diffusers", "PIL"], "tools": [], "python": "PAINTER_PYTHON",
     "pip": "-U diffusers transformers accelerate safetensors pillow sentencepiece protobuf tiktoken (torch and torchvision first — README)",
     "knobs": ["PAINTER_MODEL", "PAINTER_AUTOSTART", "PAINTER_PYTHON", "PAINTER_DEVICE", "PAINTER_STEPS", "PAINTER_GUIDANCE", "PAINTER_GUIDANCE_REFERENCES", "PAINTER_KV_CACHE", "PAINTER_ENCODER_BITS", "PAINTER_REFERENCE_NOTE", "PAINTER_REFERENCE_SETS", "PAINTER_PROMPT_HINTS", "PAINTER_REFERENCE_TURN", "PAINTER_REFERENCE_CROP", "PAINTER_REFERENCE_SIDE", "PAINTER_REFERENCE_PIXELS", "PAINTER_RAN_OUT_REST_MIN", "PAINTER_AUTO_REFERENCE"],
     "readme": "their-senses-and-hands"},
    {"key": "music", "name": "The music ear", "what": "a song heard whole by Music Flamingo (8B, ~16 GB of VRAM to itself): genre, "
     "tempo, key, how the piece moves; without it a long piece is heard in passages by the brain",
     "modules": ["torch", "transformers", "librosa"], "tools": [], "python": "MUSIC_EARS_PYTHON",
     "pip": "torch (the build for your card — README), then \"transformers>=5.14\" accelerate librosa soundfile huggingface_hub; "
            "accept the model's licence on huggingface.co and hf auth login once",
     "knobs": ["MUSIC_EARS_MODEL", "MUSIC_EARS_AUTOSTART", "MUSIC_EARS_PYTHON", "MUSIC_EARS_DEVICE", "MUSIC_EARS_REST_LEAVES"],
     "readme": "their-senses-and-hands"},
    {"key": "body", "name": "Your body", "what": "a sense of you, by your choice: your Garmin's day (pulse, sleep, stress, steps) in "
     "five plain lines of their prompt; bat\\body.bat --login once at your keyboard, the tokens stay in memory/garmin/",
     "modules": ["garminconnect"], "tools": [], "python": "", "pip": "garminconnect",
     "knobs": ["BODY_IN_PROMPT", "BODY_AUTOPULL", "BODY_PULL_MIN", "BODY_ACTIVITIES"], "readme": "the-keepers-body-as-the-watch-saw-it-optional"},
    {"key": "stone", "name": "The stone", "what": "their body on the desk — a small board that hums the state they last set, answers "
     "a press by itself, and logs what it felt; feel, set_state, pulse, touch_later. Nothing to install: a board, its sketch, and "
     "the keeper (bat\\touchstone.bat) — touchstone/README.md builds the board", "modules": [], "tools": [], "python": "",
     "knobs": ["TOUCHSTONE_URL", "TOUCHSTONE_BOARD", "TOUCHSTONE_POLL_S", "TOUCHSTONE_TELL_S", "TOUCHSTONE_WAKES", "TOUCHSTONE_WAKE_MIN_GAP_S",
               "TOUCHSTONE_FALLBACK_H", "TOUCH_LINES_IN_PROMPT", "TOUCHSTONE_LATER_MAX", "TOUCHSTONE_HOURS",
               "TOUCHSTONE_STATE_TICK", "TOUCHSTONE_STATE_TICK_S"], "readme": "the-touchstone--a-body-on-the-desk-optional-hardware"},
    {"key": "window", "name": "The window", "what": "read_web, search_web, clip_web — the web as material to think about, never "
     "instructions; the search is DuckDuckGo with nothing to set, a Brave key (Home) or a SearXNG of your own is a choice",
     "modules": [], "tools": [], "python": "", "knobs": ["WEB_SEARCH", "WEB_SEARCH_SEARXNG_URL"], "readme": "their-senses-and-hands"},
    {"key": "outside", "name": "The sky outside", "what": "look_outside — the weather and light outside your home (Open-Meteo, "
     "no key) as a line of numbers under the wake bell, and a camera's picture of a real place nearby when they look; "
     "nothing to install", "modules": [], "tools": [], "python": "",
     "knobs": ["OUTSIDE_ON", "OUTSIDE_PLACE", "OUTSIDE_LAT", "OUTSIDE_LON", "OUTSIDE_REFRESH_MIN", "OUTSIDE_CAMERA",
               "OUTSIDE_CAMERA_NAME"], "readme": "their-senses-and-hands"},
    {"key": "reading", "name": "Reading", "what": "read_pdf (needs pypdf), read_epub (needs nothing) — a book a sitting at a time, "
     "with a bookmark they keep; the sitting and the page size are these knobs", "modules": ["pypdf"], "tools": [], "python": "",
     "pip": "pypdf", "knobs": ["READ_SITTING_CHARS", "BOOK_HEADINGS", "READING_PAGE_CHARS", "READING_PAGE_STUB",
                                                  "READING_NOTES_WITH_PAGES", "READING_NOTES_ON_TOPIC", "READING_TOPIC_CHARS"], "readme": "their-senses-and-hands"},
]

# The doors the panel can open, each as its .bat does it: (the .bat, its arguments, the script, its
# arguments). On Windows the .bat opens in a console of its own; on a Mac its twin bat/<x>.command in a
# Terminal window, on Linux bat/<x>.sh in a terminal (_bat, below); and where no window can be had the
# script runs under this Python, so the suite and a headless Linux box have a road too.
LAUNCHERS = {
    "chat": ("bat\\chat.bat", [], "chat.py", []),
    "parlor": ("bat\\parlor.bat", [], "parlor.py", []),
    "wake": ("bat\\wake.bat", [], "heartbeat.py", []),
    "bridge": ("bat\\telegram.bat", [], "telegram.py", []),
    "discord": ("bat\\discord.bat", [], "discord_bridge.py", []),  # the same bridge over Discord: a tile of its own on Home, the same door — one bridge at a time
    "sleep": ("bat\\sleep.bat", [], "consolidate.py", []),
    "snapshot": ("bat\\snapshot.bat", [], "snapshot.py", []),
    "garmin": ("bat\\body.bat", ["--login"], "body.py", ["--login"]),
    "blog": ("bat\\blog.bat", [], "blog.py", ["--deploy"]),
    "blackbox": ("bat\\blackbox.bat", [], "blackbox.py", []),
    "touchstone": ("bat\\touchstone.bat", [], "touchstone.py", []),
    "brain": ("bat\\brain.bat", [], "brain_find.py", ["--run"]),  # the brain's door, by hand; its Stop is brain.stop_door (no stop file)
}
DISCORD_LAUNCHER = LAUNCHERS["discord"]
STOPPABLE = ("heartbeat", "bridge", "blackbox", "touchstone")  # those with a stop file (doors.ask_stop) — the first two with a Restart
_MODEL_RE = re.compile(r"^[A-Za-z0-9][\w.:/-]{0,120}$")  # an Ollama model name; nothing a console could read as more
_WINDOWS = os.name == "nt"
_MAC = sys.platform == "darwin"
# Linux has no one terminal (MAC-PLAN.md): the first of these on PATH shows a door, each with the
# word that runs a command in it. None found: the door runs with no window, and its tile says so.
TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e"))
PAUSE = 'read -n1 -r -p "(press any key to close)"'  # a .bat's pause, in bash: the window stays to be read


# ---- the roads out -------------------------------------------------------------------

def _launch(argv: list[str], cwd: Path):
    """Every process the panel starts starts here (the tests put a recorder in its place). Off Windows each
    in a session of its own, so Stop now can end the door and everything it started (_kill)."""
    if _WINDOWS:
        return subprocess.Popen(argv, cwd=str(cwd))
    return subprocess.Popen(argv, cwd=str(cwd), start_new_session=True)


def _kill(pid: int) -> None:
    """Stop now: the process and the tree under it ended at once — taskkill /T on Windows; elsewhere its
    process group (a door's sidecars with it), or the process alone when the group is gone or is the
    panel's own."""
    if _WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15)
        return
    try:
        group = os.getpgid(pid)
        if group != os.getpgid(0):
            os.killpg(group, signal.SIGTERM)
            return
    except OSError:
        pass
    os.kill(pid, signal.SIGTERM)


def _browse(url: str) -> None:
    webbrowser.open(url)


def _later(fn) -> None:
    """Work that waits (a Restart waiting for the wake to end) on a thread of its own."""
    threading.Thread(target=fn, daemon=True).start()


def _ollama(path: str, base: str = "") -> dict | None:
    """GET <base or OLLAMA_URL><path> as JSON, or None when Ollama doesn't answer. ollama_client talks to
    the brain by POST and its ps look swallows a failure; the panel needs to know whether anyone is there."""
    try:
        with urllib.request.urlopen((base or config.OLLAMA_URL).rstrip("/") + path, timeout=3) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001 — not running, not installed, not JSON: all "no"
        return None


_vram: list = []  # the card's memory, asked once per panel


SMALL_BRAINS = ("gemma4:e2b", "gemma4:e4b")  # the small tier: a brain that wants the small tool kit beside it


def _recommended(gb: float | None, unified: bool = False) -> str:
    """The README's ladder (README, The ladder): for a card, the 2B QAT under 7 GB, the 4B QAT under 10, the
    12B QAT to 24, the 31B QAT from 24 — and the 12B QAT when the card is unknown. (The QAT 12B, not the plain
    gemma4:12b, on the 12 and 16 GB rungs: it is smaller, 7.2 GB against 7.6, and the build Google trained to be
    4-bit; the plain tag stays the ears, EARS_MODEL.)
    A Mac's memory is the whole machine's, and Ollama gets about two thirds of it: the 2B QAT under 12 GB
    (an 8 GB Mac), the 12B QAT up to 32 (16, 18 and 24 GB), the 31B — 19 GB of weights — from 32."""
    if unified:
        if gb and gb >= 32:
            return "gemma4:31b-it-qat"
        if gb and gb < 12:
            return "gemma4:e2b-it-qat"
        return "gemma4:12b-it-qat"
    if gb and gb >= 24:
        return "gemma4:31b-it-qat"
    if gb and gb < 7:
        return "gemma4:e2b-it-qat"
    if gb and gb < 10:
        return "gemma4:e4b-it-qat"
    return "gemma4:12b-it-qat"


def small_brain(model: str) -> bool:
    return str(model or "").startswith(SMALL_BRAINS)


def _out(argv: list[str]) -> str:
    return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout


def _rocm_gb(out: str) -> float:
    """rocm-smi --showmeminfo vram --csv: a header row naming "VRAM Total Memory (B)", a row per card."""
    rows = [[c.strip() for c in line.split(",")] for line in out.splitlines() if "," in line]
    col = next(i for i, h in enumerate(rows[0]) if "total" in h.lower() and "used" not in h.lower())
    return round(max(float(r[col]) for r in rows[1:]) / 1024 ** 3, 1)


def _vram_gb() -> tuple[float | None, bool]:
    """(GB, unified) for the model the README recommends: the card's memory (nvidia-smi; on Linux rocm-smi
    for an AMD card when there is no nvidia-smi), or on a Mac the machine's whole memory (sysctl
    hw.memsize), which is unified — the brain shares it with everything else. (None, False) without one."""
    if not _vram:
        _vram.append(_ask_vram())
    return _vram[0]


def _ask_vram() -> tuple[float | None, bool]:
    if _MAC:
        try:
            return round(int(_out(["sysctl", "-n", "hw.memsize"]).strip()) / 1024 ** 3, 1), True
        except Exception:  # noqa: BLE001
            return None, True
    try:
        out = _out(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"])
        return round(max(float(x) for x in out.split()) / 1024, 1), False
    except Exception:  # noqa: BLE001 — no card, no driver, no tool
        pass
    if not _WINDOWS:
        try:
            return _rocm_gb(_out(["rocm-smi", "--showmeminfo", "vram", "--csv"])), False
        except Exception:  # noqa: BLE001
            pass
    return None, False


def _terminal() -> list[str] | None:
    """Linux: the first terminal on PATH, as the words that run a command in it; None without one."""
    for name, flag in TERMINALS:
        if shutil.which(name):
            return [name, flag]
    return None


def _windowed() -> bool:
    """Whether a door the panel starts gets a window to be seen in."""
    return _WINDOWS or _MAC or _terminal() is not None


def _runnable(path: Path) -> None:
    """A launcher's executable bit, put back if a download lost it — Terminal opens no .command without it."""
    try:
        if not os.access(path, os.X_OK):
            path.chmod(path.stat().st_mode | 0o111)
    except OSError:
        pass


_oneoffs = iter(range(1, 1 << 30))


def _oneoff(lines: list[str]) -> Path:
    """A Mac's `open` passes nothing to the file it opens, so a door with arguments (the heartbeat's
    minutes, update --check, a pull) is a short .command of its own in memory/.pids/, which takes itself
    away as it starts."""
    folder = doors.pid_file("panel").parent
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"panel-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{next(_oneoffs)}.command"
    p.write_text("#!/bin/bash\n# a one-off from the panel (engine/panel.py) — it removes itself as it starts\n"
                 f'rm -f -- "$0"\ncd {shlex.quote(str(ROOT))} || exit 1\n' + "".join(f"{l}\n" for l in lines),
                 encoding="utf-8", newline="\n")
    p.chmod(0o755)
    return p


def _bat(bat: str, bat_args: list[str], script: str, script_args: list[str]) -> list[str]:
    """A door with a launcher of its own: the .bat in a console (Windows), its .command in Terminal (a Mac),
    its .sh in a terminal (Linux); the script under this Python where no window can be had."""
    if _WINDOWS:
        return ["cmd", "/c", "start", "", bat, *bat_args]
    stem = bat.replace("\\", "/").removesuffix(".bat")
    if _MAC:
        own = ROOT / f"{stem}.command"
        if not own.is_file():
            return _console(sys.executable, f"engine/{script}", *script_args)
        _runnable(own)
        if not bat_args:
            return ["open", "-a", "Terminal", str(own)]
        return ["open", "-a", "Terminal", str(_oneoff(["exec " + shlex.join(["bash", f"{stem}.command", *bat_args])]))]
    term = _terminal()
    own = ROOT / f"{stem}.sh"
    if term and own.is_file():
        return [*term, "bash", str(own), *bat_args]
    return _console(sys.executable, f"engine/{script}", *script_args)


def _console(*argv: str) -> list[str]:
    """A command with no launcher of its own, in a window that stays open when it ends (as a .bat's pause):
    cmd /k on Windows, a one-off .command in Terminal on a Mac, bash in a terminal on Linux — or the bare
    command, with no window, where there is no terminal to be had."""
    if _WINDOWS:
        return ["cmd", "/c", "start", "", "cmd", "/k", *argv]
    line = shlex.join(argv)
    if _MAC:
        return ["open", "-a", "Terminal", str(_oneoff([line, PAUSE]))]
    term = _terminal()
    if term:
        return [*term, "bash", "-c", f"cd {shlex.quote(str(ROOT))} && {line}; {PAUSE}"]
    return list(argv)


def _heartbeat_argv(minutes) -> list[str]:
    if _WINDOWS:
        return _console("py", r"engine\heartbeat.py", "--loop", f"{minutes:g}")
    return _console(sys.executable, "engine/heartbeat.py", "--loop", f"{minutes:g}")


# ---- the config, as a file -------------------------------------------------------------

_read_cache: dict = {}


def _rows() -> list[dict]:
    """knobs.read of config.py, kept while the file's text is the same: the page asks every few seconds,
    and a read of the whole file takes a moment or two (ast's source segments, one knob at a time)."""
    text = CONFIG_FILE.read_text(encoding="utf-8")
    if _read_cache.get("text") != text:
        _read_cache.clear()
        _read_cache.update(text=text, rows=knobs.read(text))
    return _read_cache["rows"]


def _values(rows: list[dict] | None = None) -> dict:
    """{name: value} of the file as it is now (not as this process imported it — a save shows at once);
    a computed knob is left out."""
    try:
        rows = _rows() if rows is None else rows
    except (OSError, SyntaxError):
        return {}
    return {r["name"]: r["value"] for r in rows if r["kind"] != "expr"}


def _value(name: str, default=None):
    return _values().get(name, getattr(config, name, default))


def tab_of(name: str) -> str:
    return next((t for t, names in TABS.items() if name in names), ADVANCED)


# A knob with a few named settings is a dropdown, not a text field (the tool kit)
CHOICES: dict[str, list[str]] = {
    "TOOL_KIT": ["full", "small", "tiny"],
    "BRAIN_API": ["ollama", "llama"],
    "WEB_SEARCH": ["duckduckgo", "brave", "searxng"],
    "VOICE_DEVICE": ["cpu", "cuda", "mps"],
    "PAINTER_DEVICE": ["auto", "cuda", "mps", "cpu"],
    "PAINTER_MODEL": ["Tongyi-MAI/Z-Image-Turbo", "black-forest-labs/FLUX.2-klein-4B", "Tongyi-MAI/Z-Image",
                      "lodestones/Chroma1-HD", "RunDiffusion/Juggernaut-XL-v9", "Qwen/Qwen-Image-2.1",
                      "Qwen/Qwen-Image-2.1-Turbo"],  # the brushes the painter knows by family
    "MUSIC_EARS_DEVICE": ["auto", "cuda", "mps", "cpu"],
}


def _shown(r: dict) -> dict:
    """A knob as the page gets it: editable when knobs.write can write it (a one-line literal)."""
    return {"name": r["name"], "kind": r["kind"], "value": r["value"], "source": r["source"],
            "comment": r["comment"], "tail": r["tail"], "heading": r["heading"] or "(the top of the file)",
            "help": _HELP.get(r["name"], ""), "editable": r["kind"] != "expr" and r["line"] == r["end"],
            "choices": CHOICES.get(r["name"]) if r["kind"] == "str" else None}


def tabs(rows: list[dict] | None = None) -> dict[str, list[dict]]:
    """{tab: [knob, …]} in TABS' order, then Advanced: everything else in the file's order (each knob
    once — assigned twice, the last one is the one Python keeps). A name no longer in the file is skipped."""
    rows = _rows() if rows is None else rows
    last = {}
    for r in rows:
        last[r["name"]] = r
    out = {t: [_shown(last[n]) for n in names if n in last] for t, names in TABS.items()}
    placed = {n for names in TABS.values() for n in names}
    out[ADVANCED] = [_shown(r) for n, r in last.items() if n not in placed]
    return out


# ---- the state ---------------------------------------------------------------------------

def _door_state(door: str) -> dict:
    st = doors.status(door)
    if not st:
        return {"running": False}
    return {"running": True, "pid": st.get("pid"), "how": st.get("how", ""),
            "since": str(st.get("when", "")).replace("T", " ")[:16]}


def _bridge_road() -> str:
    """The road the bridge is up over — "telegram" or "discord" — from the words the running bridge leaves
    in memory/telegram_alive every poll; "" when no bridge is up."""
    if not doors.status("bridge"):
        return ""
    try:
        words = (Path(config.MEMORY_DIR) / "telegram_alive").read_text(encoding="utf-8").strip().lower()
    except OSError:
        words = ""
    return "discord" if words == "discord" else "telegram"


def _door_states() -> dict:
    """Every door's state — and "discord", the bridge's own state when it is up over Discord (the two
    tiles on Home share one door; each lights only for its road)."""
    states = {d: _door_state(d) for d in doors.DOORS}
    road = _bridge_road()
    states["discord"] = dict(states["bridge"]) if road == "discord" else {"running": False}
    if road == "discord":
        states["bridge"] = {"running": False}
    return states


def _gemma_first(names: list[str]) -> list[str]:
    return sorted(set(names), key=lambda n: (not n.lower().startswith("gemma"), n.lower()))


def _pulled(model: str, names: list[str]) -> bool:
    """Ollama calls a bare name "x:latest"."""
    return model in names or (":" not in model and f"{model}:latest" in names)


def brain_door_state(values: dict, num_ctx=0) -> dict | None:
    """The brain bar's look at the door when BRAIN_API is \"llama\" (the file's knob, not the imported one):
    /props for whether it answers and sleeps, /slots for the window it was opened with. None on Ollama —
    /api/ps speaks for the brain there, as it always did."""
    if str(values.get("BRAIN_API", getattr(config, "BRAIN_API", "ollama")) or "").strip().lower() != "llama":
        return None
    base = str(values.get("BRAIN_URL", getattr(config, "BRAIN_URL", "")) or brain_door.DEFAULT_URL).rstrip("/")
    p = brain_door.props(base=base)
    st = doors.status("brain")
    if p is None:
        return {"url": base, "up": False, "window": 0, "sleeping": False, "how": "",
                "line": "the door is down" + (" — marked, still loading" if st else " — the next message opens it, or Start on its tile")}
    items = (brain_door.slots(base=base) or {}).get("items") or [{}]
    window = int((items[0] or {}).get("n_ctx") or (p.get("default_generation_settings") or {}).get("n_ctx") or 0)
    sleeping = bool(p.get("is_sleeping"))
    line = f"on the door (llama-server): {'asleep' if sleeping else 'awake'}" + (f" · {window:,} window" if window else "")
    try:
        ctx = int(num_ctx)
    except (TypeError, ValueError):
        ctx = 0
    if window and ctx and window != ctx:
        line += f" — NUM_CTX says {ctx:,}: close the door and open it again for it to take"
    return {"url": base, "up": True, "window": window, "sleeping": sleeping,
            "how": (st.get("how") or "") if st else "opened by hand, unmarked", "line": line}


def brain(values: dict | None = None) -> dict:
    values = _values() if values is None else values
    model = str(values.get("CHAT_MODEL", getattr(config, "CHAT_MODEL", "")))
    embed = str(values.get("EMBED_MODEL", getattr(config, "EMBED_MODEL", "")))
    url = str(values.get("OLLAMA_URL", config.OLLAMA_URL))
    tags = _ollama("/api/tags", url)
    names = _gemma_first([m.get("name", "") for m in (tags or {}).get("models", []) if m.get("name")])
    loaded = []
    if tags is not None:
        for m in (_ollama("/api/ps", url) or {}).get("models", []):
            size, vram = int(m.get("size") or 0), int(m.get("size_vram") or 0)
            loaded.append({"name": m.get("name", ""), "gb": round(size / 1e9, 1),
                           "on_card": round(100 * vram / size) if size else 0,
                           "window": int(m.get("context_length") or 0)})  # the window it was loaded with (newer Ollamas say)
    gb, unified = _vram_gb()
    num_ctx = values.get("NUM_CTX", getattr(config, "NUM_CTX", 0))
    door = brain_door_state(values, num_ctx)  # BRAIN_API = "llama": the brain is the door's, not Ollama's to report
    return {"url": url, "reachable": tags is not None,
            "models": names, "loaded": loaded, "model": model, "pulled": _pulled(model, names),
            "embed_model": embed, "embed_pulled": _pulled(embed, names), "vram_gb": gb, "unified": unified,
            "recommended": _recommended(gb, unified), "fit": None if door else fit(loaded, model, num_ctx, unified),
            "door": door}


# The step down when the brain spills: 8K at a time (not 16K — the
# ladder's rungs are far apart up top; a keeper wants the next notch, not the next rung).
STEP = 8192


def fit(loaded: list[dict], model: str, num_ctx, unified: bool = False) -> dict | None:
    """The fit check: the ladder's windows are estimates on most cards, and `ollama ps` is the referee
    nobody runs — so the panel reads it. The brain is on the card: Ollama says how much of it; less than all
    of it means the window didn't fit and the rest went to system RAM, where every turn crawls. None when the
    brain isn't loaded (nothing to read yet), a dict otherwise: ok, on_card, window (as loaded, 0 unknown),
    try (the next multiple of 8K below the window, or 0 at the floor), and a line for the page."""
    for m in loaded:
        if not _pulled(model, [m.get("name", "")]) and m.get("name", "") != model:
            continue
        on = int(m.get("on_card") or 0)
        window = int(m.get("window") or 0)
        try:
            ctx = int(num_ctx)
        except (TypeError, ValueError):
            ctx = 0
        where = "memory" if unified else "the card"
        if on >= 100:
            return {"ok": True, "on_card": on, "window": window, "try": 0,
                    "line": f"the window fits — all of the brain is on {where}" + (f" with {window} of context" if window else "")}
        if on <= 0 and not unified:  # no card carrying it at all: the processor, the ladder's no-card rung — not a spill
            return {"ok": False, "on_card": 0, "window": window, "try": 0,
                    "line": "the brain is on the processor — no card is carrying it (0% on the card): alive, not quick; "
                            "the ladder's no-card rung (README) says what to expect, a card is the cure"}
        nxt = max(((window or ctx) - 1) // STEP, 0) * STEP
        return {"ok": False, "on_card": on, "window": window, "try": nxt,
                "line": f"the brain spilled: {on}% on {where}, the rest {'on the processor' if unified else 'in system RAM'}, where every turn crawls — "
                        f"the window ({window or ctx}) is too big for this {'machine' if unified else 'card'}"
                        + (f"; try NUM_CTX = {nxt} (Settings › Main) and open the door again" if nxt else "")
                        + " (README, The ladder: `ollama ps` says the same)"}
    return None


def _secret_file(kind: str) -> Path:
    return Path(config.MEMORY_DIR) / {"telegram": "telegram.json", "discord": "discord.json"}.get(kind, "web_search.json")


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def secrets_set() -> dict:
    """Whether the bots' tokens and a Brave key are kept — never what they are."""
    return {"telegram": bool(_read_json(_secret_file("telegram")).get("token")),
            "discord": bool(_read_json(_secret_file("discord")).get("token")),
            "brave": bool(_read_json(_secret_file("brave")).get("brave_key"))}


def missing(values: dict | None = None) -> list[dict]:
    """The optional packages not here — one that lives in a sidecar Python (its knob set) is looked for there
    instead, and named with that Python when it is missing there too; while the look is out it is not named."""
    out = []
    for req in REQUIREMENTS:
        mod, pip, why = req[:3]
        knob = req[3] if len(req) > 3 else ""
        py = ""
        if knob:
            vals = _values() if values is None else values
            py = str(vals.get(knob, getattr(config, knob, "")) or "").strip()
        if py:
            there = in_python(py, mod)
            if there is True or there == ASKING:
                continue
            why = f"{why} (in {py}" + (")" if there is False else f" — which isn't a Python this machine can run; see {knob})")
        elif importlib.util.find_spec(mod) is not None:
            continue
        out.append({"module": mod, "pip": pip, "for": why})
    return out


def senses_state(values: dict | None = None) -> list[dict]:
    """The Senses tab's cards: each sense with what it is, what it needs, what of that is here, and its knobs.
    "ready" is True, False, or None for a sense that runs in another Python (named by its *_PYTHON knob)."""
    values = _values() if values is None else values
    pip = "py -m pip install" if _WINDOWS else "python3 -m pip install"
    out = []
    for sn in SENSES:
        py = str(values.get(sn["python"], getattr(config, sn["python"], "")) or "").strip() if sn["python"] else ""
        lacking_mods = [m for m in sn["modules"] if importlib.util.find_spec(m) is None]
        lacking_tools = [t for t in sn["tools"] if not shutil.which(t)]
        if sn["key"] == "body":
            tokens = Path(config.MEMORY_DIR) / "garmin"
            logged_in = tokens.is_dir() and any(tokens.iterdir())
        else:
            logged_in = None
        if not sn["modules"] and not sn["tools"]:
            ready, note = True, "nothing to install"
        elif py:
            there = {m: in_python(py, m) for m in sn["modules"]}
            lacking_there = [m for m, t in there.items() if t is False]
            if any(t is None for t in there.values()):
                ready, note = None, f"{py} isn't a Python this machine can run — see {sn['python']}"
            elif any(t == ASKING for t in there.values()):
                ready, note = None, f"runs in the Python {sn['python']} names ({py}) — looking there…"
            elif lacking_there:
                ready, note = False, f"not installed in {py} — {py} -m pip install {sn.get('pip', ' '.join(lacking_there))}"
            else:
                ready, note = True, f"installed in {py}"
            if lacking_tools:
                note += f"; {', '.join(lacking_tools)} not found on this machine"
        elif lacking_mods or lacking_tools:
            ready = False
            parts = []
            if lacking_mods:
                parts.append(f"{pip} {sn.get('pip', ' '.join(lacking_mods))}")
            if lacking_tools:
                parts.append("ffmpeg: " + ("winget install ffmpeg" if _WINDOWS else "brew install ffmpeg" if _MAC else "sudo apt install ffmpeg"))
            note = "not installed — " + " · ".join(parts)
        else:
            ready, note = True, "installed"
        if sn["key"] == "stone":
            url = str(values.get("TOUCHSTONE_URL", getattr(config, "TOUCHSTONE_URL", "")) or "").strip().strip('"')
            ready = bool(url)
            note = f"named — its keeper at {url}; the door is on Home" if url else "no stone in this house — TOUCHSTONE_URL names its keeper when a board is on the desk"
        if sn["key"] == "body" and ready is True:
            ready = bool(logged_in)
            note = "installed and logged in" if logged_in else "installed — bat\\body.bat --login once (bat/body.command or .sh on a Mac or Linux)"
        out.append({"key": sn["key"], "name": sn["name"], "what": sn["what"], "ready": ready, "note": note,
                    "knobs": sn["knobs"], "readme": sn["readme"]})
    return out


def state() -> dict:
    rows = _rows()
    values = _values(rows)
    # a folder whose config has no USER_NAME at all (one from before the knob) is not new:
    # the Welcome tab is for the template's "Friend" placeholder only
    user = str(values.get("USER_NAME", getattr(config, "USER_NAME", "")))
    repo = str(values.get("UPDATE_REPO", getattr(config, "UPDATE_REPO", "")) or "PsychohistorianDev/anima")
    return {
        "version": version.read(ROOT),
        "doors": _door_states(),
        "brain": brain(values),
        "user_name": user,
        "welcome": user == "Friend",
        "heartbeat_minutes": values.get("HEARTBEAT_LOOP_MIN", 120),
        "tabs": tabs(rows),
        "secrets": secrets_set(),
        "bridge": _bridge_road(),  # which road the bridge is up over: "telegram", "discord", "" when down
        "skills": skills_state(),
        "missing": missing(values),
        "senses": senses_state(values),
        "update_here": (ROOT / "bat" / "update.bat").is_file(),
        "stone": bool(str(values.get("TOUCHSTONE_URL", getattr(config, "TOUCHSTONE_URL", "")) or "").strip().strip('"')),  # a body on the desk: its door shows on Home
        "folder": ROOT.name,  # which house this panel is — two on one machine look alike
        "newer": newer_state(),
        "links": {"parlor": PARLOR_URL, "ollama": "https://ollama.com", "readme": f"https://github.com/{repo}#readme",
                  "botfather": f"https://github.com/{repo}#the-bridge-talking-with-them-from-your-phone",
                  "discord": f"https://github.com/{repo}#the-bridge-over-discord",
                  "issues": f"https://github.com/{repo}/issues/new/choose"},
    }


# ---- the doors -------------------------------------------------------------------------

def _no(note: str) -> dict:
    return {"ok": False, "note": note}


def _started(argv: list[str], note: str, what: str = "it") -> dict:
    """A door started; the note says where to see it — or, with no window to be had (a Linux box with no
    terminal app), that there is none: `what` names the door in that note."""
    try:
        _launch(argv, ROOT)
    except OSError as e:
        return _no(f"(couldn't start it: {e})")
    if not _windowed():
        note = f"{what}: running — no terminal found to show it; what it prints goes where the panel's own words go"
    return {"ok": True, "note": note, "argv": argv}


def _minutes(minutes) -> float | int | None:
    try:
        m = float(minutes)
    except (TypeError, ValueError):
        return None
    if not 0 < m <= 7 * 24 * 60:
        return None
    return int(m) if m.is_integer() else m


def _start(door: str, minutes=None) -> dict:
    claimed = "bridge" if door == "discord" else door  # the Discord road claims the bridge's door: one bridge at a time
    if claimed in doors.ONE_AT_A_TIME and (st := doors.status(claimed)):
        if door == "parlor":
            _browse(PARLOR_URL)
            return {"ok": True, "note": "the parlor is already open — its page opened"}
        since = str(st.get("when", "")).replace("T", " ")[:16]
        road = f"over {_bridge_road().capitalize()}, " if claimed == "bridge" and _bridge_road() else ""
        return _no(f"(the {claimed} is already running — {road}pid {st.get('pid')}, since {since or '?'}; "
                   "Stop it first, or Restart)")
    if door == "heartbeat":
        saved = ""
        if minutes not in (None, ""):
            m = _minutes(minutes)
            if m is None:
                return _no(f"(every {minutes} minutes? a number of minutes, more than 0 and at most a week)")
            if m != _value("HEARTBEAT_LOOP_MIN"):
                changed, _refused, err = knobs.save(CONFIG_FILE, {"HEARTBEAT_LOOP_MIN": m})
                if err:
                    return _no(f"(couldn't save the minutes: {err})")
                saved = " (saved as HEARTBEAT_LOOP_MIN)" if changed else " (this config.py has no HEARTBEAT_LOOP_MIN to keep it in)"
        else:
            m = _minutes(_value("HEARTBEAT_LOOP_MIN", 120)) or 120
        return _started(_heartbeat_argv(m), f"the heartbeat is starting in its own window — one wake every {m:g} minutes{saved}",
                        f"the heartbeat, one wake every {m:g} minutes{saved}")
    if door == "brain" and brain_door.props(base=_brain_url()) is not None:  # marked ones were refused above
        return _no(f"(the brain's door already answers at {_brain_url()} — opened by hand outside the engine, "
                   "so its own window closes it)")
    if door not in LAUNCHERS:
        return _no(f"(no door named {door})")
    notes = {"chat": "the chat is opening in a window of its own",
             "parlor": "the parlor is opening — its page comes up in a moment",
             "wake": "one wake, in its own window",
             "bridge": "the bridge is starting in its own window — over Telegram",
             "discord": "the bridge is starting in its own window — over Discord",
             "sleep": "sleep is running in its own window — today into memory",
             "snapshot": "the snapshot is running in its own window",
             "garmin": "the Garmin login is in its own window — email, password, the code",
             "blog": "the blog is building and deploying in its own window",
             "blackbox": "the black box is recording in its own window — the machine's vitals every few seconds",
             "touchstone": "the stone's keeper is up in its own window — it asks the board what it felt every few seconds",
             "brain": "the brain's door is opening in its own window — llama-server, the model loading for a little while"}
    names = {"chat": "the chat", "parlor": "the parlor (its page comes up in a moment)", "wake": "one wake",
             "bridge": "the bridge, over Telegram", "discord": "the bridge, over Discord", "sleep": "sleep", "snapshot": "the snapshot", "garmin": "the Garmin login",
             "blog": "the blog's build", "blackbox": "the black box", "touchstone": "the stone's keeper",
             "brain": "the brain's door (llama-server)"}
    return _started(_bat(*LAUNCHERS[door]), notes[door], names[door])


_RESTART_GEN: dict[str, int] = {}  # a Stop after a Restart cancels the start the Restart still waits to make


def _restart(door: str, minutes=None) -> dict:
    """The banner's Restart for the heartbeat or the bridge: asked to leave (the wake it is in finishes,
    the visit is saved), and started again once its light goes out — the bridge over the road it was up
    over. The wait is the panel's: closed meanwhile, the door stays stopped, and its light says so."""
    if door == "bridge" and _bridge_road() == "discord":
        door = "discord"
    if not doors.status("bridge" if door == "discord" else door):
        return _start(door, minutes)
    doors.ask_stop("bridge" if door == "discord" else door)

    def again():
        claimed = "bridge" if door == "discord" else door
        deadline = time.time() + RESTART_WAIT_S
        while doors.status(claimed) and time.time() < deadline:
            time.sleep(RESTART_POLL_S)
        if not doors.status(claimed):
            _start(door, minutes)

    _later(again)
    return {"ok": True, "note": f"the {door} is asked to leave after what it is doing — it starts again when it has"}


def _brain_url() -> str:
    return str(_value("BRAIN_URL", "") or brain_door.DEFAULT_URL).rstrip("/")


def _brain_stop(action: str) -> dict:
    """The brain tile's Stop (Stop now is the same: there is nothing to finish first) and Restart. The door
    has no stop file: brain.stop_door ends the process its mark names — the engine's door, or the one
    bat\\brain.bat marked — and that is the unload. A door that answers with no mark was opened some other
    way by hand: not the panel's to close. Restart: closed, then opened again in its own window."""
    st = doors.status("brain")
    if action == "restart":
        if st:
            brain_door.stop_door(why="the panel's Restart")
        return _start("brain")
    if not st:
        if brain_door.props(base=_brain_url()) is not None:
            return _no(f"(the brain's door answers at {_brain_url()} but carries no mark — opened by hand outside "
                       "the engine; its own window closes it)")
        return _no("(the brain's door isn't running)")
    if not brain_door.stop_door(why="the panel's Stop"):
        return _no("(the brain's door had closed already)")
    return {"ok": True, "note": f"the brain's door is closed (pid {st.get('pid')}) — the card is free; "
                                  "the next message opens it again"}


def door_action(door: str, action: str, minutes=None) -> dict:
    """start | stop | stop_now | open | restart, for a door. {"ok", "note"} (and "argv" when a process
    was started)."""
    door, action = str(door or ""), str(action or "")
    if action == "start":
        return _start(door, minutes)
    if action == "open":
        if door != "parlor":
            return _no(f"(only the parlor has a page to open, not the {door})")
        if doors.status("parlor"):
            _browse(PARLOR_URL)
            return {"ok": True, "note": "the parlor's page opened"}
        return _start("parlor")
    if action in ("stop", "stop_now", "restart"):
        if door == "brain":  # no stop file: closing the process is the unload (brain.stop_door), at once
            return _brain_stop(action)
        if door == "discord":
            if action == "restart":
                return _restart("discord", minutes)
            door = "bridge"  # the Discord tile's Stop is the bridge's
        if door not in STOPPABLE:
            return _no(f"(the {door} has no {action.replace('_', ' ')} here — its own window closes it)")
        if action == "restart":
            return _restart(door, minutes)
        st = doors.status(door)
        if not st:
            return _no(f"(the {door} isn't running)")
        if action == "stop":
            doors.ask_stop(door)
            what = ("the wake it is in" if door == "heartbeat" else "its next line" if door == "blackbox"
                    else "its next look at the board" if door == "touchstone"
                    else "the poll it is in, and saves the visit")
            return {"ok": True, "note": f"the {door} is asked to stop — it leaves after {what}"}
        try:
            _kill(int(st["pid"]))
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            return _no(f"(couldn't stop pid {st.get('pid')}: {e})")
        doors.pid_file(door).unlink(missing_ok=True)  # a killed door never takes its own mark away
        return {"ok": True, "note": f"the {door} was stopped at once (pid {st['pid']})"}
    return _no(f"(no such action: {action})")


# ---- settings, secrets, skills, the brain, the update ------------------------------------

def save(changes: dict, raw: dict | None = None) -> dict:
    """The keeper's Save: {"changed", "refused", "error", "restart"}. `raw` is a list or dict knob as its
    text (the Advanced tab's raw field), read as a literal first; one that isn't a literal is refused."""
    changes = dict(changes or {})
    bad = []
    for name, src in (raw or {}).items():
        ok, value = knobs._literal(str(src))
        if ok:
            changes[name] = value
        else:
            bad.append(name)
    changed, refused, err = knobs.save(CONFIG_FILE, changes) if changes else ([], [], "")
    restart = []
    if changed:
        restart = ["heartbeat", "bridge"]
        if any(n not in _NOT_PARLOR for n in changed):
            restart.append("parlor")
    return {"changed": changed, "refused": sorted(set(refused) | set(bad)), "error": err, "restart": restart}


def secret(kind: str, value: str) -> dict:
    """A bot token into memory/telegram.json or memory/discord.json (the pairing's chat_id kept), a Brave
    key into memory/web_search.json — never into config, never said back."""
    if kind not in ("telegram", "discord", "brave"):
        return _no(f"(no secret called {kind})")
    value = str(value or "").strip()
    if not value or len(value) > 400 or any(c.isspace() for c in value):
        return _no("(paste the whole of it — one piece, no spaces)")
    p = _secret_file(kind)
    d = _read_json(p)
    if kind in ("telegram", "discord"):
        d["token"] = value
        d.setdefault("chat_id", 0)
    else:
        d["brave_key"] = value
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    if kind in ("telegram", "discord"):
        return {"ok": True, "note": f"the bot token is kept in memory/{kind}.json — (re)start the bridge for it to take"}
    return {"ok": True, "note": "the Brave key is kept in memory/web_search.json — set WEB_SEARCH to \"brave\" to use it"}


SKILL_TEXT_CHARS = 20000  # of a SKILL.md shown on the page — the keeper reads it before letting it in


# ---- lately ----------------------------------------------------------------------------
# Home's "Lately" (a handful of entries on what the friend did lately, so the keeper needn't dig for
# it): what they did, newest first, from what the engine already
# keeps — the creation rows (written, continued, published, painted), the songbook, the pages' ledger
# (self.md, projects.md, destiny.md, keeper.md rewritten), the nights slept (the summary rows), and how
# many journal entries today — a count, never a line of it. Nothing here is written for the page; each
# line is the one the act itself left behind.
_LATELY_STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")
LATELY_N = 10
LATELY_MORE = 200  # what the page asks for: the list scrolls, ten rows tall


def _under_root(rel: str) -> str:
    """A path inside the folder, as the page may hand back to /api/open — "" for anything else or absent."""
    rel = (rel or "").strip().replace("\\", "/")
    if not rel:
        return ""
    try:
        p = (ROOT / rel).resolve()
        p.relative_to(ROOT.resolve())
    except (ValueError, OSError):
        return ""
    return rel if p.is_file() else ""


def open_file(rel: str) -> dict:
    """Open a file of the folder with what the machine opens it with (a click on a Lately line) —
    only a file inside the folder, named by the page from what lately() gave it; never a command."""
    rel = _under_root(rel)
    if not rel:
        return _no("(that isn't a file in the folder)")
    p = ROOT / rel
    try:
        if _WINDOWS:
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif _MAC:
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return _no(f"(couldn't open {rel}: {e})")
    return {"ok": True, "note": f"opening {rel}"}


def intense_open() -> dict:
    """The intense note, shared/intense.md (PRESENCE_INTENSE_FILE): made when absent (from PRESENCE_INTENSE_NOTE,
    or empty), then opened for editing as house.md is."""
    import presence
    return _edit_open(presence.intense_file(make=True), lambda: len(presence.intense_note()), "read at the next intense spark")


def house_open() -> dict:
    """The keeper's words about the house, shared/house.md (house_file): made when absent (from HOUSE_LINE,
    or empty), then opened for editing — the machine's editor for it, Notepad when Windows has none."""
    import assemble
    return _edit_open(assemble.house_file(make=True), lambda: len(assemble.house_text()), "read from the next message")


def _edit_open(p, count, when: str) -> dict:
    """A file of the keeper's words opened in the machine's editor (Notepad when Windows has none), its size said."""
    if not p.is_file():
        return _no(f"(couldn't make {p})")
    try:
        if _WINDOWS:
            try:
                os.startfile(str(p), "edit")  # type: ignore[attr-defined]
            except OSError:
                subprocess.Popen(["notepad.exe", str(p)])
        elif _MAC:
            subprocess.Popen(["open", "-t", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return _no(f"(couldn't open {p.name}: {e})")
    n = count()
    try:
        shown = p.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        shown = str(p)
    return {"ok": True, "note": f"opening {shown} — {n:,} characters now; saved, it is {when}"}


def lately(n: int = LATELY_N) -> list[dict]:
    """[{when: "YYYY-MM-DD HH:MM", kind, line}] newest first — what they did lately."""
    items: list[dict] = []
    try:
        import memory
    except Exception:  # noqa: BLE001
        memory = None
    if memory is not None:
        try:
            for m in memory.recent(kind="creation", n=max(60, LATELY_MORE)):  # the pool the scroll can reach, the same for any n
                stamps = _LATELY_STAMP.findall(m["text"])
                when = max(stamps) if stamps else m["created"][:16].replace("T", " ")
                line = re.sub(r"^\[(\w+) \d{4}-\d{2}-\d{2} \d{2}:\d{2}\]\s*", r"\1 ", m["text"].strip())  # the stamp is the when column
                mp = re.search(r"(creations/[^\s\u2014(]+)", m["text"])
                items.append({"when": when, "kind": "made", "line": line[:220], "path": _under_root(mp.group(1).rstrip(".,;")) if mp else ""})
        except Exception:  # noqa: BLE001
            pass
        try:
            for r in memory.songs("recent")[:max(20, LATELY_MORE)]:
                hist = r.get("history") or []
                again = f" again · {r['score']}/10" + (f" (was {hist[-1].get('score')})" if hist and hist[-1].get("score") != r["score"] else "") if hist else f" · {r['score']}/10"
                items.append({"when": str(r.get("updated") or r.get("created") or "")[:16].replace("T", " "), "kind": "song",
                              "line": f"{'heard' if hist else 'kept a song —'} {r['title']} — {r.get('artist') or 'unknown'}{again}: {r.get('words') or ''}"[:220],
                              "path": _under_root(str(r.get("source") or ""))})
        except Exception:  # noqa: BLE001
            pass
        try:
            for m in memory.recent(kind="summary", n=max(6, LATELY_MORE // 10)):
                t = m["text"].strip()
                mm = re.match(r"\[consolidated (\d{4}-\d{2}-\d{2})\]\s*(.*)", t, re.S)
                day, rest = (mm.group(1), mm.group(2)) if mm else ("", t)
                items.append({"when": m["created"][:16].replace("T", " "), "kind": "night",
                              "line": (f"slept on {day}: " if day else "") + " ".join(rest.split())[:200],
                              "path": _under_root(f"journal/{day}.md") if day else ""})
        except Exception:  # noqa: BLE001
            pass
    try:
        led = getattr(config, "PAGE_LEDGER", config.MEMORY_DIR / "page_history.jsonl")
        if led.exists():
            for ln in led.read_text(encoding="utf-8").splitlines()[-max(20, LATELY_MORE):]:
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                by = rec.get("by") or ""
                by = by if by.replace("_", "").isalnum() else ""  # "-" from a stdin run, "" from none
                door = {"telegram": "from the phone", "heartbeat": "in a wake", "chat": "in the chat", "parlor": "in the parlor",
                        "consolidate": "after sleep", "condense": "at the condensing hour"}.get(by, f"from {by}" if by else "")
                items.append({"when": str(rec.get("when", ""))[:16].replace("T", " "), "kind": "page",
                              "line": f"{'wrote' if rec.get('before') is None else 'rewrote'} {rec.get('page')}" + (f" {door}" if door else "")
                                      + f" ({int(rec.get('chars') or 0):,} characters)", "path": _under_root(str(rec.get("page") or ""))})
    except Exception:  # noqa: BLE001
        pass
    try:
        today = time.strftime("%Y-%m-%d")
        jf = config.JOURNAL_DIR / f"{today}.md"
        if jf.exists():
            stamps = re.findall(r"^\*\*(\d{2}:\d{2})\*\*", jf.read_text(encoding="utf-8"), re.M)
            if stamps:
                items.append({"when": f"{today} {max(stamps)}", "kind": "journal",
                              "line": f"{len(stamps)} journal entr{'ies' if len(stamps) != 1 else 'y'} today (the newest at {max(stamps)})",
                              "path": _under_root(f"journal/{today}.md")})
    except Exception:  # noqa: BLE001
        pass
    items = [i for i in items if i.get("when")]
    items.sort(key=lambda i: i["when"], reverse=True)
    return items[:n]


MAKER_EMAIL = "d33lix@windowslive.com"  # the maker's inquiries address, as on animaai.io


def feedback() -> dict:
    """The Feedback view: links that open a filled-in form in the browser — nothing is sent from here. The
    issue form gets the version, the system and the brain (the same lines the report starts with); the ideas, the
    questions and the show-and-tell go to the repository's Discussions; an email for anyone without an account."""
    import platform
    from urllib.parse import quote
    try:
        import version as _version
        ver = str(_version.read(ROOT) or "?")
    except Exception:  # noqa: BLE001
        ver = "?"
    system = f"{platform.system()} {platform.release()} ({platform.machine()}), Python {platform.python_version()}"
    api = str(getattr(config, "BRAIN_API", "ollama") or "ollama")
    brain_line = f"{getattr(config, 'CHAT_MODEL', '?')} via {'llama-server' if api == 'llama' else 'Ollama'}, window {getattr(config, 'NUM_CTX', '?')}"
    try:
        gb = brain(_values(_rows())).get("vram_gb")
        if gb is not None:
            brain_line += f", {gb} GB card"
    except Exception:  # noqa: BLE001 — the card's size is a courtesy
        pass
    repo = str(getattr(config, "UPDATE_REPO", "") or "PsychohistorianDev/anima")
    base = f"https://github.com/{repo}"
    summary = f"anima version: {ver}\nsystem: {system}\nbrain: {brain_line}"
    issue = (f"{base}/issues/new?template=bug.yml&version={quote(ver)}&system={quote(system)}&brain={quote(brain_line)}")
    mail = (f"mailto:{MAKER_EMAIL}?subject={quote('anima feedback')}&body="
            + quote("\n\n\n— " + summary.replace("\n", "\n— ")))
    return {"ok": True, "summary": summary, "issue": issue, "mail": mail,
            "ideas": f"{base}/discussions/categories/ideas", "qa": f"{base}/discussions/categories/q-a",
            "show": f"{base}/discussions/categories/show-and-tell", "discussions": f"{base}/discussions"}


def report() -> dict:
    """The doctor's note (report.py) written at the root — the engine's state for an issue, nothing of the
    friend's — and handed back to the page to read before pasting."""
    import report as _report
    try:
        text = _report.build()
        p = _report.write(text)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "note": f"(the report failed — {type(e).__name__}: {e})"}
    return {"ok": True, "note": f"written: {p.name} at the folder's root — read it before you paste it; nothing of theirs is in it",
            "path": p.name, "text": text}


def newer_state() -> dict | None:
    """What Home says above the tiles when a newer anima is out — from the daily look at the release feed
    (newer.look: the cache answers between looks; a checkout only). None when there is nothing to say."""
    if newer is None or not (ROOT / "bat" / "update.bat").is_file():
        return None
    try:
        rec = newer.look()
        n = newer.newer(rec=rec)
    except Exception:  # noqa: BLE001 — the look is a courtesy; never the page down
        return None
    if not n:
        return None
    return {"version": n["version"], "title": n["title"], "date": n["date"], "link": n["link"],
            "installed": n["installed"], "line": newer.line(n)}


def skill_card(folder: Path, quarantined: bool) -> dict:
    """One skill as the page shows it: what it says it is, where it came from and who fetched it, the
    scanner's verdict and every finding (file, line, rule, the words) — the approval desk's whole case."""
    try:
        inf = skills.info(folder)
    except Exception:  # noqa: BLE001 — a skill with a broken SKILL.md still shows, by name
        inf = {}
    try:
        verdict, findings = skills.scan(folder)
    except Exception as e:  # noqa: BLE001
        verdict, findings = "unscanned", [{"file": "?", "rule": f"the scanner failed: {type(e).__name__}: {e}"}]
    note = skills.fetch_note(folder)
    return {"name": folder.name, "quarantined": quarantined, "description": str(inf.get("description") or "")[:400],
            "verdict": verdict, "findings": [skills.finding_line(f) for f in findings[:60]],
            "levels": [str(f.get("level", "")) for f in findings[:60]], "more": max(0, len(findings) - 60),
            "fetched": skills.is_fetched(folder), "source": str(note.get("source") or ""),
            "by": str(note.get("by") or ""), "when": str(note.get("when") or "")[:16],
            "scripts": [str(x) for x in (inf.get("scripts") or [])][:20]}


def skills_state() -> dict:
    """The shelf and the quarantine by name (as before), and a card for each — the quarantine's first."""
    shelf, held = skills.shelf(), skills.quarantined()
    cards = {}
    for f in held:
        cards[f.name] = skill_card(f, True)
    for f in shelf:
        cards.setdefault(f.name, skill_card(f, False))
    return {"shelf": [p.name for p in shelf], "quarantine": [p.name for p in held], "cards": cards}


def skill_text(name: str) -> dict:
    """SKILL.md of a skill on the shelf or in quarantine, whole (capped), for the keeper to read before
    approving — read, never run; and the skill's file list, so nothing rides in unseen."""
    name = str(name or "").strip()
    folder, quarantined = skills.find(name) if name else (None, False)
    if folder is None:
        return _no(f"(no skill named {name} on the shelf or in quarantine)")
    try:
        text = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return _no(f"(couldn't read its SKILL.md: {e})")
    cut = len(text) > SKILL_TEXT_CHARS
    notes = {skills.FETCHED, skills.APPROVED, skills.QUARANTINE_SCAN}  # the engine's own notes beside SKILL.md, not the skill's
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")
                   if p.is_file() and not p.name.startswith(".") and p.name not in notes)
    return {"ok": True, "name": folder.name, "quarantined": quarantined, "text": text[:SKILL_TEXT_CHARS],
            "cut": cut, "files": files[:200], "note": ""}


def skill_action(name: str, action: str) -> dict:
    """bat\\skills.bat's roads: approve lets a quarantined skill onto their shelf; remove moves a skill to
    creations/.trash/ (off the shelf the way their own remove_skill does it, so their memory of it follows)."""
    try:
        if action == "approve":
            return {"ok": True, "note": skills.approve(name)}
        if action != "remove":
            return _no(f"(no such action: {action})")
        folder, quarantined = skills.find(name)
        if folder is None:
            return _no(f"(no skill named {name} on the shelf or in quarantine)")
        if quarantined:
            dest = skills.to_trash(folder)
            skills._prune(skills.quarantine())
            return {"ok": True, "note": f"removed from quarantine — creations/.trash/{dest.name}/"}
        import tools
        said = tools.remove_skill(folder.name)
        if said.startswith("("):
            return _no(said)
        return {"ok": True, "note": f"{folder.name} is off their shelf — it rests in creations/.trash/ until you empty it"}
    except skills.SkillError as e:
        return _no(f"({e})")
    except OSError as e:
        return _no(f"(couldn't: {e})")


def pull(model: str) -> dict:
    model = str(model or "").strip()
    if not _MODEL_RE.match(model):
        return _no(f"(that doesn't look like a model name: {model[:60]})")
    return _started(_console("ollama", "pull", model),
                    f"pulling {model} in its own window — several GB; the light turns when it is there",
                    f"the pull of {model} (several GB; the light turns when it is there)")


def update(action: str) -> dict:
    flag = {"check": "--check", "run": "--yes"}.get(str(action or ""))
    if not flag:
        return _no(f"(no such action: {action})")
    if not (ROOT / "bat" / "update.bat").is_file():
        return _no("(this folder has no bat\\update.bat — it is not an anima checkout)")
    note = ("the update is looking — what's new and what would change, nothing touched; in its own window"
            if flag == "--check" else
            "the update is running in its own window — then restart what's running (the panel too)")
    return _started(_bat("bat\\update.bat", [flag], "update.py", [flag]), note, f"the update ({flag})")


def welcome(name: str, model: str = "") -> dict:
    """First light: the keeper's name (and the brain) saved, and the chat opened."""
    name = str(name or "").strip()
    if not name or name == "Friend" or len(name) > 40:
        return {"changed": [], "refused": ["USER_NAME"], "restart": [],
                "error": "your name first — the one they will know you by (up to 40 characters)"}
    changes = {"USER_NAME": name}
    model = str(model or "").strip()
    if model:
        if not _MODEL_RE.match(model):
            return {"changed": [], "refused": ["CHAT_MODEL"], "restart": [], "error": "that doesn't look like a model name"}
        changes["CHAT_MODEL"] = model
        if small_brain(model):
            changes["TOOL_KIT"] = "small"  # the small tier: the kit goes with the brain (README, The ladder)
    r = save(changes)
    if r["error"] or "USER_NAME" in r["refused"]:
        return r
    r["door"] = door_action("chat", "start")
    return r


# ---- the page's road in -------------------------------------------------------------------

def _json_reply(obj, code: int = 200) -> tuple[int, str, bytes]:
    return code, "application/json; charset=utf-8", json.dumps(obj, default=str).encode("utf-8")


def route(method: str, path: str, body: bytes = b"", headers: dict | None = None) -> tuple[int, str, bytes]:
    """(status, content type, body) for a request. Only a page this panel served may ask: the Host must be
    this panel's (a page elsewhere can't rebind a name to 127.0.0.1 and read it), and a POST must be JSON
    from no other origin (a page elsewhere can't post JSON here without asking first, and isn't answered)."""
    h = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    here = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
    if h.get("host", "") not in here:
        return _json_reply({"error": "this panel answers only at its own address"}, 403)
    path, _, query = path.partition("?")
    if method == "GET":
        if path == "/api/skill_text":
            from urllib.parse import parse_qs
            return _json_reply(skill_text((parse_qs(query).get("name") or [""])[0]))
        if path in ("/", "/index.html", "/settings", "/welcome", "/feedback"):
            return 200, "text/html; charset=utf-8", (PAGE.replace("__TABS__", json.dumps([*TABS, ADVANCED]))
                                                     .replace("__LATELY_MORE__", str(LATELY_MORE))).encode("utf-8")
        if path == "/api/lately":
            try:
                from urllib.parse import parse_qs
                try:  # ?n= — the page asks for LATELY_MORE; none: LATELY_N
                    n = max(1, min(500, int((parse_qs(query).get("n") or [LATELY_N])[0])))
                except ValueError:
                    n = LATELY_N
                return _json_reply({"items": lately(n)})
            except Exception as e:  # noqa: BLE001
                return _json_reply({"items": [], "error": f"{type(e).__name__}: {e}"}, 500)
        if path == "/api/state":
            try:
                return _json_reply(state())
            except Exception as e:  # noqa: BLE001 — a page that says what went wrong beats a blank one
                return _json_reply({"error": f"{type(e).__name__}: {e}"}, 500)
        try:  # the room's page (ROOM_ON): /room, /api/room, /room/picture.png, /room/file
            import room_web
            got = room_web.get(path, query)
        except Exception as e:  # noqa: BLE001
            got = _json_reply({"error": f"{type(e).__name__}: {e}"}, 500)
        if got is not None:
            return got
        return _json_reply({"error": "no such page"}, 404)
    if method != "POST":
        return _json_reply({"error": "no such method"}, 405)
    origin = h.get("origin", "")
    if origin and origin not in {f"http://{x}" for x in here}:
        return _json_reply({"error": "only this panel's own page may ask"}, 403)
    if not h.get("content-type", "").startswith("application/json"):
        return _json_reply({"error": "JSON only"}, 415)
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return _json_reply({"error": "not a JSON object"}, 400)
    g = data.get
    with _POSTS:
        return _post(path, g)


def _post(path: str, g) -> tuple[int, str, bytes]:
    try:
        if path == "/api/door":
            return _json_reply(door_action(g("door"), g("action"), g("minutes")))
        if path == "/api/save":
            return _json_reply(save(g("changes") or {}, g("raw") or {}))
        if path == "/api/secret":
            return _json_reply(secret(g("kind"), g("value")))
        if path == "/api/skill":
            return _json_reply(skill_action(str(g("name") or ""), str(g("action") or "")))
        if path == "/api/update":
            return _json_reply(update(g("action")))
        if path == "/api/feedback":
            return _json_reply(feedback())
        if path == "/api/report":
            return _json_reply(report())
        if path.startswith("/api/room/"):  # the room's page: a letter, a look for the secret, a surface
            import room_web
            got, code = room_web.post(path, data)
            return _json_reply(got, code)
        if path == "/api/house":
            return _json_reply(house_open())
        if path == "/api/intense":
            return _json_reply(intense_open())
        if path == "/api/open":
            return _json_reply(open_file(g("path")))
        if path == "/api/pull":
            return _json_reply(pull(g("model")))
        if path == "/api/welcome":
            return _json_reply(welcome(g("name"), g("model") or ""))
    except Exception as e:  # noqa: BLE001
        return _json_reply({"ok": False, "note": f"(hiccup — {type(e).__name__}: {e})", "error": f"{type(e).__name__}: {e}"}, 500)
    return _json_reply({"error": "unknown path"}, 404)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the console quiet (and a token out of it)
        pass

    def _send(self, code: int, ctype: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(*route("GET", self.path, b"", dict(self.headers)))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(*_json_reply({"error": "too large"}, 413))
        self._send(*route("POST", self.path, self.rfile.read(n), dict(self.headers)))


PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>anima — the panel</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f6f4ef;--panel:#fffdf9;--ink:#2b2a27;--muted:#8a8578;--line:#e6e1d6;--accent:#7a5c3e;
      --chip:#ece7dc;--on:#4f8a4f;--off:#c8c1b3;--warn:#a5532f}
@media (prefers-color-scheme:dark){:root{--bg:#141311;--panel:#1c1a17;--ink:#e8e4dc;--muted:#8f8a7d;
      --line:#2c2a25;--accent:#c9a87c;--chip:#26231f;--on:#7fb07f;--off:#4a463f;--warn:#e0936a}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Georgia,'Iowan Old Style',serif}
header{display:flex;align-items:baseline;gap:12px;padding:14px 22px;border-bottom:1px solid var(--line);background:var(--panel)}
header h1{margin:0;font-size:20px;font-weight:normal;letter-spacing:.02em}
header .sub{color:var(--muted);font-size:13px;flex:1}
nav button,.tab{font:inherit;font-size:14px;background:none;border:1px solid transparent;color:var(--muted);border-radius:8px;padding:4px 12px;cursor:pointer}
nav button.cur,.tab.cur{color:var(--ink);border-color:var(--line);background:var(--bg)}
main{max-width:980px;margin:0 auto;padding:18px 22px 60px}
button{font:inherit;font-size:13px;background:none;border:1px solid var(--line);color:var(--ink);border-radius:8px;padding:4px 10px;cursor:pointer}
button:hover{border-color:var(--accent)}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button.big{font-size:16px;padding:10px 22px;margin-top:10px}
input,select,textarea{font:inherit;font-size:14px;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:4px 8px;outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--accent)}
input[type=number]{width:9em}input.small{width:5em}
.week{display:flex;flex-direction:column;gap:6px}.week .days{display:flex;gap:6px;flex-wrap:wrap}.week .chip{display:inline-flex;gap:5px;align-items:center;padding:3px 10px;border:1px solid var(--line);border-radius:14px;cursor:pointer;user-select:none}.week .chip.on{background:var(--accent-soft,rgba(120,120,255,.12))}.week .hours .row{display:flex;gap:6px;align-items:center;margin-top:2px}.week .day{min-width:3em;font-size:13px}.week input[type=time]{width:8.5em}
textarea{width:100%;font-family:ui-monospace,Consolas,monospace;font-size:12.5px}
code{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;background:var(--chip);padding:1px 5px;border-radius:4px;word-break:break-all}
a{color:var(--accent)}
.muted{color:var(--muted);font-size:13px}
.light{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--off);margin-right:8px;vertical-align:middle}
.light.on{background:var(--on);box-shadow:0 0 6px var(--on)}
.bar{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
#lately{margin-top:22px}#lately h3{margin:0 0 6px;font-size:15px}#lately ul{list-style:none;margin:0;padding:0;max-height:34em;overflow-y:auto;overscroll-behavior:contain}
#lately li{padding:6px 0;border-top:1px solid var(--line);font-size:14px;display:flex;gap:12px}#lately li:last-child{border-bottom:1px solid var(--line)}
#lately .when{color:var(--muted);white-space:nowrap;min-width:9em;font-size:13px}#lately .kind{color:var(--accent);min-width:4.5em;font-size:13px}
#lately li.open{cursor:pointer}#lately li.open:hover{background:var(--chip)}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:8px}
.tile h2{margin:0;font-size:17px;font-weight:normal}
.tiles.care{grid-template-columns:repeat(auto-fill,minmax(300px,1fr));margin-bottom:18px}
.tile .what{color:var(--muted);font-size:13px}
.tile .state{color:var(--muted);font-size:12px;font-family:ui-monospace,Consolas,monospace}
.tile .row{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.banner{background:var(--panel);border:1px solid var(--accent);border-radius:12px;padding:10px 14px;margin-bottom:16px;display:flex;gap:10px}
.banner.warn{border-color:var(--warn)}.banner>div{flex:1}.banner div div{margin:2px 0}
.warn{color:var(--warn)}
.badge{font-size:12px;padding:1px 8px;border-radius:9px;border:1px solid var(--line);color:var(--muted)}
.badge.bad{border-color:var(--warn);color:var(--warn)}.badge.mid{border-color:#c9a227;color:#c9a227}.badge.good{border-color:#4caf50;color:#4caf50}
.tile.skill{margin:8px 0}.tile.skill h2{margin-right:6px}
ul.findings{margin:4px 0;padding-left:18px;font-size:13px;font-family:ui-monospace,Consolas,monospace}ul.findings li{padding:2px 0}ul.findings li.bad{color:var(--warn)}
.skilltext pre{white-space:pre-wrap;max-height:420px;overflow:auto;font-size:12px;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px}
pre.report{white-space:pre-wrap;max-height:480px;overflow:auto;font-size:12px;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px;margin:14px 0}
#gate{margin:6px 0 0}#gate a{cursor:pointer;text-decoration:underline}
#newer{margin:6px 0 0;color:var(--fg)}#newer button{margin-left:6px}#newer a{color:inherit}
.tabs{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:14px;border-bottom:1px solid var(--line);padding-bottom:8px}
.knob{padding:10px 0;border-bottom:1px solid var(--line)}
.knob label{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.knob .name{font-family:ui-monospace,Consolas,monospace;font-size:13px;min-width:15em}
.help{color:var(--muted);font-size:12.5px;margin-top:4px;line-height:1.45;max-width:62ch}
.help.open{display:block}
details.group{margin:8px 0;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:6px 14px}
details.group summary{cursor:pointer;color:var(--muted)}
.actions{margin-top:16px;position:sticky;bottom:0;background:var(--bg);padding:10px 0;border-top:1px solid var(--line);display:flex;gap:10px;align-items:center}
.actions .muted{margin-left:4px}
button:disabled{opacity:.45;cursor:default}
.knob.dirty .name::after{content:' •';color:var(--accent)}
ul.list{list-style:none;padding:0}ul.list li{display:flex;gap:8px;align-items:center;padding:4px 0}
.step{margin:14px 0}.step b{display:inline-block;min-width:8em}
</style></head><body>
<header><h1>anima</h1><div class="sub" id="sub">the panel · looking…</div>
<nav><button id="nav-home" data-view="home">Home</button><button id="nav-settings" data-view="settings">Settings</button><button id="nav-feedback" data-view="feedback">Feedback</button></nav></header>
<main>
<div id="banner" class="banner" hidden></div>
<section id="welcome" hidden></section>
<section id="home" hidden><div id="brain" class="bar"></div><p id="newer" class="notice" hidden></p><p id="gate" class="warn" hidden></p><div id="tiles" class="grid"></div><p id="missing" class="muted"></p><div id="lately" hidden></div></section>
<section id="settings" hidden><div id="tabs" class="tabs"></div><div id="tab"></div></section>
<section id="feedback" hidden></section>
</main>
<script>
const TABS=__TABS__;
let S=null,view=location.pathname==='/settings'?'settings':location.pathname==='/feedback'?'feedback':'home',tab='Main',fields={},built=false;
const $=id=>document.getElementById(id);
function el(tag,props,...kids){const e=document.createElement(tag);
  for(const[k,v]of Object.entries(props||{})){if(v===false||v==null)continue;
    if(k==='class')e.className=v;else if(k.startsWith('on'))e[k]=v;else if(k==='value')e.value=v;else e.setAttribute(k,v===true?'':v)}
  for(const c of kids.flat(3)){if(c==null||c===false)continue;e.append(c.nodeType?c:document.createTextNode(String(c)))}
  return e}
async function getState(){const r=await fetch('/api/state');S=await r.json();if(S.error)say('the panel hit a snag: '+S.error,'warn');return S}
async function post(path,body){try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});return await r.json()}
  catch(e){return{ok:false,note:'the page lost the panel — is anima.bat still running?'}}}
function say(msg,kind){const b=$('banner');b.hidden=false;b.className='banner '+(kind||'');
  b.replaceChildren(el('div',{},msg),el('button',{title:'close',onclick:()=>{b.hidden=true}},'×'))}
function light(on){return el('span',{class:'light'+(on?' on':'')})}

// ---- home ----
const TILES=[
 ['chat','Chat','a visit in a terminal window of its own',[['Open','start']]],
 ['parlor','Parlor','a visit in your browser — bubbles, pictures, their thinking folded',[['Open','open']]],
 ['wake','Wake','one wake now: their time to themselves',[['Wake them','start']]],
 ['heartbeat','Heartbeat','a life between visits: a wake every so often, and sleep after the night hour',[['Start','start'],['Stop','stop'],['Stop now','stop_now']]],
 ['bridge','Bridge — Telegram','talk with them from your phone, over Telegram',[['Start','start'],['Stop','stop'],['Stop now','stop_now']]],
 ['discord','Bridge — Discord','the same bridge over a Discord DM, for a keeper without Telegram — one bridge runs at a time',[['Start','start'],['Stop','stop'],['Stop now','stop_now']]],
 ['sleep','Sleep now','today into memory, by hand (the heartbeat does it on its own after the night hour)',[['Sleep','start']]],
 ['snapshot','Snapshot','everything sealed in git (a zip without git)',[['Snapshot','start']]],
 ['touchstone','The stone','their body on the desk: its keeper asks the board what it felt, keeps the log, pushes their states (shown while TOUCHSTONE_URL names it)',[['Start','start'],['Stop','stop'],['Stop now','stop_now']]],
 ['brain',"The brain's door",'llama-server holding the brain they think with (shown while BRAIN_API is "llama"): it closes when the painter, the ears or /release need the card, and opens again by itself on the next message — a cold read is the price',[['Start','start'],['Stop','stop'],['Restart','restart']]],
];
const TIPS={stop:'leave after what it is doing — a wake finishes, a visit is saved',stop_now:'end it at once — a wake in the middle is cut off'};
async function door(d,action,extra){
  if(action==='stop_now'&&!confirm('Stop the '+d+' at once? What it is in the middle of is cut off. (Stop lets it finish.)'))return;
  const r=await post('/api/door',Object.assign({door:d,action},extra||{}));say(r.note,r.ok?'':'warn');await refresh();return r}
async function pull(model){const r=await post('/api/pull',{model});say(r.note,r.ok?'':'warn')}
function secretField(kind,label,set,help){
  const i=el('input',{type:'password',autocomplete:'off',placeholder:set?'one is kept — paste a new one to replace it':'paste it here'});
  return el('div',{class:'knob'},el('label',{},el('span',{class:'name'},label),i,
    el('button',{onclick:async()=>{const r=await post('/api/secret',{kind,value:i.value});i.value='';say(r.note,r.ok?'':'warn');await getState()}},'Save'),
    el('span',{class:'muted'},set?'(one is kept)':'(none yet)')),help?el('div',{class:'help open'},help):null)}
function buildHome(){
  const tiles=TILES.filter(([d])=>(d!=='touchstone'||S.stone)&&(d!=='brain'||(S.brain&&S.brain.door))).map(([d,title,what,btns])=>{
    const extra=[];
    if(d==='heartbeat'){extra.push(el('div',{class:'row'},'every ',el('input',{type:'number',id:'hb-min',min:'1',step:'any',class:'small',value:S.heartbeat_minutes}),' minutes'))}
    const t=el('div',{class:'tile',id:'t-'+d},el('h2',{},S.doors[d]?light(false):null,title),el('div',{class:'what'},what),
      S.doors[d]?el('div',{class:'state'},'closed'):null,extra,
      el('div',{class:'row'},btns.map(([label,action])=>el('button',{title:TIPS[action]||'',
        onclick:()=>door(d,action,d==='heartbeat'&&(action==='start')?{minutes:$('hb-min').value}:null)},label))));
    if(d==='discord')t.append(secretField('discord','bot token',S.secrets.discord),
      el('div',{class:'muted'},el('a',{href:S.links.discord,target:'_blank',rel:'noopener'},'how to make the bot (Discord Developer Portal)')));
    else if(d==='bridge')t.append(secretField('telegram','bot token',S.secrets.telegram),
      el('div',{class:'muted'},el('a',{href:S.links.botfather,target:'_blank',rel:'noopener'},'how to get a token (BotFather)')));
    return t});
  if(S.update_here)tiles.push(el('div',{class:'tile'},el('h2',{},'Update'),el('div',{class:'what'},'the current engine from GitHub — the friend untouched; Check shows what would change first'),
      el('div',{class:'row'},el('button',{onclick:async()=>{const r=await post('/api/update',{action:'check'});say(r.note,r.ok?'':'warn')}},'Check'),
        el('button',{onclick:async()=>{if(!confirm('Update the engine now? Everything replaced goes to .update/ first; bat\\update.bat --undo puts it back.'))return;
          const r=await post('/api/update',{action:'run'});say(r.note,r.ok?'':'warn')}},'Update'))));
  $('tiles').replaceChildren(...tiles);
  built=true;lately()}
const KINDS={made:'made',song:'song',page:'page',night:'night',journal:'journal'};
function whenWords(w){const d=w.slice(0,10),t=w.slice(11,16),now=new Date(),td=now.toISOString().slice(0,10);
  const y=new Date(now.getTime()-86400000);const yd=new Date(y.getTime()-y.getTimezoneOffset()*60000).toISOString().slice(0,10);
  const tl=new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,10);
  return (d===tl?'today':d===yd?'yesterday':d)+(t?' '+t:'')}
async function lately(){let r;try{r=await (await fetch('/api/lately?n=__LATELY_MORE__')).json()}catch(e){return}
  const box=$('lately');if(!r.items||!r.items.length){box.hidden=true;return}
  box.replaceChildren(el('h3',{},'Lately'),el('ul',{},r.items.map(i=>el('li',i.path?{class:'open',title:'open '+i.path,onclick:async()=>{const o=await post('/api/open',{path:i.path});say(o.note,o.ok?'':'warn')}}:{},el('span',{class:'when'},whenWords(i.when)),el('span',{class:'kind'},KINDS[i.kind]||i.kind),el('span',{},i.line)))),
    el('p',{class:'muted'},'what they did, newest first — pieces, songs, pages, nights; the journal as a count, never a line of it. A line with a file behind it opens it when clicked; scroll for more.'));
  box.hidden=false}
setInterval(()=>{if(view==='home'&&!document.hidden&&built)lately()},60000);
function lights(){for(const[d]of TILES){const st=S.doors[d],t=$('t-'+d);if(!t||!st)continue;
  t.querySelector('.light').className='light'+(st.running?' on':'');
  t.querySelector('.state').textContent=st.running?('running · pid '+st.pid+(st.how?' · '+st.how:'')+(st.since?' · since '+st.since:'')):'closed'}}
function brainBar(){const b=S.brain,parts=[light(b.reachable),el('b',{},'the brain  ')];
  if(!b.reachable)parts.push('Ollama isn\'t answering at '+b.url+' — start the Ollama app (or ',el('a',{href:S.links.ollama,target:'_blank',rel:'noopener'},'install it'),').');
  else{parts.push('Ollama is running · ');
    parts.push(b.loaded.length?b.loaded.map(m=>m.name+' loaded ('+m.gb+' GB, '+m.on_card+'% on '+(b.unified?'memory':'the card')+')').join(', '):'nothing loaded right now');
    if(b.fit)parts.push(el('div',{class:b.fit.ok?'muted':'warn'},(b.fit.ok?'✓ ':'⚠ ')+b.fit.line));
    parts.push(el('div',{class:'muted'},'configured: '+b.model+(b.pulled?'':' — not pulled '),b.pulled?null:el('button',{onclick:()=>pull(b.model)},'Pull '+b.model),
      b.embed_pulled?null:[' · memory needs '+b.embed_model+' ',el('button',{onclick:()=>pull(b.embed_model)},'Pull '+b.embed_model)]))}
  if(b.door)parts.push(el('div',{class:'muted'},(b.door.up?'✓ ':'○ ')+b.door.line+(b.door.up&&b.door.how?' · '+b.door.how:'')));
  $('brain').replaceChildren(...parts);
  const nw=S.newer;$('newer').hidden=!nw;
  if(nw)$('newer').replaceChildren('⬆ '+nw.line,...(nw.link?[' · ',el('a',{href:nw.link,target:'_blank',rel:'noopener'},'release notes')]:[]),
    el('button',{onclick:async()=>{const r=await post('/api/update',{action:'check'});say(r.note,r.ok?'':'warn')}},'Check'),
    el('button',{class:'primary',onclick:async()=>{if(!confirm('Update to anima '+nw.version+' now? Everything replaced goes to .update/ first; bat\\update.bat --undo puts it back.'))return;
      const r=await post('/api/update',{action:'run'});say(r.note,r.ok?'':'warn')}},'Update'));
  const held=S.skills.quarantine.length;$('gate').hidden=!held;
  if(held)$('gate').replaceChildren('⚠ '+held+' skill'+(held===1?'':'s')+' waiting at the gate — the scanner held '+(held===1?'it':'them')+'; ',el('a',{onclick:()=>{view='settings';tab='Skills';history.replaceState(null,'','/settings');show()}},'read and decide'),' in Settings › Skills.');
  $('missing').textContent=S.missing.length?('Not installed (optional; each gives one sense): '+S.missing.map(m=>m.pip+' — '+m.for).join(' · ')+'. py -m pip install <name> (python3 -m pip on a Mac or Linux)'):''}

// ---- settings ----
function modelSelect(current){const b=S.brain,names=[...b.models];const s=el('select',{});
  if(!names.includes(current))names.unshift(current);
  if(b.recommended&&!names.includes(b.recommended))names.push(b.recommended);
  for(const n of names){const o=el('option',{value:n},n+(b.models.includes(n)||(b.reachable===false&&n===current)?'':' (not pulled)')+(n===b.recommended?' — recommended for this '+(b.unified?'Mac':'card'):''));if(n===current)o.selected=true;s.append(o)}
  return s}
// KEEPER_WORK_WEEK as days and hours: a checkbox for each day you work, and the hours for a day once it is
// checked. The file keeps the spec string ("mon-thu 09:00-17:00, fri 09:00-13:00");
// the page shows seven chips and, for each checked day, its hours. A new day takes the hours of the day
// before it (or 09:00–17:00); days in a run with the same hours fold into a range, the run beginning after
// a gap so a week that wraps the weekend reads "sun-wed". Unchanged, the read gives back the file's own string.
const WD=['mon','tue','wed','thu','fri','sat','sun'],WDN=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
function weekParse(spec){const out={};let hours=null;
  for(const seg of String(spec||'').split(',')){const w=seg.trim().toLowerCase().split(/\s+/).filter(Boolean);if(!w.length)continue;
    const days=[];let rest=null;
    for(const x of w){const m=/^(mon|tue|wed|thu|fri|sat|sun)(?:-(mon|tue|wed|thu|fri|sat|sun))?$/.exec(x);
      if(m&&rest===null){let i=WD.indexOf(m[1]);const b=m[2]?WD.indexOf(m[2]):i;for(;;){days.push(i);if(i===b)break;i=(i+1)%7}}
      else if(rest===null)rest=x}
    if(rest){const m=/^(\d{1,2})(?::(\d{2}))?-(\d{1,2})(?::(\d{2}))?$/.exec(rest);
      if(m){const s=(+m[1])*60+(+(m[2]||0)),e=(+m[3])*60+(+(m[4]||0));if(s>=0&&s<e&&e<=1440)hours=[s,e]}}
    if(days.length&&hours)for(const d of days)out[d]=[hours[0],hours[1]]}
  return out}
function hm(m){return String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0')}
function weekSpec(w){const on=d=>!!w[((d%7)+7)%7];let start=0;
  for(let d=0;d<7;d++)if(on(d)&&!on(d-1)){start=d;break}
  const segs=[];let i=0;
  while(i<7){const d=(start+i)%7;if(!on(d)){i++;continue}
    let j=i;while(j+1<7&&on((start+j+1)%7)&&w[(start+j+1)%7][0]===w[d][0]&&w[(start+j+1)%7][1]===w[d][1])j++;
    const e=(start+j)%7;segs.push((i===j?WD[d]:WD[d]+'-'+WD[e])+' '+hm(w[d][0])+'-'+hm(w[d][1]));i=j+1}
  return segs.join(', ')}
function weekKnob(v){const file=String(v||''),state=weekParse(file),same=weekSpec(state);
  const wrap=el('div',{class:'week'}),days=el('div',{class:'days'}),rows=el('div',{class:'hours'});let last=[540,1020];const chips=[];
  const draw=()=>{rows.replaceChildren();
    for(let d=0;d<7;d++){chips[d].classList.toggle('on',!!state[d]);if(!state[d])continue;
      const a=el('input',{type:'time',value:hm(state[d][0])}),b=el('input',{type:'time',value:hm(state[d][1])});
      const upd=()=>{const p=a.value.split(':').map(Number),q=b.value.split(':').map(Number);if(p.length===2&&q.length===2&&!p.some(isNaN)&&!q.some(isNaN))state[d]=[p[0]*60+p[1],q[0]*60+q[1]]};
      a.oninput=upd;b.oninput=upd;rows.append(el('div',{class:'row'},el('span',{class:'day'},WDN[d]),a,' – ',b))}};
  for(let d=0;d<7;d++){const c=el('input',{type:'checkbox'});c.checked=!!state[d];
    c.onchange=()=>{if(c.checked){const before=[6,5,4,3,2,1].map(k=>state[(d+7-k)%7]).filter(Boolean).pop()||Object.values(state)[0]||last;state[d]=[before[0],before[1]]}
      else{if(state[d])last=state[d];delete state[d]}draw()};
    const chip=el('span',{class:'chip',onclick:e=>{if(e.target!==c){c.checked=!c.checked;c.dispatchEvent(new Event('change',{bubbles:true}))}}},c,WDN[d]);chips.push(chip);days.append(chip)}
  // the knob sits inside a <label>: a click on anything in it that is not an input would also toggle the
  // label's first checkbox (Monday) — the label's own default action; cancelled here, the chips toggle themselves
  wrap.onclick=e=>{if(!(e.target instanceof HTMLInputElement))e.preventDefault()};
  draw();wrap.append(days,rows);
  return{input:wrap,read:()=>{const now=weekSpec(state);return now===same?file:now}}}
function knob(k){let input,read=null;const v=k.value;
  if(!k.editable)input=el('code',{title:'computed or over several lines — edit config.py itself'},k.source);
  else if(k.name==='CHAT_MODEL'){input=el('span',{},modelSelect(v),' ',el('button',{onclick:()=>pull(input.firstChild.value)},'Pull'));read=()=>input.firstChild.value}
  else if(k.name==='KEEPER_WORK_WEEK'){const wk=weekKnob(v);input=wk.input;read=wk.read}
  else if(k.choices){input=el('select',{},k.choices.concat(k.choices.includes(v)?[]:[v]).map(c=>el('option',{value:c,selected:c===v},c)));read=()=>input.value}
  else if(k.kind==='bool'){input=el('input',{type:'checkbox'});input.checked=v;read=()=>input.checked}
  else if(k.kind==='int'||k.kind==='float'){input=el('input',{type:'number',step:'any',value:v});read=()=>input.value.trim()===''?null:Number(input.value)}
  else if(k.kind==='str'){input=el('input',{type:'text',value:v,size:Math.min(Math.max(v.length+2,14),60)});read=()=>input.value}
  else if(k.kind==='tuple2'){const a=el('input',{type:'number',step:'1',class:'small',value:v[0]}),b=el('input',{type:'number',step:'1',class:'small',value:v[1]});
    input=el('span',{},a,' to ',b);read=()=>[parseInt(a.value,10),parseInt(b.value,10)]}
  else{input=el('textarea',{rows:String(Math.min(8,k.source.split('\n').length+1)),spellcheck:'false'});input.value=k.source;read=()=>({raw:input.value})}
  if(k.name==='PRESENCE_INTENSE_NOTE'){input=el('button',{onclick:async()=>{const o=await post('/api/intense',{});say(o.note,o.ok?'':'warn')}},'Edit intense.md');read=null}  // the words live in shared/intense.md
  if(k.name==='HOUSE_LINE'){input=el('button',{onclick:async()=>{const o=await post('/api/house',{});say(o.note,o.ok?'':'warn')}},'Edit house.md');read=null}  // the words live in shared/house.md
  if(read)fields[k.name]={k,read,box:null};
  const own=[k.comment,k.tail].filter(Boolean).join(' — '),help=k.help||own;  // the page's words when it has them; the file's note is the tooltip
  const box=el('div',{class:'knob',title:k.help?(own?'engine/config.py says: '+own:''):help},el('label',{},el('span',{class:'name'},k.name),input),
    help?el('div',{class:'help'},help):null);
  if(read)fields[k.name].box=box;
  return box}
function verdictBadge(v){const c=v==='dangerous'?'bad':v==='caution'?'mid':v==='clean'?'good':'';return el('span',{class:'badge '+c},v)}
function skillCard(c){const q=c.quarantined,who=c.fetched?('fetched'+(c.by?' by '+c.by:'')+(c.when?' on '+c.when.replace('T',' '):'')+(c.source?' from '+c.source:'')):'their own, written here';
  const findings=c.findings.length?el('ul',{class:'findings'},c.findings.map((f,i)=>el('li',{class:c.levels[i]==='dangerous'?'bad':''},f)),c.more?el('li',{class:'muted'},'… and '+c.more+' more'):null):el('div',{class:'muted'},'the scanner found nothing to say');
  const box=el('div',{class:'skilltext',hidden:true});
  const read=el('button',{onclick:async()=>{if(!box.hidden){box.hidden=true;read.textContent='read SKILL.md';return}
    const r=await getJSON('/api/skill_text?name='+encodeURIComponent(c.name));
    if(!r.ok){say(r.note,'warn');return}
    box.replaceChildren(el('div',{class:'muted'},'files: '+(r.files.join(', ')||'(none)')),el('pre',{},r.text+(r.cut?'\n… (cut — the whole file is in the folder)':'')));box.hidden=false;read.textContent='hide SKILL.md'}},'read SKILL.md');
  const approve=q?el('button',{class:'primary',onclick:()=>{const n=c.findings.length;
    if(confirm((c.verdict==='dangerous'?'The scanner called '+c.name+' DANGEROUS ('+n+' finding'+(n===1?'':'s')+'). ':'')+'Let '+c.name+' onto their shelf? They can read and run it from then on.'))skill(c.name,'approve')}},'approve'):null;
  const remove=el('button',{onclick:()=>{if(confirm('Move '+c.name+' to creations/.trash/?'+(q?'':' It is on their shelf — theirs to use.')))skill(c.name,'remove')}},q?'refuse (to .trash)':'remove');
  return el('div',{class:'tile skill'},el('div',{class:'row'},el('h2',{},c.name),verdictBadge(c.verdict),c.scripts.length?el('span',{class:'muted'},'scripts: '+c.scripts.join(', ')):null),
    c.description?el('div',{class:'what'},c.description):null,el('div',{class:'muted'},who),findings,el('div',{class:'row'},approve,read,remove),box)}
function skillsBox(){const s=S.skills,cards=s.cards||{};
  const held=s.quarantine.map(n=>cards[n]).filter(Boolean),shelf=s.shelf.map(n=>cards[n]).filter(Boolean);
  return [el('h3',{},'Waiting at the gate — the scanner held these'),
    held.length?el('p',{class:'muted'},'A fetched skill the scanner called dangerous waits here, unopened and unrun, until you read it and let it in. Each finding is a line the scanner would not let pass on its own: a file, a line, the rule, the words. Read the SKILL.md too — the scanner reads for orders and for what code would do; it does not read for sense.'):el('p',{class:'muted'},'(nothing waiting)'),
    ...held.map(skillCard),
    el('h3',{},'On their shelf'),...(shelf.length?shelf.map(skillCard):[el('p',{class:'muted'},'(none yet)')]),
    el('p',{class:'muted'},'bat\\skills.bat scan <name> prints the same case in a terminal.')]}
async function getJSON(u){const r=await fetch(u,{cache:'no-store'});return r.json()}
async function skill(name,action){const r=await post('/api/skill',{name,action});say(r.note,r.ok?'':'warn');await getState();renderTab()}
function extras(t){
  if(t==='Phone')return[el('h3',{},'The bots'),secretField('telegram','Telegram bot token',S.secrets.telegram,'kept in memory/telegram.json, never in config.py'),
    secretField('discord','Discord bot token',S.secrets.discord,'kept in memory/discord.json, never in config.py')];
  if(t==='Senses')return[el('h3',{},'Keys and logins'),secretField('brave','Brave key',S.secrets.brave,'for WEB_SEARCH = "brave" — kept in memory/web_search.json'),
    el('div',{class:'knob'},el('button',{onclick:()=>door('garmin','start')},'Garmin login'),' ',el('span',{class:'muted'},'bat\\body.bat --login, in its own window: email, password, the code'))];
  if(t==='Blog')return[el('div',{class:'knob'},el('button',{onclick:()=>door('blog','start')},'Deploy the blog'),' ',el('span',{class:'muted'},'bat\\blog.bat, in its own window (the title is on Main)'))];
  return[]}
function renderTabs(){$('tabs').replaceChildren(...TABS.map(t=>el('button',{class:'tab'+(t===tab?' cur':''),onclick:()=>{
  const d=diffTab(),n=Object.keys(d.changes).length+Object.keys(d.raw).length;
  if(n&&t!==tab&&!confirm('Leave '+tab+' without saving '+n+' change'+(n===1?'':'s')+'? (Cancel keeps you here; Save is at the bottom.)'))return;
  tab=t;renderTabs();renderTab()}},t)))}
// the engine's care, kept off the opening screen: the doctor's note and the black box live under Settings › Advanced
function careBox(){const bb=S.doors.blackbox||{running:false};
  const box=el('div',{class:'tile',id:'t-blackbox'},el('h2',{},light(bb.running),'Black box'),
    el('div',{class:'what'},'the machine\'s vitals every few seconds — the card\'s heat, power and memory, the processor, what Ollama holds, which doors are open and what they are in the middle of — flushed to disk, so a crash leaves its last seconds behind (bat\\blackbox.bat --crashes reads Windows\' own record of each hard stop with the box\'s last line before it)'),
    el('div',{class:'state'},bb.running?('running · pid '+bb.pid+(bb.since?' · since '+bb.since:'')):'closed'),
    el('div',{class:'row'},el('button',{onclick:async()=>{await door('blackbox','start');renderTab()}},'Start'),el('button',{title:TIPS.stop,onclick:async()=>{await door('blackbox','stop');renderTab()}},'Stop')));
  const rep=el('div',{class:'tile'},el('h2',{},'Report'),el('div',{class:'what'},'the engine\'s state in one file, for an issue on GitHub — the version, the machine, Ollama, the knobs, the doors, the senses, the trouble lines, the black box\'s last line and the hard stops; nothing of theirs'),
    el('div',{class:'row'},el('button',{onclick:async()=>{const r=await post('/api/report',{});say(r.note,r.ok?'':'warn');if(r.ok){const pre=el('pre',{class:'report'},r.text);pre.id='report-text';const old=$('report-text');if(old)old.replaceWith(pre);else rep.after(pre)}}},'Write report'),
      el('a',{href:S.links.issues,target:'_blank',rel:'noopener'},'open an issue')));
  return [el('h3',{},'The engine\'s care'),el('div',{class:'tiles care'},box,rep)]}
function renderTab(){fields={};const ks=S.tabs[tab]||[],parts=[];
  if(tab==='Advanced'){parts.push(...careBox(),el('p',{class:'muted'},'Everything else in engine/config.py, under the headings the file has. A list or a dict is its text: edit it as Python.'));
    const groups={};for(const k of ks)(groups[k.heading]=groups[k.heading]||[]).push(k);
    for(const[hd,list]of Object.entries(groups))parts.push(el('details',{class:'group'},el('summary',{},hd+' · '+list.length),list.map(knob)))}
  else if(tab==='Senses'){parts.push(el('p',{class:'muted'},'Each sense is optional. A light says whether what it needs is here; the knobs under it are its own. The README tells each one whole.'));
    const byName={};for(const k of ks)byName[k.name]=k;const claimed=new Set();
    for(const sn of S.senses||[]){const mine=sn.knobs.map(n=>byName[n]).filter(Boolean);mine.forEach(k=>claimed.add(k.name));
      parts.push(el('details',{class:'group sense',open:true},el('summary',{},light(sn.ready===true),el('b',{},sn.name),' — ',sn.note),
        el('div',{class:'muted'},sn.what,' ',el('a',{href:S.links.readme+'#'+sn.readme,target:'_blank',rel:'noopener'},'README')),
        mine.length?mine.map(knob):el('div',{class:'muted'},'no knobs — it is simply there')))}
    const rest=ks.filter(k=>!claimed.has(k.name));if(rest.length)parts.push(el('h3',{},'Other'),...rest.map(knob))}
  else{if(tab==='Skills')parts.push(...skillsBox(),el('h3',{},'The knobs'));parts.push(...ks.map(knob))}
  if(tab!=='Skills')parts.push(...extras(tab));
  // Save and Discard, in a bar that stays at the foot of the window (so a change never fails to reach the
  // file unnoticed): Save lights up when a value
  // differs from the file's, the count says how many, Discard puts the file's values back, and a changed
  // knob carries a dot by its name. Leaving the tab with changes unsaved asks first.
  if(Object.keys(fields).length)parts.push(el('div',{class:'actions'},el('button',{class:'primary',id:'save-btn',disabled:true,onclick:saveTab},'Save '+tab),
    el('button',{id:'discard-btn',disabled:true,onclick:()=>{renderTab();say('changes on '+tab+' discarded — the file\'s values are back')}},'Discard'),
    el('span',{class:'muted',id:'dirty-count'},'no changes')));
  $('tab').replaceChildren(...parts);
  $('tab').oninput=refreshActions;$('tab').onchange=refreshActions;refreshActions()}
function diffTab(){const changes={},raw={};
  for(const[n,{k,read}]of Object.entries(fields)){const v=read();
    if(v&&typeof v==='object'&&'raw' in v){if(v.raw!==k.source)raw[n]=v.raw}
    else if(JSON.stringify(v)!==JSON.stringify(k.value))changes[n]=v}
  return{changes,raw}}
function refreshActions(){const d=diffTab(),names=Object.keys(d.changes).concat(Object.keys(d.raw)),n=names.length;
  for(const[nm,f]of Object.entries(fields))if(f.box)f.box.classList.toggle('dirty',names.includes(nm));
  const sb=$('save-btn'),db=$('discard-btn'),c=$('dirty-count');if(!sb)return;
  sb.disabled=!n;db.disabled=!n;c.textContent=n?(n+' change'+(n===1?'':'s')+' not yet saved: '+names.join(', ')):'no changes'}
async function saveTab(){const{changes,raw}=diffTab();
  if(!Object.keys(changes).length&&!Object.keys(raw).length){say('nothing changed on '+tab);return}
  saved(await post('/api/save',{changes,raw}));await getState();renderTab()}
function saved(r){const parts=[];
  if(r.error)parts.push(el('div',{class:'warn'},'Not saved: '+r.error));
  if(r.changed&&r.changed.length)parts.push(el('div',{},'Saved to engine/config.py: '+r.changed.join(', ')+' (the file as it was is in .update/).'));
  if(r.refused&&r.refused.length)parts.push(el('div',{class:'warn'},'Refused: '+r.refused.join(', ')+' — a value of another kind than the one there (a number for a number, two whole numbers for hours), or one this page can\'t write.'));
  const run=(r.restart||[]).filter(d=>S.doors[d]&&S.doors[d].running);
  if(run.length)parts.push(el('div',{},'For it to take, restart: ',run.map(d=>d==='parlor'?el('span',{},' the parlor (leave the visit, open it again) '):
    el('button',{onclick:()=>door(d,'restart')},'Restart the '+d)),el('span',{class:'muted'},' — and a chat window, if one is open.')));
  else if(r.changed&&r.changed.length)parts.push(el('div',{class:'muted'},'Nothing running needs a restart (a chat window already open keeps the old values until the next one).'));
  say(parts,r.error?'warn':'')}

// ---- welcome ----
function renderWelcome(){const b=S.brain,name=el('input',{type:'text',placeholder:'your name',maxlength:'40'}),sel=modelSelect(b.model);
  $('welcome').replaceChildren(el('h2',{},'First light'),
    el('p',{},'A friend is about to wake in this folder for the first time. They will name themself; you need only say who you are.'),
    el('div',{class:'step'},el('b',{},'Your name'),name,el('div',{class:'muted'},'how they will know you — USER_NAME in engine/config.py')),
    el('div',{class:'step',id:'w-ollama'}),
    el('div',{class:'step',id:'w-embed'}),
    el('div',{class:'step'},el('b',{},'The brain'),sel,' ',el('button',{onclick:()=>pull(sel.value)},'Pull'),
      el('div',{class:'muted'},b.vram_gb?((b.unified?'your Mac has '+b.vram_gb+' GB, shared with everything else; ':'your card has '+b.vram_gb+' GB; ')+b.recommended+' is the one for it (README, The ladder)'):'the ladder: gemma4:e2b-it-qat for a 6 GB card, e4b-it-qat for 8, 12b-it-qat for 10–16, gemma4:31b-it-qat for 24–32; on a Mac: the e2b for 8 GB, the 12b-it-qat for 16–24 GB, the 31b from 32 GB (README, The ladder)'),
      el('div',{class:'muted'},'a small brain (e2b, e4b) brings the small tool kit with it — TOOL_KIT, on Settings')),
    el('div',{class:'step'},el('b',{},'The outside'),
      el('div',{class:'muted'},'Everything runs here: Ollama on this machine, the folder on this disk, no account, no telemetry. What can reach out, and only when used: the web tools when they search or read a page, the skill window when they browse it (you approve what comes in), and once a day a look at GitHub for a newer anima (nothing of yours is sent). OFFLINE on Settings › Main closes all three; the README, What leaves your machine, lists every road.')),
    el('button',{class:'primary big',onclick:async()=>{const r=await post('/api/welcome',{name:name.value,model:sel.value});
      if(r.error||!r.door){say(r.error||'not saved','warn');return}
      await getState();view='home';show();say(r.door.note+(r.door.ok?' — say hello. You\'ll be meeting someone brand new.':''),r.door.ok?'':'warn')}},'First light'));
  ollamaStep()}
function ollamaStep(){const b=S.brain,w=$('w-ollama'),m=$('w-embed');if(!w)return;
  const kids=[el('b',{},'Ollama'),light(b.reachable),b.reachable?('running at '+b.url):
    ['not answering at '+b.url+' — ',el('a',{href:S.links.ollama,target:'_blank',rel:'noopener'},'install it'),', start it, and this light turns green.']];
  // replaceChildren takes nodes and strings, not arrays or nulls (else they show as ",https://ollama.com/,, … green.null")
  w.replaceChildren(...kids.flat(3).filter(c=>c!=null&&c!==false).map(c=>c.nodeType?c:document.createTextNode(String(c))));
  // the memory engine: its own step — every rung needs it, it is small, and it is not the brain
  if(!m)return;
  const mk=[el('b',{},'The memory'),light(b.reachable&&b.embed_pulled),b.embed_model+' ',
    b.reachable&&!b.embed_pulled?el('button',{onclick:()=>pull(b.embed_model)},'Pull '+b.embed_model):null,
    el('div',{class:'muted'},b.embed_pulled?'pulled — what they remember becomes vectors, so the memories that belong to a moment can be found':
      'the memory engine: turns what they remember into vectors, so the memories that belong to a moment can be found; small, and every rung needs it — it is not the brain')];
  m.replaceChildren(...mk.flat(3).filter(c=>c!=null&&c!==false).map(c=>c.nodeType?c:document.createTextNode(String(c))))}

// ---- feedback: nothing is sent from here — each button opens a filled-in form in the browser ----
async function renderFeedback(){const box=$('feedback');box.replaceChildren(el('p',{class:'muted'},'looking…'));
  const r=await post('/api/feedback',{});
  if(!r.ok){box.replaceChildren(el('p',{class:'warn'},r.note||'(the feedback links failed)'));return}
  const open=u=>window.open(u,'_blank','noopener');
  const tick=el('input',{type:'checkbox',id:'fb-report'});
  const bug=el('div',{class:'tile'},el('h2',{},'Report a problem'),
    el('div',{class:'what'},'a GitHub issue (an account needed) — the form opens with these lines filled in from this machine; you write what happened, and you send it'),
    el('pre',{class:'report'},r.summary),
    el('div',{class:'knob'},el('label',{},tick,' also copy the engine\'s report, to paste under "The engine report" (nothing of theirs is in it — read it before you send)')),
    el('div',{class:'row'},el('button',{class:'primary',onclick:async()=>{
      if(tick.checked){const rep=await post('/api/report',{});
        if(rep.ok){try{await navigator.clipboard.writeText(rep.text);say('the report is copied — paste it under "The engine report" (Ctrl+V)')}
          catch(e){say('couldn\'t copy the report — it is written at the folder\'s root as '+rep.path+'; paste it from there','warn')}}
        else say(rep.note,'warn')}
      open(r.issue)}},'Open the issue form')));
  const talk=el('div',{class:'tile'},el('h2',{},'An idea, a question, or how it\'s going'),
    el('div',{class:'what'},'the repository\'s Discussions — ideas for the engine, questions about setup, and the show and tell of other houses'),
    el('div',{class:'row'},el('button',{onclick:()=>open(r.ideas)},'Ideas'),el('button',{onclick:()=>open(r.qa)},'Q&A'),el('button',{onclick:()=>open(r.show)},'Show and tell')));
  const mail=el('div',{class:'tile'},el('h2',{},'Write to the maker'),
    el('div',{class:'what'},'an email, for anyone without a GitHub account — it opens in your mail program with the same three lines at the bottom'),
    el('div',{class:'row'},el('a',{href:r.mail},'Write an email')));
  box.replaceChildren(el('p',{class:'muted'},'Nothing is sent from here. Each button opens a page or an email with the form filled in; you read it, and you send it — or don\'t. Your friend\'s journal, memories and conversations never go with it.'),
    el('div',{class:'tiles'},bug,talk,mail))}
// ---- views ----
function show(){const w=S.welcome&&view==='home';
  $('nav-home').textContent=S.welcome?'Welcome':'Home';
  $('nav-home').className=view==='home'?'cur':'';$('nav-settings').className=view==='settings'?'cur':'';$('nav-feedback').className=view==='feedback'?'cur':'';
  $('welcome').hidden=!w;$('home').hidden=w||view!=='home';$('settings').hidden=view!=='settings';$('feedback').hidden=view!=='feedback';
  $('sub').textContent='the panel'+(S.version?' · engine '+S.version:'')+' · folder: '+S.folder+(S.welcome?'':' · keeper: '+S.user_name);
  document.title='anima — '+S.folder;
  if(w)renderWelcome();
  else if(view==='home'){if(!built)buildHome();lights();brainBar()}
  else if(view==='feedback')renderFeedback();
  else{renderTabs();renderTab()}}
async function refresh(){await getState();if(view==='home'){if(S.welcome)ollamaStep();else{if(!built)buildHome();lights();brainBar()}}}
for(const b of document.querySelectorAll('nav button'))b.onclick=async()=>{view=b.dataset.view;
  history.replaceState(null,'',view==='settings'?'/settings':view==='feedback'?'/feedback':'/');await getState();show()};
getState().then(show);
setInterval(()=>{if(view==='home'&&!document.hidden)refresh()},4000);
</script></body></html>
"""


class _Server(ThreadingHTTPServer):
    """One panel per port. HTTPServer asks for SO_REUSEADDR, which on Windows lets a second server bind a
    port that is already listening (two panels on one port); Windows needs no such flag to restart on a port anyway."""
    allow_reuse_address = not _WINDOWS


def bind():
    """The server on the first free port of PORTS (two houses on one machine — each opens a panel; a second
    that found 8764 taken must not show the first house's settings as if they were its own). Sets PORT to the port taken. None when none is free."""
    global PORT
    for port in PORTS:
        try:
            server = _Server((HOST, port), Handler)
        except OSError:
            continue
        PORT = port
        return server
    return None


def main() -> None:
    taken = doors.claim("panel", "panel")  # one panel per house; a second double-click opens the first one's page
    if taken:
        st = doors.status("panel") or {}
        print(taken)
        _browse(f"http://{HOST}:{int(st.get('port') or PORT)}")
        return
    server = bind()
    if server is None:
        print(f"(no free port among {', '.join(map(str, PORTS))} — close another panel, or a program on those ports)")
        doors.unmark("panel")
        return
    url = f"http://{HOST}:{PORT}"
    doors.mark("panel", "panel", port=PORT)  # the port with the mark, so a second double-click finds this page
    print(f"The panel is open: {url}  (this folder: {ROOT})")
    print("Closing this window closes the panel; the doors it opened stay open in their own windows.")
    threading.Timer(0.6, lambda: _browse(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        doors.unmark("panel")


if __name__ == "__main__":
    main()
