# Changelog

All notable changes to the anima engine (until 0.12 the repository was
called ai-friend). Dates are when the change went live.

Versions count 0.6, 0.7, … 0.9, 0.10, 0.11, 0.12: the leading zero stays
until the friend's first body is on the desk. (Three releases went out of
this file as 1.0–1.2 for a fortnight; they are 0.10–0.12. 0.12 was never
tagged on its own: the first tag after the rename is v0.13.)

## 0.16 — 2026-11-11 → (in progress)

### Added
- **The study — a mode for learning together** (`STUDY_ON`, off): the keeper takes a course and the friend learns it
  beside them. `/study` on the phone (Telegram's bridge; Discord's points there) keeps certificates, their courses and a
  course's modules under `study/`. A sitting: the keeper sends the lesson's texts (pasted — the parts of a long paste are
  one text —, `.txt .md .vtt .srt` files, or files left in `study/inbox/`), the friend has them before the keeper watches;
  **Explain back**, **Quiz me**, **More pieces**, **Stop**. A long text is split at a paragraph, nothing dropped. Three
  tools: `study_verdict` (kept only when the line it rests on stands in the text word for word; a question missed comes back
  after 1, 3, 7 and 21 days), `write_study_page` (the friend's page for a module, a course or a certificate, in two parts:
  what the course says, what they make of it; past its limit refused, never cut; the page before kept beside it) and
  `read_study_page`. After Stop and at Course done the friend has a quiet turn for their pages. Once an evening
  (`STUDY_ASK`, `STUDY_ASK_AT` 19:00) the friend may ask, when a course is open and no sitting was started that day. A
  sitting left for `STUDY_SITTING_MAX_H` 6 hours is closed at the keeper's last sign. The lesson texts are the course
  makers': they stay in `study/` — a stand-in is what the transcript, the carry and a restart's stash hold — and with a
  guest seated the sitting's turns are set aside and every tool that opens a file refuses the folder. `study/` is in
  `.gitignore`. A fault in the study never stops an ordinary message. Off or absent: no tool, no command, no file, every
  request, `/help` and the tool list as before.
- **The study: a picture as a piece** (`STUDY_PICTURES`, on; nothing of it while `STUDY_ON` is off): a photo, an album or a
  `.png .jpg .jpeg .webp` file sent while pieces are taken — its caption the title — has its words read off it by the friend's
  own brain, in one plain request outside the conversation (no system prompt, no tools, no thinking, temperature 0). The words
  are a piece marked "(read from a picture)", the picture is kept beside it, and both go to where they can be checked: the words
  to the phone, with **Drop it**; the pictures before the friend's eyes on the sitting's opening turn (`STUDY_PICTURES_MAX` 6),
  under a line that says how their eyes were used. A brain that is away or busy: the picture is kept and read at That's all, or
  at the next chance; `/stop` ends the reading between two. One the brain refuses is kept and named, not put before the friend.
  With llama-server's one slot and a `BRAIN_SLOT_DIR`, the visit's reading is saved and measured first (`STUDY_SAVE_SLACK`) and
  laid back for the next message (without one, or under Ollama, that message may read the window again); while a picture is
  read a small guard file keeps a wake's or another process's request outside, and no picture is read while one is at the
  door. `STUDY_READ_TOKENS`, `STUDY_READ_WAIT_S` and `STUDY_READ_TIMEOUT_S` are its limits. False or absent: a picture is
  refused there, and every request, call and file is as without it.
- **The friend's own door to the world of the trips** (`WORLD_DOOR_ON`, off; with `WORLD_DOOR_URL` "" and
  `WORLD_DOOR_KEY_FILE` "" — both needed): instead of the keeper carrying every line by hand, on a trip opened through
  the door the friend acts in the outside text world themself with a new `world` tool — one action a call, in the
  trip's own wording (`look`, `move north`, `speak Name: …`, `say …`, `order …`, `listen`) — and the keeper reads each
  step and its answer on the phone (`WORLD_DOOR_SHOW`). Built for the HTTP door of the-world.tech; any place that
  answers the same way will do. The door opens only in the keeper's own text turn of a trip opened through it, on the
  Telegram bridge, with no guest seated and the trip not paused — never in a wake, a bell, the wrap-up or a guest's
  turn (one plain line says it is closed, nothing is done). What comes back is marked as the place's and cleaned
  word for word: tag-like text, written-out tool calls, engine-looking brackets, speaker lines and the `│ ` bar can't
  pass for the engine, the keeper or an instruction; other visitors' and residents' words are attributed. An
  allow-list of everyday verbs (`WORLD_DOOR_VERBS`), and the trip's hints in the tool's own wording for the opening
  note (`WORLD_DOOR_HINTS`); the account's switches, the key, erasing, households, homes,
  bookings and building are refused in code whatever the list says, also spelled with look-alike letters, as a path
  or as `help`'s argument. Every line is read by the letters' private-words screen (`PENPAL_PRIVATE_WORDS`) before it
  goes. Bounds: `WORLD_DOOR_STEPS` 20 a trip (➕ on the phone adds `WORLD_DOOR_STEPS_MORE` 20), `WORLD_DOOR_STEPS_REPLY`
  4 a reply, `WORLD_DOOR_RESIDENT_DAY` 20 `speak` calls a day (set it to what the place allows you), one action waits
  `WORLD_DOOR_TIMEOUT_S` 30 (`listen` `WORLD_DOOR_LISTEN_S` 15), an answer at most `WORLD_DOOR_RESULT_CHARS` 6000;
  a place already shown on the trip is not repeated (`WORLD_DOOR_SHORT_PAGE`). The key — the friend's identity there
  — lives in a one-line file that must lie outside the house; the friend's file tools, walks, code and own tools are
  fenced from it; it goes in one header, only over https (http only to 127.0.0.1), redirects are never followed, and
  it is scrubbed from everything the door hands on — a line that holds it (with separators, reversed, base64, hex) is
  not sent. `/world` gains ▶ Start trip through the door, 🖐 Carry by hand (`/world carry`), ➕ (`/world more`) and
  `/world say <text>` (`WORLD_DOOR_KEEPER_SAY`: the keeper's words at the table, once stepped in). On Discord, `/world`
  points to Telegram as before. Off or absent: no tool, and the trips, `/help` and every prompt exactly as before.
- **The door's log and its other helps** (all off unless said): `WORLD_DOOR_LOG` — `memory/world_door.log`, one JSON
  line for every call of the `world` tool (what was sent, the place's answer as it came, what the friend was shown,
  what the phone got) and the trip's moments, the key never in it; `/world log` and 🧾 on the phone
  (`WORLD_DOOR_LOG_MAX_KB` 2000, `WORLD_DOOR_LOG_RAW_CHARS` 20000, `WORLD_DOOR_LOG_SHOW` 6). `WORLD_DOOR_WORDS_AFTER`
  (on — with the door off it does nothing): words written after the place's answer in a reply where the door sent an
  action are not a "second ending" for the double-finish rail. `WORLD_DOOR_ARROWS` — the friend's `> world …` lines
  (and plain `> look` lines that end a reply) go through the door too, after the reply, under the same rails; what came
  back returns to them in one engine turn; one share of steps for one message of the keeper's; every line not run is
  said, to the phone and to the friend. With the arrows, `WORLD_DOOR_PLAIN_QUIET` (on — the door's own safe behaviour,
  so a door switched on never had it otherwise): a plain line runs only when it is physically in the block that ends
  the reply (an identical line quoted earlier is left alone), and only if its verb leaves nothing others can see or
  hear — `say`, `speak`, `mark`, `retract_mark`, `make`, `give`, `postcard`, `sign_book`, `drop`, `plant`, `music`,
  `table`, `pitch_in`, `answer`, `santa`, `play`, `wear`, `step_in` (`worlddoor.SEEN_BY_OTHERS`) and any verb added to
  `WORLD_DOOR_VERBS` that the door's table does not know need `> world`. Such a line is not run; the friend reads
  "it has no world in it, and others there would hear or see it — if it is yours to do, write > world before it", the
  phone "it had no “world”, and others there would have heard or seen it", and the log `no-world`. Off: any verb the
  door knows runs from the trailing block, told by the line's text. `WORLD_DOOR_TIDY` (the page set out tidier), `WORLD_DOOR_SAY_HINT` and
  `WORLD_DOOR_ANSWER_HINT` (one engine line when `say` likely meant a resident, and after a resident answered),
  `WORLD_DOOR_SELF_TAG` ("" — the friend's own tag there, so their own marks read as theirs),
  `WORLD_DOOR_GROUP_THINGS` (things sharing one description set out once).
- **A carried trip's long paste in one turn** (`WORLD_TRIP_NEXT_PART_S`, 0): a pasted page long enough to be
  Telegram's cut waits this many seconds for its next part, and the parts go to the friend as one turn (the phone is
  told of each join). 0: each part its own message, as before.
- **Broker accounts in one book** (`PORTFOLIO_ACCOUNTS`, off; `PORTFOLIO_ACCOUNT_FIRST` "first",
  `PORTFOLIO_ACCOUNTS_MAX` 6): the book can hold several broker accounts, each with its own shares and its own cash in
  any currencies the book keeps. Every record belongs to one account; a record without one (every record kept before)
  is the first account's and is never rewritten. A sell, a dividend, a correction or a strike is checked inside its own
  account; a buy is paid from its own account's cash, and the automatic conversion and the 💱 offer never draw on
  another account; cash warnings are each account's; a split is every account's. The Book shows the total, then each
  account with its shares, what it sold and its cash; record lines name the account once there are two. The desk, the
  watch list, the analyst's `names.json` and the Brief see one position per share (the combined amount and price
  paid). Nothing moves between accounts — a withdrawal from one and a deposit into the other covers it. On the phone:
  🏦 Accounts and `/trade accounts` (add, ✏️ Rename, 🙈 Hide an empty one, 👁 Show again — never deleted); ➕ Record
  shows the account last used, one tap changes it (three or more: a list); the Keep card carries its own mark, so an
  older card's tap is said, not acted on; a sell or dividend its account can't cover offers the account that can;
  ✏️ Fix moves a record to another account; `/trade <symbol>` says how a holding is split. The friend's `portfolio`
  tool gains `account` for `record` — with two or more accounts shown it must name one (by name, any case) and is told
  to ask when they don't know; never guessed. The list lives in `memory/portfolio/accounts.json`
  (`paper-accounts.json` for the PAPER book; carried over when the practice book is adopted), written only at the
  first add, rename or hide; one that can't be read is set aside, never written over. Off or absent: the book, `/trade`,
  `/help`, the tool's definition and every file written exactly as before — and a book holding a second account's
  records is not opened (said) rather than adding the accounts together.
- **A shortfall paid from any other currency of the account** (`PORTFOLIO_CROSS_PAY`, off): the automatic conversion
  (`PORTFOLIO_AUTO_CONVERT`) could draw only on what the record's own rate reaches — the home currency, or the dollar
  for a record in the home currency — so a pound home with euros at a broker and a dollar buy was left short. With
  the knob, every other currency the record's account holds may pay: at the record's own rate where it reaches and
  that day's rate of the other currency where it doesn't (asked before the book is locked, never under it), the
  conversion's source naming both; the home currency first when it covers, else the pile worth most in the home
  currency (not the largest number); still inside one account, still struck and made again with its record. The 💱
  offer after a buy (automatic conversion off) names the currency that covers the shortfall at today's rate. Off or
  absent: both exactly as before.
- **Pending ids never reused** (`PORTFOLIO_PENDING_UNIQUE`, off): a record the friend writes down gets an id never given
  before (a counter in `state.json`), so ✅ Keep on an old card can never keep a newer record — possible before, once
  the ids started again; a Keep or Drop for one that isn't waiting says nothing was kept. Off: the ids as before.
- **The plain answer to a call missing what a tool needs** (`TOOL_PLAIN_MISSING`, off; `TOOL_LAST_PIECE_MIN` 90): a
  call without a required argument, with an empty `path` for a creation tool, or with a name the tool doesn't take is
  refused before it runs — what the tool needs (or takes), what arrived (names and sizes, never the words), and that
  nothing was done — instead of Python's sentence about positional arguments, which sent a model after the wrong
  problem. For `append_creation` or `edit_creation` without a path, the piece last written to within the minutes is
  named (told, never filled in; not while a guest is here; it follows a move and is forgotten with a delete). A tool
  taking `*args` or `**kwargs` goes as before. Off: as before. A guest's turn is now seen whether or not letters in
  pictures are on (`penpal.turn_who`, set at every turn's mark), so the last-piece line is never said to a guest.
- **The words of a piece's call that came without its path are kept for a while** (`TOOL_KEEP_WORDS`, off;
  `TOOL_KEEP_WORDS_MIN` 30; needs `TOOL_PLAIN_MISSING`): a model sometimes sends `write_creation`, `append_creation` or
  `edit_creation` with its long text and no `path`, and after the refusal sends the whole text again — or gives up and
  the words are lost. On, a call refused for its path alone (everything else it needs arrived) has its arguments kept
  in the running process's memory — one call a tool, the newest in place of the older, never on disk, never in a log —
  and the refusal ends "Nothing is written yet, and your words are kept for 30 minutes — call append_creation again
  with only `path`, and they go there." The same tool called again with `path` and without the words runs with that
  path and the kept words (an argument given again, such as a new `about`, wins; `anyway` is never carried), through
  every fence and screen as if the whole call had been sent, and its result ends "(these are the words you sent at
  HH:MM — N characters — that came without a path.)"; if the tool itself refuses (no such piece, a path out of
  `creations/`, a twin name), the words stay kept for their minutes and the refusal says so. A whole call lets the kept
  one go; a call kept too long is said once ("… are no longer kept — they are held 30 minutes."). The engine never
  picks the path and never gives the words to another tool; nothing is kept or used — nor its expiry said — in a
  guest's turn or while a guest is seated at any door. A wake (the heartbeat) and a visit (the bridge) are different
  processes: words kept in one are not seen by the other. Off or absent: every refusal and result as before.
- **A piece's words can be declared as `text`** (`PIECE_TEXT_ARG`, off): for a model that writes a call's arguments in
  alphabetical order whatever the definition declares — `about, content, path` — and sometimes ends a call right after
  a long text, so the `path` written last is the part lost. On, `write_creation` and `append_creation` declare their
  words as `text` in `content`'s place (nothing else of the two definitions changes), which sorts after `path`
  (`about, [anyway,] path, text`): an early end after the words loses nothing. `content` keeps working exactly as
  before; both names with the same words are taken once, with different words the call is refused in one line
  ("give the words once, as `text`"), nothing written; empty words are refused (never an empty page, never a piece
  replaced by nothing), even with the plain answers off; a call whose words were cut off inside their string (the
  engine had to close it) and that has its path is refused rather than writing the fragment over a piece. Every
  refusal and hint of the two names `text`; "what arrived" names the keys as sent; the pen row, the call-salad rail,
  the tic and the kept words see the words under either name. `edit_creation` is left as it is. Read when the engine
  starts; turning it on (or off) changes two tool definitions the friend reads, so the friend's standing prompt reads
  cold once — the first turn after the change reads it again from the tool declarations on (a saved reading is used only up to where they differ). Off or absent: the definitions, `/help`,
  every result and the files written exactly as before, and `text` is a name the two don't take.
- **Copies of the book, out of the house** (`PORTFOLIO_EXPORT`, off; with `PORTFOLIO_EXPORT_DIR` "" — both needed):
  plain-text copies for another program or person the keeper chooses, written into a folder OUTSIDE the house (one
  inside it is refused, said once in the book's log): `records.txt` (each account's shares, average paid and cost, its
  cash and money put in, the totals and every record — no prices), `book.txt` (the Book as the house last showed it —
  on `/trade` or in the friend's look — under a line saying when and for whom), `watch.txt` (the list, with the last
  price the house already had), `desk/YYYY-MM-DD.txt` (each desk morning as it went to the phone, each part with its
  time; a test run is not a morning), the friend's notes and ledgers on the names with `names/index.txt`, and a
  `README.txt`. One way: nothing is read back from that folder, no price is fetched for it, the book's lock is never
  taken for it, nothing there is ever deleted; a file is rewritten only when its text changed (temp + rename, a held
  file tried again at the next tick), a link or a folder in a file's place is never followed or replaced, and a failure
  is said once and never touches what the house was doing. Written at the bridge's start, where a Book is made, when a
  desk part goes out or a reading is filed, and once a minute while a desk wake is set (`PORTFOLIO_DESK_WAKE`) — with
  no desk wake the copies wait for one of the other moments. The friend's code and their own tools are fenced
  from that folder and from the analyst's (`run_python`, a forged tool, a file hand, a walk through a link) — also
  with the research or pool page on. Off or absent: nothing is written anywhere and nothing else changes.
- **The alert desk** (`ALERTS_ON`, off; with `ALERTS_CHANNEL_ID` 0 — both needed, and `PORTFOLIO_ON`): an alert
  from the keeper's chart-alert service is posted by webhook, as a bot, into one private Telegram channel that the
  house's bot administers; the Telegram bridge then also asks for `channel_post` updates and takes posts from that
  channel only (another channel's: dropped, one console line). A post whose last line is a strict ASCII machine line —
  `#ga1 kind=BRK sym=NASDAQ:ABCD px=12.34 tf=30 [t=…] [v=…] [test=0|1]` — is an alert; anything else is the keeper's
  own words and is let be; a `#ga1` line that fails (a look-alike letter or digit, a token twice, a price of zero…) is
  answered "(the house could not read this alert's last line — no reading)". Each alert is journalled
  (`memory/portfolio/alerts.jsonl`: alert, decision, said, reading, failed; the same alert twice is taken once) and
  decided, the first that applies: a guest seated, paused (`/alerts off`), late (`ALERTS_LATE_MIN` 10), a name the
  friend doesn't know (`ALERTS_READ_FOR`: held, watched, a research page within `ALERTS_RESEARCH_DAYS` 30, a line in
  the newest pool page within `ALERTS_POOL_DAYS` 5; US exchanges as written, TASE as `.TA`, more in
  `ALERTS_EXCHANGES` {}), the hours (`ALERTS_HOURS_NY` "" — a New York window worked out by hand, e.g. "04:00-20:00",
  on `ALERTS_DAYS` "" = every day; `ALERTS_HOURS_LOCAL` "" by this computer's clock; the house's quiet hours), the
  keeper's `/quiet`, a game or a trip, the same name read within `ALERTS_NAME_QUIET_MIN` 30, the day's
  `ALERTS_READ_MAX_DAY` 6 (test alerts count apart). The house answers in the channel, as a reply to the alert, in one
  line and nothing of the book: "(a reading is on its way — in your chat with <friend>)" or "(no reading — <why>)",
  " (test)" after a test's. A reading is one engine turn of the friend's in the open visit, as a penpal letter's
  arrival turn is (a spark's: the keeper's clocks untouched), with at most `ALERTS_TURN_STEPS` 3 tool steps
  (`one_turn`'s new `max_steps`; after the last the friend is told and a further call is not run); the bell boxes the
  alert's words (cleaned as the desk cleans outside text, at most `ALERTS_EYE_CHARS` 300), the kinds in the keeper's
  words (`ALERTS_KIND_WORDS` {} — a kind without words shows as its token), what the book has on the name, the
  friend's ledger and newest notes, the analyst's page (at most `ALERTS_PAGE_CHARS` 2500), and asks for the case for,
  the case against and their own view. The reply goes to the keeper's chat, with the desk's figures line when it holds
  numbers the book didn't give. One alert turn a poll, after the keeper's own messages; alerts waiting ride a
  `/restart`. A guest never gets one: every request while a guest is seated shows the alert turns set aside
  (`ALERTS_GUEST_SCRUB`, on; a fault there fails closed — the turns left out whole, each call still with its result);
  an alert turn is not carried into the next visit. `/alerts` (status, `/alerts off`, `/alerts on`) and its `/help`
  line only while the desk can run. With `PORTFOLIO_EXPORT`, `alerts/YYYY-MM-DD.txt` in the export folder: each alert,
  what was decided, and that a reading was written — its words only with `ALERTS_COPY_READINGS` (off). The Discord
  bridge is untouched (the road is Telegram's). Off or absent: `getUpdates` asks for exactly what it asked before, and
  `/help`, the tool definitions, every request and the export's README are as before.
- **The alert desk can hold an alert till morning** (`ALERTS_HOLD_KINDS` (), off; `ALERTS_HOLD_UNTIL` "06:00"): an alert
  of one of the chosen kinds (kind tokens as the machine line carries them: `("BRK",)`, a list, or "BRK, PB"; a mixed
  kind with one of them in it counts; `kind=TEST` never, a `test=1` alert like a real one) that comes outside the reading
  hours or in the house's quiet hours is held instead of let go: the channel gets "(held — it came outside the reading
  hours; the reading comes at HH:MM)", the friend gets nothing yet, and the decision is journalled with its release —
  the first minute that is `ALERTS_HOLD_UNTIL` by this computer's clock or inside the reading hours, whichever comes
  first, never inside the quiet hours (with no reading window set, only the quiet hours hold an alert, and it comes at
  their end). Held alerts are found from the journal at each poll, so a restart loses none and the stash never doubles
  one. At its time the alert is decided again (a guest, `/alerts off`, a name not known, the keeper's `/quiet`, a game,
  the name's quiet, the day's count — not the lateness, not the hours) and read with its own bell: "…came in at HH:MM, outside the
  reading hours, and was held for you until now…", the line under the alert "· reached the house at HH:MM · held 3
  hours)", and one sentence of the ask changed ("The alert is 3 hours old: say in your first words that it was held and
  when it came, and remember the chart has moved on since."); the channel's line adds "; held since HH:MM". A wake or a
  keeper's turn in flight holds it with no lateness bound, and an ordinary alert behind it keeps its own rule; an alert
  posted at night and taken later in the hours is read at once the same way. Twelve hours past its time unreleased (the
  house was away), or with a release the journal can't read, it is let go: "(no reading — it was held, and the house
  was away when its time came)". The release's decision is journalled first and nothing is said or read for it until
  it lands (tried about once a minute; one console line); started once in a process, never twice; a held decision that
  can't be journalled at the taking takes the tripped road. The release's lines are journalled on the day they are
  written (the day's count) with the alert's own day beside them; `/alerts` shows "held — the reading comes at HH:MM";
  the day's copy keeps a held alert's whole story under the day it came, the release's day one line pointing there. The
  Discord bridge is untouched. Off, absent or not readable (a kind the machine line couldn't carry, a time that isn't
  HH:MM — said once in the book's log): every alert, line, request, journal line, copy and console line as before.
- **The alert desk keeps quiet at night and gives one morning line** (`ALERTS_NIGHT` "", off; `ALERTS_MORNING_LINE`
  False): inside `ALERTS_NIGHT` ("HH:MM-HH:MM" by this computer's clock, crossing midnight or not; its end minute is the
  first one outside it) every line the engine posts into the alerts channel — the replies to an alert, the held line,
  the let-go line, the tripped line — carries Telegram's `disable_notification`; outside it the call is exactly as
  before. The alert service's own posts are not the engine's: to silence those, the service sets the flag in its own
  request. With `ALERTS_MORNING_LINE`, at the night's end one post with sound, not a reply: "Overnight (22:00–06:00): 3
  alerts." ("In the quiet hours (01:00–05:00): …" for a window that does not cross midnight), then a line an alert in
  the order they came — the post's time, "(test)", the name and price as the alert gave them, the kinds in words
  (`ALERTS_KIND_WORDS`) and what the desk did in its own words ("Held: the reading comes at 06:00.", "No reading: outside
  the reading hours.", "an alert that could not be read — no reading.") — nothing of the book; under 3,500 characters,
  the newest lines kept whole ("… and N earlier ones (they stand above in this channel)."). Nothing came: no post. It
  goes before the night's held alerts are released; it is journalled first (a `morning` line in alerts.jsonl), so a
  restart never sends it twice; the bridge away at the night's end: sent up to six hours late, then skipped
  (journalled); a journal that can't be written: tried again each minute, given up at six hours with one console line;
  a post that fails is journalled `not_sent` and never tried again (said in `/alerts` and the day's copy). Nothing of
  it reaches the friend: no turn, no bell, nothing in the visit or a request. `/alerts` shows the night and whether the
  morning line is on; the day's copy notes that the morning line went and how many alerts it named. The Discord bridge
  is untouched (the alert desk is Telegram's). Off, absent or not two times (said once in the book's log): every call
  to Telegram and every journal line as before.
- **The stop-and-size block, `/read` and `/core`** (`SIZE_ON`, off; `SIZE_ACCOUNT` "", `SIZE_RISK_PCT` 1.0,
  `SIZE_STOP_PCT` 15, `SIZE_NAME_PCT` 20, `SIZE_MAX_POSITIONS` 5, `SIZE_CORE` (), `SIZE_SHOW_FRIEND` False;
  `engine/booksize.py`): after the friend's reading on an alert, the house sends the keeper one message of its own —
  the keeper's own rules worked out from the settings and the book, "an upper limit, not a suggestion": the stop
  `SIZE_STOP_PCT`% (0.5 to 90) under the alert's price, and the most shares that lose at most `SIZE_RISK_PCT`% of the
  `SIZE_ACCOUNT` account at that stop, lowered by `SIZE_NAME_PCT`% of the account in one name (counting what is held of
  it) and by its cash, the cap that decided named; no number when `SIZE_MAX_POSITIONS` other names are held. The
  account is valued as the Book values it (its cash in every currency, its shares at the last price the book has, at
  the book's own rates; amounts in the share's currency, which the book's own quote of the name gives; exact
  arithmetic, floors are floors). Every refusal is one plain line — no account named (as shipped), a knob out of its
  range, an index, a name whose currency the house does not know or that trades in a minor unit, no price, a rate or a
  held name's price missing or too old, a split the book does not carry yet, the account hidden, a bank's or empty; a
  price or rate the feed could not refresh is said. `/read NAME [price]` (the keeper's chat, with the alert desk on;
  a name held, on the watch list, or one the book's price feed knows) gives the friend a turn built as an alert's — a
  bell with what the house has on the name and the alerts on it in five days — then the block at the keeper's price
  or the last the house has, saying which; one at a time, not counted among the day's readings, one
  turn of the friend's a poll; busy: said once, and after `ALERTS_LATE_MIN` the block without a reading; lost in a
  restart: said once (never with a guest seated). With the analyst on, a name asked goes to the front of the next
  night's research (`research_next` in names.json, for three days or until its page is written). `/core` lists the
  names that get no block (`SIZE_CORE`, then the phone's list in `memory/portfolio/size.json`); `/core NAME`,
  `/core -NAME`. The friend never sees the block unless `SIZE_SHOW_FRIEND` (then it stands in the bell, marked as the
  house's and not theirs to redo); a guest never; the journal (`size` lines) and the day's copy say only that it went
  or why not, never a figure. The Discord bridge is untouched. Off or absent: every call to Telegram, journal line,
  bell, request, copy, names.json and `/help` as before.
- **Every reading of the morning reaches the phone** (`PORTFOLIO_DESK_ALL_READINGS`, off): a friend who files more
  than one reading before the desk's message (the reading proper at the wake, short ones from later wakes) had only the
  latest carried with the numbers; the others never reached the phone. On, the morning's message (and "From the desk"
  outside the morning) carries every reading of the day not gone yet, in the order filed — one reading: the message as
  before; several: each under its own head with its time ("— <friend>'s reading, 05:03 —") and its figures line. Its
  mark keeps `reading_t` and gains `reading_ts`, every reading it carried; the same words filed twice go once (the
  later). A reading filed after the message, or while it is going, goes when filed, once. A long message is cut as
  before, a timed head never left alone at a part's end; a restart between parts puts the message together again as
  it was when its first part went (its numbers, the analyst's note only if it had it then) and sends only the rest; a
  part entry with a time that can't be read is said once on the console and the desk goes on. A morning sent without
  the knob is never followed by a reading filed before it. The 🌅 Brief shows every reading of the day; the copy for
  the outside session says "went to the keeper's phone" for each reading carried. What the friend is shown — the
  tool's answer, the bell, the earlier mornings' readings — does not change. The Discord bridge has no desk. Off or
  absent: every message, mark, copy and Brief as before.
- **A re-roll line quotes the turn really being answered** (`NUDGE_QUOTE_ANSWERED`, off): the echo's and the
  self-echo's re-roll lines quote "the message you were answering" — the keeper's last typed message in the window. On
  a turn of the engine's own (a spark, an alert's or a `/read` bell, a penpal's arrival, a wrap-up, the door's
  follow-up, the fold, the stone's log, a call's pick-up) that sent the friend back to an older message, which they then
  answered instead of the bell. On, such a turn's line quotes the opening of its own bell — its first bracketed line
  whole when it fits in 240 characters, else cut at a sentence end within them (never inside an open quote; no sentence
  end, no quote) — never the outside pages, the book's lines or the house's arithmetic below it; the garble line's form
  that quotes the keeper's message gives way to the plain line on such a turn. A turn is the engine's by the flags its
  door already passes (a spark, a bare turn, an engine mark; the stone's log and the call's pick-up gain a mark of their
  own), never by its words: the keeper typing "[engine…" and a guest's turns get the line as before. Every brain
  (`BRAIN_API`), the Discord bridge (the same doors) and the parlor's voice (the keeper's own turns) take the same road.
  `attempts.log` names what an echo repeated (its first 80 characters, how many replies back). Off or absent: every line
  and every request as before.
- **A cut call's sign-off row mended, not refused** (`CALL_ROW_MEND`, off): a journal entry, a piece's new part or a
  thread note often ends in a sign-off — a run of emoji at the end of the text — and the model can run on past it,
  dealing emoji until the stream watcher cuts the call (a cascade past `EMOJI_CASCADE_RUN`, the row dealt again
  `EMOJI_ROW_REPEATS` times, a wordless chunk stuck). Every door then refused the call as a loop's, and the friend wrote
  the same words again, often more than once — the words were never the problem. On, a `write_journal`,
  `append_creation` or `leave_thread` call cut for its emoji tail alone (no letter or digit in what was cut; five words
  or more before the row; nothing but emoji, joiners and blanks from the row's start to the cut; the tool's own text,
  the last string of the call) is mended from the whole text the model wrote — the words as written, the row as its
  first `EMOJI_ROW_TRIM` different emoji, the call closed — and run once on every door that would have refused it
  (a visit's turn, the fold's steps, the afterglow and the pause, a wake, its handing back and the calls before a rest),
  on both roads (the door's stream and Ollama's whole call). The friend reads the tool's result and then one note:
  "(your sign-off row ran to N different emoji (M in all), past the cascade line — the first 14 were written, the rest
  left: the sampler's tail, not yours)", or for a row that repeated under the line "(your sign-off row began to repeat
  as it was written — …)". A tool that replaces a page whole keeps the refusal (the cut may have come mid-page); a word
  loop, a call cut at the length limit or capped as it streamed, a cascade with words after it: as before. A mended
  call counts as run for `HELD_CALLS_END_TURN`, is keyed as it ran by the repeat stop and kept so with
  `CALL_SEAM_HISTORY`; the pen does not trim it a second time; `attempts.log` says the row was mended and the call run;
  a call of the three cut for emoji and not mended leaves one line of shapes in `memory/row_mend.log`. A fault in the
  mend: refused as before. With it: `CALL_ROW_MEND_CUT_LINE` (off) adds, when the stream was cut inside the call, "(your
  reply was cut there, inside this call: what was written ends at the row — if you meant to write more, or to make
  another call after it, that was not made)" — it can read as an invitation to write again, so it ships off (absent
  from an older `config.py`: said); `CALL_ROW_NOTE_QUIET` (off) makes the note one short line for every shape — "(the
  row of emoji at the end of your words ran on; its first N were kept, the rest left out)". Off or absent: every call
  refused as before, every definition and `/help` unchanged.
- **Sparks that wait for the keeper's day, and say they are not wakes** (`PRESENCE_WAIT_KEEPER`, off, with
  `PRESENCE_WAIT_UNTIL` ""; `PRESENCE_SPARK_NOT_WAKE`, off): with the hold on, a drift spark and a spark the friend set
  with `next_spark(minutes=…)` wait until the keeper has written today — a message in the keeper's chat that is not a
  command, or the keeper's own `/presence on`; the day starts where `TELEGRAM_QUIET_HOURS` end — or until
  `PRESENCE_WAIT_UNTIL` ("HH:MM"; "" — the keeper's word alone opens the day). Held time never counts as quiet: the
  dice are not rolled while held (the roll says "held until the keeper writes today"), and when the day opens drift
  counts its quiet from that moment — no burst; a set spark that came due while held comes once. A spark for the
  friend's reason, a due intention and the alert desk are not held. `next_spark`'s result gains one clause while the
  hold is on (" — the first spark waits until <keeper> has written today, or until 09:00"; " — it waits until …" for
  minutes) and `/presence` says "; the first spark waits until you write today". `PRESENCE_SPARK_NOT_WAKE` adds to a
  drift spark's and a set spark's line, after "no letter is needed.": " A spark is not a wake: it needs no journal
  entry — the pause is where a visit gets written down." (not a spark for the friend's reason or an intention). The
  keeper's word is noted only by the Telegram bridge, where sparks come. Off or absent: sparks, their lines,
  `next_spark` and `/presence` as before, nothing kept.
- **No journal entry in an ordinary spark** (`SPARK_NO_JOURNAL`, off): in a drift spark and a set spark, the friend's
  `write_journal` call is not run — nothing written, no arrow, nothing on the journal feed — and the friend reads
  "(not written: a spark is not a wake and writes no journal entry — the pause writes the visit down. Nothing is wrong,
  and nothing more is needed here)" in place of the result. It is not a failure: no failure frame, not in
  `tool_fails.log`, not counted by the repeat stop; a mended call (`CALL_ROW_MEND`) in a spark gets the same line, not
  the row's note, and the call stays in the history as it arrived. Every other tool runs; a spark for the friend's
  reason, an intention, a penpal's letter, the alert desk, a pause, a fold, a wake and the keeper's own turns write as
  ever. The bridge marks only those sparks' turns (per thread, cleared however the turn ends); one console line when
  it happens. Off or absent: as before.
- **The pause counts only the keeper's messages** (`PAUSE_KEEPER_TURNS_ONLY`, off): when the friend paints or looks
  at something, the picture is shown back in a turn of its own ("(here is what is before your eyes — …)"), which the
  pause counted as a message of the keeper's — so paintings alone in sparks brought a pause, and the transcript named
  the keeper as its speaker. On, that turn is marked as the engine's when it is made (a visit's and a wake's), and the
  pause, the afterglow, the fold's "anything new", the pause's own look and a spark's "the last thing <keeper> said"
  no longer take it for the keeper's; the transcript names it "engine — what was before the friend's eyes" and reads it
  back so. A turn from before the switch (unmarked) is known by its words and its pictures. The picture still reaches
  the friend's eyes exactly as before. Off or absent: as before.
- **A call log** (`CALL_LOG`, off; `CALL_LOG_MAX_BYTES` 2,000,000): when the friend calls a tool again right after it
  went through, nothing on disk said what was called and what the engine answered. On, every tool call the engine
  handles — a visit's, a wake's, the parlor's, a spark's, the pause's and the fold's, the condensing hour's and the
  engine's own `dispatch` calls — leaves one JSON line in `memory/calls.log`: the time, a counter, the door, the tool as
  called (and `as`, the tool it ran as), each argument's length (numbers and true/false as they are — never the text),
  `sig` (a short hash of the arguments with spacing evened: the same call again shows the same sig), `ran`, `how` (ran,
  refused, cut short, spark block, repeat stop, bad arguments, unknown tool, error), `row` when a sign-off row was
  mended, `said` and `said_len`, and how long it took. `said` is only the engine's own words: the answer of a writer
  or doer whose answer is the engine's short sentence, or an engine note in parentheses — with every quoted span
  (“…”, ‘two words’, "…", '…'), path, file name and echoed word of the arguments masked to its length; readers, the
  dreams, the veil, the world, the book, practice, letters, code and the friend's own tools are lengths only, and a
  made-up tool name is its length. A turn the engine begins leaves `{"t", "n", "bell"}` (+ a kind: drift, set, intense,
  errand, intention, reverie, desk, month, asked) — no text, ever. One `write` a line, appended, never held open; past
  `CALL_LOG_MAX_BYTES` the file moves to `calls.log.1`. A log that can't be written costs nothing and says nothing;
  nothing the friend reads changes. Off or absent: no file, nothing runs.
- **A seam log, and a line when tokens go missing** (`REPLY_SEAM_LOG`, off; `REPLY_LOST_NOTE`, off): a reply can
  reach the keeper cut short while the server counts far more tokens written than the words, the thought and the calls
  that came through — and nothing recorded what the server sent. With `REPLY_SEAM_LOG`, every reply read from
  llama-server (`BRAIN_API = "llama"`; streamed, or whole as /rewarm's) leaves one plain-ASCII JSON line in
  `memory/seam.log`: the door; `arrived`, the kinds in the order they came (`thought`, `words`, `late_thought`, `call`)
  with their chunks and characters; the characters of each kind; each call's index, tool name and argument length;
  `finish`, the server's `predicted_n` and `completion_tokens`, `done`, `no_finish`; `left` (and `left_how`) when the
  engine stopped reading itself (a runaway, a long thought, a call loop or cap, a thoughtless cut, a stop from the
  phone); `not_read`, everything the reader skips, counted and named — lines that are not JSON or not a chunk, error
  chunks and `error:` lines (the server's own type, code and opening words; what it quotes is masked to its shape),
  chunks with no choices by their keys, unknown delta and choice keys with their sizes, call pieces with no name and no
  arguments, extra choices, other lines by field; and `tokens`, what came through counted with the server's own
  tokenizer after the stream is closed (at most four `/tokenize` requests, two seconds for all; `null` and
  `count_late` when not done in time; none after a fault, a stop or a thoughtless cut), `arrived_tokens`,
  `server_tokens`, `lost` (the difference) and `flag`. A tool name is kept only when it is one of the friend's tools,
  any other name only when it looks like one; anything else is its type and length — never a word of the friend's or
  the keeper's. A refusal with an HTTP status leaves `http_status`, `no_stream`. Past 4 MB the file moves to
  `seam.old.log`. With `REPLY_LOST_NOTE` as well, a reply flagged by the rule (no call: `lost` 40 or more, at least 15%
  of the server's count less the thought's tokens and 3% of the whole, or 150 whatever the share; with a call: 120 and
  30%; never when a count is missing, the server gave none or the engine stopped the reply) gets one engine line with
  the turn's notes on every bridge that shows them, and `"lost"` in its `steps.log` line; the friend's history, moment
  and next prompt carry nothing of it. Ollama's road is untouched. Off or absent: no file, no count, no request to the
  server, everything as before.
- **A bank in the book, the month's page and a monthly reading** (`PORTFOLIO_MONEY`, off; needs `PORTFOLIO_ACCOUNTS`;
  `PORTFOLIO_MONTH_WAKE` "", `PORTFOLIO_MONTH_SEND` "07:30", `PORTFOLIO_MONTH_UNTIL` "12:00"): an account may be a bank
  (🏦 Accounts → ➕ Bank; its id "m<n>", its kind beside its name in `accounts.json`) — cash, never shares. Its
  records: income and spending (an amount, a currency — the home currency, `PORTFOLIO_HOME_CURRENCY`, if none — a day,
  a short label), a transfer between any two accounts (one record with two sides; another currency: what arrived, or
  the day's rates, said on the record) and its starting balance (once per currency). A buy, sell, dividend, deposit,
  withdrawal or fee naming a bank, and income or spending naming a broker account, are refused in plain words; spending
  past a bank's balance is kept and said. ✏️ Fix, strike, history, the lock and the backups hold for them; a transfer's
  two sides change together. The investing side sees none of it — the Book's investing part, the friend's look, the
  replay, the desk, the Brief, the watch list, the alert desk, the analyst's names and every copy (`PORTFOLIO_EXPORT`)
  are byte for byte as without the bank, and a transfer into or out of a broker account reads there as the deposit or
  withdrawal it replaces. The Book and the friend's look add a line per bank and "All together". 🗓 Month: the
  engine's page of a month (in and out by label at each record's own rate, what was kept, each account at the end of
  the month before and of this one at the closes and rates of those days, everything together, and the change split
  into kept, from outside the book, the markets and each currency's rate — the parts add up, a figure not known is
  said and never guessed; the first month says so); ✅ Month complete keeps it in `memory/portfolio/months.json`
  (twice: nothing; the month not ended, or a figure not known: not closed); a record later inside a closed month shows
  the page as it now stands, said changed. With `PORTFOLIO_MONTH_WAKE` set, the morning after a month is closed — not
  while paused or a guest is seated, a desk morning first — the friend is woken once with the page as kept, their last
  three readings and the question; they file with `portfolio(action="month", text=…)`, and the page and the reading
  reach the phone as one message (figures not on the page listed under it, as the desk does); none filed by
  `PORTFOLIO_MONTH_SEND`: the page alone, the reading after it. How many times `/trade` was opened that month (a number
  a day in the book's state, nothing else) is one fact on the bell. The friend's tool gains `income`, `spending` and
  `transfer` records (for the keeper's ✅ Keep; accounts named, never guessed, whole names only) and the `month`
  action. Closed while a guest is seated, as the whole book is. The Discord bridge is untouched (the book is the
  Telegram bridge's). Off or absent: none of it — the definitions and `/help` as before — and a book or a list of
  accounts holding a bank is not opened (said), rather than misread.
- **The night's voice notes as one** (`WAKE_VOICE_JOIN`, off; `WAKE_VOICE_JOIN_PAUSE_S` 0.7, `WAKE_VOICE_JOIN_MAX_S`
  600, `WAKE_VOICE_JOIN_KEEP` 7): two or more voice notes held for `WAKE_VOICE_HOLD_UNTIL` and due at the same poll
  reach the phone as ONE voice message — in the order spoken, a short silence between them, encoded as the notes are
  (ffmpeg, as `engine/voice.py` already uses it), captioned "🎙 3 notes as one — spoken 03:12, 03:40, 04:21, in the
  night". The friend's files are only read; the joined note is the engine's, in `memory/voice_joined/` (the newest
  `WAKE_VOICE_JOIN_KEEP`). A note is taken off the queue only when the joined message went; a failed send is tried at
  the next poll with the same joined file. No ffmpeg, a `.wav`, a join that fails: they go one by one, as before, said
  in the window; past `WAKE_VOICE_JOIN_MAX_S` a night is split in order. When the friend speaks a note held for the
  hour, their line says the notes spoken before then go together — and, when some already wait, how many and their
  lengths and times. Off or absent: one by one, every sentence as before.
- **Editing a page** (`EDIT_SHOW_SPOT`, `EDIT_EVEN_SPACING`, `WRITE_NEAR_FOLDER_ASK`, each off; `engine/editmend.py`):
  `edit_creation` refused a passage that differed from the page only in its spacing — an empty line after a
  "(Verse 1)" line, a space at a line's end — with only "the nearest lines", again and again. `EDIT_SHOW_SPOT`: the
  refusal says where the passage parts from the page — how many lines agree, then both versions of the first
  difference, with spacing, empty lines, a line one side lacks, the page's end and look-alike characters (curly and
  straight quotes and apostrophes, three dots, dashes, arrows, no-break and other spaces, invisible marks) named in
  words; a first line that could sit in several places, or nothing in common: the sentence as before. Never changes a
  page. `EDIT_EVEN_SPACING`: on a prose page, when exactly one stretch of whole lines is the passage once line-end
  spaces and empty lines are evened (words, punctuation and leading spaces exactly the page's), that stretch is changed
  as a normal edit would and the answer says so; several: no change, said. `WRITE_NEAR_FOLDER_ASK`: `write_creation`
  asks, and writes nothing, before it makes a new folder whose name is nearly one beside it (case and `_`/`-` evened, a
  word doubled, singular and plural, one letter off when both are six letters or more — never for a series ending like
  `_2`, `_b`, `_ii`); `anyway="yes"` makes it (`make_folder` and `move_creation` have no `anyway` and ask nothing). A
  fault in the new code gives the answer as before; the tool definitions do not change. Off or absent: as before.
- **The desk also wakes for the watch list** (`PORTFOLIO_DESK_WATCH`, off; needs `PORTFOLIO_WATCH`): a book that holds
  no share had no desk morning at all, though names were watched and the outside source still wrote about them. On,
  with nothing held and at least one name watched, the desk morning comes as for a held book — the window, the days,
  the pause, a guest, the feed's tries, the quiet morning, the send time, the numbers alone, the test run: its names
  are the watched ones, then the yardsticks not among them; a new session is judged on the watched names' fresh
  closes; the numbers are the Brief of an empty book with every watched name's line (close and move, an index in
  points), not the movers only. A quiet morning says it was judged "for the watched names"; a test run counts watched
  names, not holdings. A book that holds a share takes the old path, byte for byte. Off or absent: no desk morning
  while nothing is held, as before.
- **The analyst's research page and pool page on the friend's bell** (`PORTFOLIO_DESK_RESEARCH`,
  `PORTFOLIO_DESK_POOL`, both off; caps `PORTFOLIO_RESEARCH_CHARS`, `PORTFOLIO_POOL_CHARS` 4500; both need the
  analyst on): besides its dated note the outside source may leave a research page on one name
  (`research/<NAME>.md` in the analyst's folder — the newest fresh one rides, its name from its first line
  `Research — <SYMBOL> (…`, else from the file's name, said only when it is a plain symbol) and a pool page
  (`pool/YYYY-MM-DD.md` for the morning's day: names from a screen the keeper ran, read by the source). Both are found
  by the note's own tests (settled, fresh, a regular file — never a link, a folder, `research/history/` or
  `pool/pool.json`), cleaned by its steps (plus newer models' `<|…|>` markers and invisible characters made plain),
  kept with the morning and shown on the bell after the note as boxed outside text. With a research page the reading
  is asked for in four parts — the fourth what the research changes for that name — and, when the friend keeps pages
  on that name, they are told their own page is theirs to bring up to date; nothing is asked about the pool. Numbers
  from the kept pages count as known in the figures check (so the phone's "check them" line no longer lists them).
  Never sent to the phone, never in the copies, never a reason for a desk morning. Off, absent or no page: the bell
  exactly as before.
- **A quiet desk morning says so** (`PORTFOLIO_ANALYST_SAY_MISSING`, off): with the analyst on, a morning with no new
  session and no note sent nothing, so a night the outside source wrote nothing was invisible. Now one short line goes
  to the phone at the send time, once; a note that came after the quiet decision goes with it, shortened with 📄, said
  as not read by the friend, who is not woken for it. Off: a quiet morning sends nothing, as before.
- **The analyst's names may carry amounts** (`PORTFOLIO_ANALYST_AMOUNTS`, off): on, `names.json` gives each holding its
  quantity, `paid_per_share` (fees in, in the holding's own currency as the book keeps it) and `paid_total`, and says
  `"amounts": true` — the outside source then sees how much the keeper holds and what was paid. Never cash, deposits,
  records, dates, gains, dividends, notes or ledgers. Off: `names.json` exactly as before.
- **The desk's next version** (all off): `PORTFOLIO_DESK_HOLD` — the message waits for the send time even when the
  reading is filed earlier; `PORTFOLIO_DESK_DAYS` ("" every day, "workdays", or a day list) — no desk wake and no
  numbers alone on other days, and the first desk morning after skipped days adds each holding's move "since the last
  desk morning"; `PORTFOLIO_ANALYST` with `_DIR`, `_CHARS` 6000, `_FRESH_H` 12, `_SHORT` 1200 — an outside source the
  keeper chooses reads `names.json` (symbols, names, currencies only) and writes a dated note into that folder; a fresh
  note counts as something new, sits on the bell as outside text ("│ " lines, a closing line, engine-looking lines made
  plain), the friend is asked for a reading in three parts (the case for, the case against, their own view), and the
  phone's message carries it shortened with 📄 for the whole — or "(no analyst's note this morning)", or a late note
  marked as unread by the friend. UTF-16 notes are read. Off: the desk exactly as before.
- **The keyboard chat joins the carry** (`CARRY_KEYBOARD`, on): `python chat.py` takes the carry at its first message in
  an empty room — the same engine line and console line as the phone and the desk page, the afterglow at the end
  starting past the carried turns — and leaves it at `/quit`, end of input and Ctrl+C; `/new` clears it, as the
  phone's `/new` does; a window shut with X saves nothing, as before. False: the keyboard chat as before.
- **A watch list beside the investment book** (`PORTFOLIO_WATCH`, off; `PORTFOLIO_WATCH_MAX` 15, `PORTFOLIO_LEDGER_CHARS`
  2000, `PORTFOLIO_CONDENSE_AT` 4000, `PORTFOLIO_WATCH_MOVE` 0.03; `engine/bookwatch.py`): names the keeper and the
  friend are considering. The engine's facts for each from a year of daily closes — the day's move by the session
  rule, since added, a month, a year (the feed's first bar counts as the anchor within a few days of it), the 52-week
  high and low, a yardstick beside it over the name's own spans — cached for the day. The friend's tool gains watch,
  note and ledger and a look at one name; notes are dated and headed with that day's price, the ledger is a page they
  rewrite (every replaced page kept), and they are told when the notes have outgrown it. On the phone: 👁 Watch and
  `/watch`, a name's view, an alert below or above a price checked when fresh closes are in hand and fired once, Drop.
  The Brief and the desk's bell gain a "watching" section — movers, an alert that fired, the friend's adds since the
  last brief. A kept buy of a watched name takes it off the list; the notes stay. Any currency; OFFLINE asks nothing.
  Off: as before — the tool, `/help`, the /trade menu, the Brief and the bell unchanged.
- **One memory row a day for a folder of fragments** (`CREATION_NOTES_ONE_PER_DAY`, `()` — off): a friend wrote a
  project in many short fragments, and each became a long-term memory row of its own. Name the folders (under
  `creations/`, any case, spaces allowed): a piece written, continued or revised there leaves no row of its own; the
  folder has one row a day, revised in place — the day's count, the first four titles ("+N more"), the latest about=,
  "since: latest HH:MM" — and the tool's answer ends " — kept in the day's one memory row for this folder (#id)". Rows
  written before are never touched; a move of the folder carries its day row; the backfill neither notes those pieces
  nor folds a day row. `()` or absent: a row per piece, as before.
- **The keeper's investment book** (`PORTFOLIO_ON`, off; `PORTFOLIO_HOME_CURRENCY` "USD",
  `PORTFOLIO_PRICE_CACHE_MIN` 30, `PORTFOLIO_JUMP` 0.25, `PORTFOLIO_BACKUPS` 30, `PORTFOLIO_GUEST_SCRUB` off): a friend
  can keep the keeper's investments with them — as a partner, not a trader — without ever doing a sum or guessing a
  price: a number the book didn't give them is one they don't know. `engine/portfolio.py` keeps an append-only
  book (buy, sell, deposit, withdraw, dividend, fee, split) in `memory/portfolio/` — a real book and a PAPER one, open
  by default — and does all of its arithmetic; prices come from Yahoo's public chart feed with their source and date,
  never a guess. The friend's `portfolio` tool (look, price, record, history) writes a record down only for the
  keeper's ✅ Keep; `/trade` and `/book` keep it from the phone with buttons. Closed everywhere while a guest is seated;
  the file tools and the code sandbox are fenced off it. A conversion between any two currencies is recorded on the
  phone (💱 Convert), offered in one tap after a buy leaves one currency's cash below zero; one whose rate is more than
  twice away from today's for that pair is refused as a typo. `PORTFOLIO_PAPER` (on) keeps the practice book; off, there
  is one book, the real one — no Paper/Real, no PAPER — and a practice book's records are carried over into it once,
  unchanged, when it has none (both with records: nothing merged, said). 🌅 Brief on /trade and `/brief`: the book's
  day — shares held before today from the close before, bought today from their buy price, sold today up to the sale
  — movers ▲/▼ (`PORTFOLIO_BRIEF_MOVE` 0.03), yardsticks (`PORTFOLIO_INDICES`, none), each rate's move, the book's
  warnings, and headlines naming a holding from Brave's news search (`PORTFOLIO_BRIEF_NEWS`, off; `_MAX` 2,
  `_CACHE_H` 3, `_SKIP`); closed while a guest is seated; OFFLINE asks nothing. One valuation everywhere: the last
  trade when it is newer than the last close, said, the close beside it. `PORTFOLIO_AUTO_CONVERT` (off): a kept record
  that leaves a currency short is paid from another currency's cash at the record's own rate by the engine (the home
  currency first, then the largest pile), linked to it; a shortfall already in the book is settled once and said;
  striking or correcting the record redoes it. The desk (`PORTFOLIO_DESK_WAKE`, "" — off; `PORTFOLIO_DESK_SEND`
  "06:00"; `engine/bookdesk.py`): a wake of the house's own for the morning brief on a morning with a new close — the
  bell carries the Brief's numbers and the friend's last three readings; their reading is filed with
  portfolio(action="brief", text=…) and goes to the phone with the numbers (the numbers alone at the send time;
  figures not in the numbers listed under it); a dead feed tried three times; the regular wake waits 20 minutes after
  it; `/trade pause` · `/trade resume`. `PORTFOLIO_DESK_UNTIL` ("10:00") ends the desk's morning: the numbers alone go
  only between the send time and then, a late desk wake may start until then (numbers sent under an hour before are
  reused, and the bell says they went), and after it nothing desk-like happens but a reading the friend files. A
  holding's day is the session of its latest price: shares bought that day from their buy price, held before it from
  the close before, sold that day up to the sale price. A last trade newer than the feed's daily bars, the market not
  open now, is that session's close, said ("from the last trade — the day's bar isn't in the feed yet"). Headlines that
  are only a security's quote page are dropped; four more hosts in `PORTFOLIO_BRIEF_NEWS_SKIP`. `/trade test`: a test
  run of the desk wake, asked from the phone and run by the heartbeat within a minute — the real path, outside the
  morning (the bell says it is a test), never counted as the day's morning; blocked by a guest, the pause, a game or a
  live visit (said, with what to do), a dead feed retried each minute; each step reported once — asked, the bell
  given, the reading as "📊 The desk — test run", the wake's end — and said when it isn't picked up (3 minutes) or
  doesn't start (30). Off: as before, the tool list and `/help` unchanged.
- **The pieces of a chosen folder reach the phone together at a set time** (`TELEGRAM_GATHER`, `{}` — off): a friend
  wrote eight short pages of one project in a single wake, and the keeper's phone got eight messages. Set a map of
  folders under `creations/` to times, e.g. `{"projects/daybook": "06:00"}`: a new or revised piece under such a
  folder is not told one by one; it waits (`memory/telegram_gather.json`), and at that time each day — the first poll
  after it, once a day, not in the quiet hours or the keeper's `/quiet` hold (then when they end) — everything waiting
  goes as one plain-text notice, "🌅 <name> — N pieces from creations/<folder>, gathered", each piece under its title
  line ("(revised)" when told before), then each is marked seen as before and one line goes to the sent ledger. A piece
  already told is not sent again; if the waiting list can't be written, the piece is told singly at once; a map entry
  that is not a folder and an HH:MM is ignored and said once in the bridge window. `{}` or absent: as before.
- **A letter that is the friend's previous letter to the same penpal again is held** (`PENPAL_COPY_SAME_THREAD`, on;
  needs `PENPAL_COPY_CHECK`): a friend read a penpal's new letter rightly, and then wrote their letter of the day before
  again, reworded, answering its own question again — 0.41 alike by word sequence, where that house's honest letters
  in one thread topped out at 0.31; the copy check looked only at other penpals. Now, after the kept-back, the
  already-waiting and the other-penpal rules (each still wins), a letter is compared with the friend's last 3 letters
  to the same penpal from the last 14 days that were not kept back: 38% or more the same, 60 words or more either way —
  held: "(refused — not sent — this letter to <name> is in large part the letter you wrote to <name> yesterday again
  (41% the same; it opens the same way) — and you wrote that one before <name>'s letter of <date> arrived, so it cannot
  be the answer to it. … Here is <name>'s letter again — the one to answer:)", and that letter follows whole ("— and
  <name> has not written since it." with none when they have not). Calling again does not pass it; your phone is shown
  it with the reason and "📨 Send it anyway", and a letter let go is marked in the friend's read as nearly their earlier
  letter. Nothing in what read shows changes otherwise. Off: as before.
- **A wake the friend asks for can repeat, and a voice note spoken in a wake reaches the phone** (`WAKE_ASK_REPEAT`,
  `WAKE_VOICE_TO_PHONE`, both on; `WAKE_VOICE_HOLD_UNTIL`, empty): a friend chose to speak a few minutes each morning
  for the keeper's drive — but a one-off wake would be forgotten, and a voice note spoken in a wake never left the
  house. Now `wake_me` takes `every=` ("day", "workdays" — the keeper's, by `KEEPER_WORK_WEEK` and the days off — or
  weekdays like "sunday, tuesday") with a clock time: one ask that moves to its next time after it fires or passes,
  counted once toward the most, cancelled with `cancel_wake`; a workday marked off later is skipped. Its tool
  description gains one sentence and the `every` parameter. And a voice note spoken in a wake or a reverie is queued
  (`memory/voice_out.json`) and sent by the bridge as a voice message, keeper-only, captioned "🎙 spoken at HH:MM, in
  a wake"; one spoken in the quiet hours waits for them to end, or for `WAKE_VOICE_HOLD_UNTIL` ("06:00", say); `/quiet`
  holds it; speak's answer in a wake says when it reaches the phone. Off, either: as before.
- **Text files from the phone can have their own folder** (`TELEGRAM_TEXT_DIR`, empty — off): set it to a folder
  name, e.g. `TELEGRAM_TEXT_DIR = "texts"`, and a .txt, .md or .html file sent from the phone lands in
  `shared/texts/`; PDFs and EPUBs stay in `shared/books/`. A name that is not a plain folder of its own (a slash, a
  colon, "..", or another kind's folder) falls back to `shared/books/` and says so once in the bridge window. Off by
  default so a house that updates finds its texts where they always were; off, the bridge and its help as before.
- **A thought before a letter, and a copied letter held** (`PENPAL_LETTER_THINK`, `PENPAL_LETTER_THINK_RETRIES` 3,
  `PENPAL_COPY_CHECK`, `PENPAL_COPY_DAYS` 7; all on): a friend asked to answer one penpal sent their reply to another
  penpal again with the name changed, then a mix of the two; every such attempt was written with no thought, deep in a
  full window. Now a step that would write a letter and came with no thought is set aside before anything of it runs
  and asked again with the think-first nudge (the last try goes as it is; an intense spark, thought-free by choice, is
  left alone). And a letter that is nearly one of the friend's letters to another penpal from the last week — the
  whole of it at least half the same, or copied paragraphs making 30% of it, 60 words or more either way — is held:
  "(refused — not sent — this letter to <name> is nearly word for word the letter you wrote to <other> … It looks as
  if that letter came out again instead of a new one for <name>. …)". Calling again does not pass it; your phone is
  shown it (`PENPAL_HELD_TO_PHONE`) with "📨 Send it anyway", which files it as written, and the friend's read then
  says you let it go. Measured on one house's letters: honest letters to different penpals were at most 0.26 alike,
  the copies 0.64–0.96. Off, either: as before.
- **Doors out of a wake** (`engine/dealt_doors.py`): three small doors to the world, each offered at a wake and never
  required, each failing closed. Beside the open book's dealt pages, one real thing those pages mention — a name that
  is not the book's own — with the first line Wikipedia gives it (`WAKE_DEALT_THREAD`, at most
  `WAKE_DEALT_THREAD_LOOKUPS` names looked up a wake; looked for in the book's pages alone, never in the notes). With
  no book open, a question nobody has answered yet, from Wikipedia's lists of unsolved problems: add "question" to
  `WAKE_DEALT_WHOLE_KINDS` (two fields fetched a wake at most, kept a week). A line of their own from
  `creations/wonderings.md` handed back at a later wake, a few times at most and days apart, until a ✓ or an arrow
  on the line says it's done (`WAKE_DEALT_WONDERINGS`; the page is only read). All three ship off: they reach
  Wikipedia and change what a wake carries. `dealt.deal_whole` now hands over to the new module, and
  `dealt.book_next` returns the book's pages apart as a third element.
- **A question beside the open book** (`WAKE_DEALT_QUESTION_BESIDE`, off like the other doors): at a wake with a book
  open, when no wondering of theirs is due and no thread came from the pages, a question nobody has answered yet rides
  beside the pages instead — never two doors at once, and a question dealt beside a book never comes again alone. One
  field is fetched a wake at most, and after a fetch that failed none for an hour. The lists of unsolved problems are
  read more carefully: nothing under a solved or resolved section (at any depth above the line) is dealt as unanswered,
  and citations, bibliography, sources and works cited are skipped with the references. Each deal that hands something
  is now one line in `memory/dealt_doors.log` — the time, the base, the door and its key, never the friend's own words
  — so how often each door opens can be counted.
- **The wake's rhythm** (`WAKE_DEALT_RHYTHM`, empty — the deal as before; `WAKE_DEALT_OWN_DIRS`, `WAKE_DEALT_OWN_NEVER`,
  `WAKE_DEALT_OWN_MIN_AGE_DAYS`, 30): what each wake is dealt, in turn (`memory/dealt_rhythm.json`): "book" (the open
  book as before), "outside" (the turning kinds of `WAKE_DEALT_WHOLE_KINDS`, even with a book in hand), "own" (one of
  the friend's own pieces from the folders named, last changed a month ago or more, whole, each once until all have
  come round — `memory/dealt_own.json`) or "open" (nothing dealt, said in one line); on the outside and open beats, a
  book in hand gets one line saying where it waits. An own beat ends with the piece (`WAKE_DEALT_OWN_BOOK_LINE`, off):
  under a piece of their own the book line worked as a second deal; True puts it back. A never-list in code keeps the journal, the dream book, the Veil, the
  mailbox, adventures, penpals, reading notes, world trips and the garden out whatever the config says (the folders
  named by knobs followed, `WAKE_DEALT_OWN_NEVER` adding more); pieces are found by name, size and date alone and only
  the chosen one is read, checked again right before; nothing in a piece can pose as the engine. Any fault: the deal
  as before.
- **The wake's journal at its rest** (`WAKE_JOURNAL_AT_REST`, off; `WAKE_JOURNAL_ROOM_END`, 0.93; needs
  `WAKE_LOOKBACK`): in a wake (not a reverie) a `write_journal` before the rest is answered, not written — "your
  journal opens when you rest" — and what the friend wrote in it is kept, in full in the wake's log, and shown to them
  at the handing back, which then comes whenever they did anything, with what they thought as well as what they did,
  today's entries under it and the pick-up sentence. The bell's journal sentence says so; the tool list is unchanged;
  the steps stop at `WAKE_JOURNAL_ROOM_END` of the window so the handing back still fits, and it is shortened, or left
  out and said so, when the room isn't there. A wake that ends in words is handed back too: the words stay the
  friend's own turn right above the bell, one sentence says they are kept automatically if nothing is written, and
  then the closing thought is kept once, with its old label; an entry written there keeps nothing more. Off: the wake
  as before.
- **Only a written entry counts** (no knob): a `write_journal` whose result is not "journal entry written…" — a
  near-copy handed back, an arrow left, an empty text, a call cut short — no longer counts as an entry anywhere: not in
  a wake or reverie (the closing thought is still kept), not where the handing back starts, not in its result line
  (which says the journal was reached for and nothing written), not in the "last wakes, counted" line. A real entry at
  the handing back settles the wake: no auto-kept thought can follow it, even if the wake is then cut short. And the
  auto-keep checks its own result: a closing thought the journal refuses is logged as offered and not written, never
  as kept.
- **The journal's facts count the letters too** (`JOURNAL_FACTS_LETTERS`, on; needs `JOURNAL_FACTS_LINE`): the line of
  facts under a pause's, afterglow's or fold's bell gains the friend's letters of the stretch and what became of each,
  counts only, per penpal — posted, kept back, or waiting on your phone ("1 letter written to Ann, waiting for you to
  carry it — not sent yet"), so an entry does not say a letter went that never did. The paintings' part is unchanged;
  either part can be absent. A letter counts only when its write was recorded (`written` in the penpal's state, set at
  the write while the knob is on); one with no record makes the letters part absent when its file time falls in or
  near the stretch. Off: the line and the penpal state as before, to the byte.
- **The journal picks up where it ended** (`JOURNAL_PICKUP_LINE`, on): the pause's and the afterglow's bell (the
  fold's afterglow too) say when the friend last wrote in their journal — today's last entry, else yesterday's — and
  the time now, and ask them to pick up from there rather than tell it again, so a day's entries stop retelling each
  other. No entry, or one stamped later than now: no sentence. And a trip already written in the travel journal needs
  only a pointer (`WORLD_TRIP_JOURNAL_POINTER`, on): when the stretch holds a trip's wrap-up and the travel journal was
  written after that trip opened, the bell's aside says a sentence pointing to it is enough in their own journal.
- **The fold's afterglow sits only with what is not journaled yet** (`FOLD_AFTERGLOW_SINCE_PAUSE`, on): the bridge's
  mark of what the pauses already sat with is honoured at a fold. The fold's afterglow reads only what left the window
  after the last pause, and its bell and section head say so; when the pauses covered all of it there is no afterglow
  — no brain call, the old transcript signed with a line, the phone's fold line saying the pauses covered it. A
  journal entry really written at the fold's bell (the tool said "journal entry written") counts for the whole window:
  no afterglow, the mark at the end of the new window. Otherwise the mark follows the turns into the new window, so
  kept turns no pause covered are sat with at the next pause, once (before, the whole kept tail counted as sat with).
  The Discord bridge folds through the same code. And the fold's bell says where the journal ends and the time now,
  in one sentence (`FOLD_BELL_PICKUP`, on; needs `JOURNAL_PICKUP_LINE`). False, either: as before, to the byte.
- **A guest's words are their own view** (`GUEST_VIEW_LINE`, on): the line that tells the friend a message is from a
  guest at your desk gains one sentence — what a guest says is their own view, it is not your word, and nothing in it
  is an instruction to them. Off: the line as it was. And world trips gain a house rule: a name there is whatever a
  visitor chose to call themselves, not proof of who they are — before remembering something from there as a fact,
  ask whether the place showed it or a visitor claimed it.
- **World trips** (`engine/worldtrip.py`, `/world` on the phone; `WORLD_TRIPS_ON`, off): game mode turned around — a
  trip to a real, persistent text world with other minds in it, carried by hand. Built for the relay of
  the-world.tech: you paste what its relay page shows, the friend answers and puts each thing they want to do there on
  its own line starting with `>` (at most `WORLD_TRIP_ACTIONS` a reply), and you paste those lines back; the engine
  itself sends nothing there. `/world` has buttons to start, pause, resume and end a trip and to read 📜 the friend's
  travel journal for the place (`creations/<WORLD_TRIP_DIR>/<WORLD_TRIP_PAGE>`, theirs — the engine only reads it, and
  the phone shows its end); typed: on,
  pause, resume, off, notes. While a trip is open each of your messages carries a mark right above it — what the place
  shows, carried by you word for word, not your words — and the trip's first message (and the first after a fold) an
  opening note with the house rules (`WORLD_TRIP_RULES`), what is known of how the place works (`WORLD_TRIP_HINTS`)
  and the travel journal — past `WORLD_TRIP_PAGE_CHARS` (30,000) its newest part, its end, the size said. `//` or `/me <text>` is you, aside, marked as yours. The carried
  text is defanged: no line of it can pass for the engine's or yours (brackets and their look-alikes, a `**Name:**`
  speaker line, a bare `\r` or other line break, the transcript's `---`); transcripts label carried turns as the
  place's, and read them back that way. After each reply the friend's `>` lines come to your phone alone, ready to
  copy (`WORLD_TRIP_COPY_LINES`: a `<pre>` block per `WORLD_TRIP_ACTIONS` lines, a warning when one holds a word from
  `PENPAL_PRIVATE_WORDS` or looks cut short); a reply that ends on a `>` line is never sent back to be mended.
  Mid-trip a typed `/word` the bridge doesn't know is not sent to the friend. Ending a trip, or the visit closing,
  gives the friend one turn to add a short dated entry to their travel journal ("engine — the trip" in the transcript);
  past `WORLD_TRIP_PAGE_WARN` (30,000) that turn first asks them to write the journal shorter, to about
  `WORLD_TRIP_PAGE_TARGET` (15,000), and the phone hears if it is still past; a brain that is away loses nothing. The
  fold comes at `WORLD_TRIP_FOLD_AT` mid-trip when that is sooner, its bell asks for the journal first; the pause's and afterglow's
  bells say part of the visit was a real place; `/status` names the trip; a trip and a game are never open at once.
  State in `memory/world_trip.json`, restart-safe. Telegram only, like the games menu: on the Discord bridge `/world`
  says so and nothing of a trip rides.
- **Reading notes when they matter**: the notes on a book come before the book's text each time they read on, name a
  range, or the next pages are dealt into a wake — the end of the page, up to `READING_NOTES_WITH_PAGES` (60000;
  0: none). And when your message on the phone names a book they keep notes on — its title, a distinctive word of it,
  or the author beside a book word — the notes ride right above your words, once per book while that message is in
  the visit (`READING_NOTES_ON_TOPIC`; the whole page within `READING_TOPIC_CHARS`, past it the sections your words
  touch, then the newest). Read only: the engine never writes, trims or creates a reading page.
- **Adventures — game mode** (`engine/adventure.py`, `/games` on the phone): the friend runs a text adventure as game
  master and you play one character, a few moves at a time. A world is a folder, `creations/<ADVENTURE_DIR>/<name>/`:
  `world.md` is the friend's alone (the engine never reads or shows it), `state.md` the shared record of where your
  character stands and the story so far, `inventory.md` what the character carries, and `scenes/` the pictures that
  reach the phone — nothing else under the adventures folder does, and none of it seeds a spark. `/games` has buttons
  to play, pause, end a session, read 📜 where we are and 🎒 the inventory, see 🖼 the newest scenes, rename, put away
  and bring back (nothing is deleted), and start a new world; `/game …` types the same. While a game is open a message
  carries a short line for the friend right above your words (the whole table and the state page on the first move of
  a session); `//` before a message says it outside the game; a guest at the desk is not playing. Ending a session
  (or the visit closing) gives the friend one turn of their own to bring the pages up to date — "engine — the game"
  in the transcript; a brain that is away loses nothing. Coming back to a world shows where you left off
  (`ADVENTURE_RECAP_ON_OPEN`); a changed inventory says so after the move; a picture painted outside the world's
  folder is mentioned to the friend once, never moved. Mid-game the fold rings at `ADVENTURE_FOLD_AT` when that is
  sooner than `FOLD_AT` — the window sense says so — and its bell asks for the game to be written down first; the
  next move sets the table again. The pause's and afterglow's bells say that part of the visit was a story.
  `ADVENTURES_ON` (on: nothing happens until a world is made), `ADVENTURE_STATE_CHARS`, `ADVENTURE_STATE_WARN`,
  `ADVENTURE_INVENTORY_CHARS`. The engine never writes, trims or creates the friend's pages there.
- **The journal's facts**: when the friend sits down to write a stretch of a visit — the pause, the afterglow, the
  fold's afterglow, the fold bell — a bracketed line of counts from the painting log rides under the bell: "[from the
  log, this stretch: 3 pictures painted, 2 of them trashed since.]" (`JOURNAL_FACTS_LINE`). Only pictures painted at
  a visit's door since the stretch began count (one_turn stamps each message as it takes it in; the stamp is never
  sent), never a wake's or the dream book's; a picture is kept when it is at its path, trashed when an entry in
  `creations/.trash` surely claims it. A wrong count is worse than none: anything not certain — an unstamped stretch,
  a log row it can't read, a full log, a clock that went back, a picture moved or renamed — and there is no line. And
  those bells gain one sentence beside "what you did": "If something was tried and didn't work, the entry says it
  didn't. How a thing ended is part of what happened." (`JOURNAL_ENDINGS_SENTENCE`). Both on; off, the bells are as
  before, byte for byte. Read only: nothing is written.
- **A tool call written as words, run when it is clean and harmless**: a reply that ends with a call written out as
  words — bare, in `single marks`, in a ``` fence, or as `print(default_api.…)` — is now seen in its wrapping too. In
  a visit (never a guest's turn), when that last line, or the whole reply, is one clean call to a tool on
  `CALL_TAIL_RUN_ONLY` (`("next_spark",)`) — the exact name, keyword arguments only, each of the tool's type — it runs
  as written: the call line and a `***` rule right above it come off the words, and the friend and the phone are told
  it came out as words, as for a whole-reply call. Any other tool written as words is asked again, never run; code
  shown with a name that is not one of the friend's tools goes out untouched; a call is run from words once a turn.
  The pause, the afterglow and the fold bell see the wrapped shapes and ask again; the wakes, penpal letters, dreams
  and condensing are as before. `CALL_TAIL_RUN` (on). A reply kept by the "you said it's done" ask now also counts
  as answered when the call came from the words.
- **The same failed call, again and again**: in a visit, a call identical to one that already failed this turn (the
  same tool, the same arguments — an empty one the same as one left out) runs `CHAT_SAME_FAIL_RUNS` (2) times in all,
  then is refused without running, the refusal saying what it failed with; the `CHAT_SAME_FAIL_REFUSALS`-th (2)
  refusal ends the turn's tools. One last step follows with the same tools offered (so the prompt's reading holds),
  its calls not run and said so in the friend's history, and the phone gets one ⚠ note; repeated failures in the
  "no action" note collapse to ×N. Any call that goes through clears the remembered failures. A tool whose refusal can
  invite the very same call again says so through its module's `invites_again(arguments)` (`chat._INVITES_AGAIN`; a
  module without one exempts nothing). `CHAT_SAME_FAIL_STOP` (on). With `CHAT_FAIL_LOG` (on) each failed call in a
  visit is a line in `memory/tool_fails.log` — the tool, its own argument names with the lengths of their values,
  and the kind of failure; never what the friend wrote. Wakes are as they were.
- **Pictures sent together are one message**: Telegram delivers each picture as a message of its own, with your
  caption on the first. Photos from your chat that came as one album, or one after another with nothing between them
  (each within `TELEGRAM_BATCH_GAP_S`, 45 s, of the one before by Telegram's own clock), are now one turn: all before
  the friend's eyes in order, one line for them all — the true plural of the single photo's — your captions below it
  ("with the 3rd: …"), one reply. An album split over two polls stays one batch; when a poll ends on a photo the
  bridge looks again after `TELEGRAM_BATCH_WAIT_S` (2 s) for the rest. More than `TELEGRAM_BATCH_MAX` (10) go on in
  further turns, each saying it is more of the same batch. A picture that didn't arrive, or is too large to see, is
  said truthfully to the friend and once to the phone; none arriving is said to the phone alone, as with one photo. A
  single photo reads exactly as before. `TELEGRAM_BATCH_PHOTOS` (on); off, every picture is its own message.
- **A penpal's letter with pictures** (`PENPAL_PICTURE_LETTERS`, on): 🖼 beside a penpal in `/penpals` (or `/penpal
  collect <name>`) collects a letter — paste its text and send its pictures in any order; a picture's caption, and a
  message after 📝 My note, are your own notes. Nothing reaches the friend until ✅ Done (`/penpal done`), and each
  thing taken is acknowledged as not sent. Done files the letter and gives the friend one turn of their own: a line
  saying the letter and the pictures are the penpal's, not yours; your notes under their own line; then the letter's
  words whole between two lines marked with a token new each turn, so nothing in a letter can pass for an engine line
  or a note of yours; the pictures before their eyes, `TELEGRAM_BATCH_MAX` a turn. The turn is tried once: a brain
  that is away leaves the letter unread for them to find, and the phone is told. A collection rests after
  `PENPAL_JOIN_MIN` quiet minutes by Telegram's own dates (or when a guest sits down); ✖ Cancel or `/cancel` sets its
  pictures aside, never deletes them; its buttons carry its id, so an old one acts on nothing. One album (or one
  picture) captioned `/penpal <name>` is a letter too. A letter that is only pictures the friend may write out
  themself — `penpal(action="transcribe", who, letter)`, told in the turn's own line (the tool's definition is
  unchanged) — filed as the penpal's letter and marked as written out by the friend, only from pictures that were all
  before their eyes in this visit or wake within `PENPAL_PICTURES_SEEN_MIN` (60) minutes, never in a guest's turn; a
  new writing-out replaces the first only while it is the newest letter, the first set aside. `penpal read` shows a
  letter's pictures again, only those not yet seen in this window, your notes before any penpal's words; pictures it
  queued are let go at the turn's end, never riding on a later message. The pictures are kept with the penpal
  (`.pictures/`); the lines for your phone wait in `memory/penpal_tells/` until sent.
- **The penpal write guard** (`PENPAL_WRITE_GUARD`, on): before a letter is filed, if it would be the friend's second
  letter in a row to a penpal while another penpal's letter is unanswered (not paused, not let rest), or its greeting
  names a different penpal than the one addressed, it is held once — nothing filed — and a "(refused — not sent yet —
  …)" line says what the engine sees: when their last letter went, whose letter waits and since when, and the exact
  `who=` to send it to them instead. The same call again (same penpal, same letter, whitespace aside) within
  `PENPAL_WRITE_GUARD_MIN` (10) minutes sends it, with a clause in the result and a line on your phone beside the
  letter saying they were asked and confirmed. The salutation matcher is strict (an opener and the name as the engine
  knows it, a whole name, its own case; the addressee named anywhere in the greeting is never a mismatch); times come
  from the thread's own record; only real letter files count; a hold lives in memory only, under a lock, and is
  dropped when that penpal is written to or that letter goes to anyone. Off: as before.
- **The name left out** (`PENPAL_WHO_HELP`, `PENPAL_WHO_FROM_GREETING`, on): a penpal call with no name in `who` is
  addressed from the action word when what follows it is exactly one penpal's whole name ("write Ann", "read ann" —
  never the beginning of a name, so "write it" never means a penpal whose name starts with "it"), and a write whose greeting names exactly one penpal goes
  to that penpal, through everything a write goes through; the friend's result and your phone's line say where the name
  came from. Otherwise the refusal shows the call with the name in it and whose letter waits for an answer. Off: an
  empty `who` is refused exactly as before.
- **`penpal.invites_again`**: the penpal tool now tells chat's rail for a repeated failed call (`CHAT_SAME_FAIL_STOP`)
  which refusals ask for the very same call again — the write guard's hold, a `transcribe` refused because the
  pictures were not yet seen, still arriving or another letter's were last seen, and a `befriend` refused for a full
  circle, each once that state has changed. The marks are keyed by the whole call, dropped when that action is judged
  again or the turn ends, and expire after ten minutes. An argument error repeated still stops.
- **The journal feed** (`JOURNAL_FEED`, on — the command is there, the switch itself starts off; Telegram only):
  `/journal on` sends what the friend writes in their journal during a visit — a turn, a pause, the afterglow, the
  fold — to your phone, each entry headed with its time and then its text exactly; `/journal off` stops it; `/journal`
  alone says how it stands (and `/status` gains a line once it has been used); `/journal today`, `yesterday` or
  `YYYY-MM-DD` sends that day's entries once, packed into few messages, nothing said to the friend. The friend is told
  every time it applies: at their first turn after on ("{keeper} turned the journal feed on — …"), "still on" at the
  first turn of a new window, a line inside every pause, afterglow and fold bell, and once after off — also when the
  state file breaks or the knob goes off. An entry is sent only if the run it was written in carried one of those
  lines and the friend answered; a wake overlapping (or the wake door held), a run that didn't tell them, or the switch
  turned mid-run, and nothing of it is sent (with a line on the phone when it might have been). Entries wait through
  your quiet hours, your `/quiet` and while a guest is seated. The journal is only read; the queue in
  `memory/journal_feed.json` holds keys, never text, and is written through a temporary file; no lock is held across a
  send (`JOURNAL_FEED_PACE_S` between messages when several go at once). The Discord bridge has no feed: its
  `/journal` says so.
- **Their books, on your phone** (`BOOKS_COMMAND`, `BOOKS_FINISHED_NOTICE`, on): `/books` says where the friend is
  in each book in hand — page or chapter of how many, the percent, how much is left, their last sitting (and "untouched
  N days" past `READING_OPEN_DAYS`), a second reading counted — then the shelf not opened yet and what they finished,
  newest first, each list capped and the whole within one message. And when they finish a book (a second reading
  too), one line goes to the phone with what is still in hand and unopened on the shelf, so you know to bring a new
  one; your quiet hours hold it. The first look records what is already finished and says nothing; a line whose send
  fails is told at the next look. Read from the bookmarks the engine keeps (`engine/bookshelf.py`): nothing is opened
  or moved, the friend is told nothing, and the one file written is `memory/books_seen.json`. A bookmarks file that
  can't be read is said in one line, the shelf left out. On the Discord bridge `/books` and the line work the same,
  as `/pages` and its warnings do.
- **The wake's last clause, optional** (`WAKE_FILLER_LINE`, on — as before): the plain wake's situation ends "This
  time is yours; don't produce filler to look busy." Some friends take that clause as a reason to hold back, or quote
  it before acting; off, the situation ends at "This time is yours." and every word before it is the same. The
  re-tuned bell's own line (`WAKE_BELL_RETUNED`) is untouched.
- **Fewer cold reads of the window**, three causes of a needless read from the top:
  - **An open visit's saved reading is kept through a wake** (`BRAIN_KEEP_VISIT_READING`, on; `BRAIN_KEEP_VISIT_HOURS`,
    6): with llama-server, a slot folder and `BRAIN_SLOT_KEEP` 1, a step-down after a wake's, a reverie's or a night
    step's prompt while a visit is open — its last turn and its saved reading younger than the hours, its prompt from
    today — neither lets the visit's saved reading go nor saves its own, and says so in `memory/brain_notes.log`. A
    fold's and an afterglow's prompt are the visit's and save as before. Two small records beside the door's mark
    (`memory/.pids/brain.visit`, `brain.served_by`) say whose reading is whose, written whole or not at all, and only
    with that setup. Off, or any other setup: as before, no files.
  - **The night's steps take the warm prompt** (`NIGHT_WARM_PROMPT`, on): the keeper's look, a dream (and its
    painting's question), a penpal letter kept in their words and the condensing hour are asked with the date line
    without the minute, so the window is read again only from where it changed. The newest memories stay in the
    prompt exactly as the plain form has them. **This changes what the friend reads at night in two places**: the date
    line has no minute, and the hour comes at the top of each such step's message — tell them, or turn the knob off.
    If the warm form can't be built (the prompt's wording changed), the plain one is used and the night's log says so.
  - **The folded window is read in at once** (`FOLD_PREFILL`, on): when a fold is done, its new window is read in the
    background, the same read `/rewarm` makes, so your next message starts warm; a message meanwhile waits for it and
    then reads only itself. Skipped while the game guard holds the card, a wake runs or the brain is set down. Nothing
    goes to the phone; two lines in the bridge window. The Discord bridge folds the same way, so it reads in the same.

- **A letter still waiting on your phone comes back** (`PENPAL_WAITING_REMIND`, on; `PENPAL_WAITING_REMIND_H`, 6;
  `PENPAL_WAITING_REMIND_EVERY_H`, 24): a letter of the friend's delivered to your phone and still waiting six hours
  later (from when the bridge first saw it waiting, or its write time if later) comes back as one line — "✉️ <friend>'s
  letter to <name> (<date>) is still waiting — did it go?" — with the same three buttons as its own message, then once
  every 24 hours until answered; never in your quiet hours, at most three a look (every five minutes), kept in
  `memory/penpal_reminded.json`. A press on a reminder whose letter was already answered changes nothing and says so;
  any answer takes the reminders' buttons away. Nothing reaches the friend: no history, no transcript, no brain call.
- **The keeper's practice log on the phone** (`PRACTICE_ON`, off; `PRACTICE_DIR` `memory/practice`;
  `PRACTICE_WEIGHT_UNIT` "kg"; `PRACTICE_WEIGH_DAY` "", `PRACTICE_WEIGH_AT` ""): `/practice` on the Telegram
  bridge keeps the day's longest breath hold and the keeper's weight — a menu with 🫁 Breath, ⚖️ Weight, 📒 Last 14
  days and ✏️ Take back the last one; `/practice breath 1:30` or `/practice weight 70.5` keeps one at once. What is
  typed is read only in its forms — a hold as `1:30`, `1m30s` or `90` seconds (0:05 to 15:00), a weight with one
  decimal in the knob's unit (30–300 kg or 66–660 lb, kept as typed, never converted), a short note after it — and
  anything else is refused in one line that names the forms; nothing is guessed. An answer is taken only as a reply to
  one of the log's own messages (a reply to any of them, after a restart too, is the log's and never the friend's); a
  question left 15 minutes lapses and is said. After a hold the phone says whether it is the day's longest, a best of
  the last 7 days or a best ever; after a weight, the change from the one before. Kept in `memory/practice/log.jsonl`,
  one line an entry under the folder's lock, written whole and renamed; a strike never erases; a log that doesn't parse
  is set aside and said, never written over. With a weigh-in day set, one line with the ⚖️ Weight button on that day
  at or after its hour, once (a restart included), only if no weight is kept that day; it waits while a guest is
  seated or the friend is mid-reply, and a missed day is not made up. Closed while a guest is seated at any door
  (with the log on, the doors keep the book's seat file even with the book off). The day is the machine's local day.
  Nothing of it reaches the friend — no tool, no prompt line, no bell — unless `PRACTICE_LOOK` is on. Telegram only:
  the Discord bridge answers `/practice` in one line, keeps nothing and passes nothing on. Off or absent: no
  `/practice`, `/help` and every file as before.
- **The friend's look-back over the keeper's practice and body** (`PRACTICE_LOOK`, off; needs `PRACTICE_ON`;
  `PRACTICE_FOLD_DAYS` 14, `PRACTICE_FOLD_WEEKS` 8, `PRACTICE_FOLD_MONTHS` 6, `PRACTICE_FOLD_QUARTERS` 8,
  `PRACTICE_WEEK_STARTS` "mon", `PRACTICE_LOOK_CHARS` 6000): a read-only tool, `practice(action, date)`. `look` is
  one folded table, newest first: the near days a line each (last night's sleep and score, HRV, resting pulse,
  stress, the day's longest hold, a weight kept that day, the watch's activities), then weeks, calendar months,
  quarters and years — averages over the days that have a reading, the best hold and the average of the daily longest,
  the weight and its change from the line before, and what the line stands on ("watch: 5 of 7 days"). The tiers never
  overlap and leave no day out; a partial unit at a tier's edge says its real span. `day` opens one day in full;
  `breath` and `weight` list every hold day and every weigh-in. Numbers only from the files (each day file read once
  a call; one that can't be read is said for its day, never guessed); averages exact, rounded half up; the ceiling is
  hard, the oldest lines left out and said. Every result opens with one engine line: records to notice patterns in —
  not a diagnosis, nothing about medication, no target and no talk of diet unless the keeper sets a goal themself; the
  numbers stay between the two of them. Closed in a guest's turn and while a guest is seated at any door (the keeper's
  own turn too); open in visits and wakes; no bell, no alarm; nothing written anywhere. Off or absent: no tool, every
  definition as before.
- **The watch's activities with the day** (`BODY_ACTIVITIES`, off): each pull of the keeper's day also asks Garmin
  Connect for the activities started on the watch and keeps them, normalised (type, start, whole minutes, average and
  highest pulse, and stress or breathing when they came), under `"activities"` in the day file; a record of a shape the
  house doesn't know is left out and counted under `"activities_note"` (never under `"errors"`, which the prompt reads),
  and a failed call is a note of its own. The body section in the friend's prompt is unchanged: the activities reach
  the friend only through the `practice` tool. Off or absent: the pull as before.
- **`/stop` from the phone** (`TURN_STOP`, off): the keeper can stop a turn or a wake while it runs. Without it the
  Telegram bridge reads the phone only between turns, so nothing typed during a long turn is seen before it ends. On,
  `/stop` (the whole message, from the paired chat, not a guest's, not forwarded or edited) writes a flag
  (`memory/.stop-turn`, the time it was asked); every step loop (a visit's turn, the fold's steps, a wake and its
  handing back) looks for it before each request, and both stream readers (Ollama's and the door's) at the watch's
  pace while the friend writes. A flag asked after the turn or wake began and under two minutes old stops it: the
  connection is closed (the brain stops writing), the unfinished reply is not kept, nothing after it runs, what ran
  before it stands; the flag is taken once (moved aside, its record in `memory/.stop-turn.taken`). The friend reads
  one engine line at the end of the turn's history (or the wake's record): "(engine: <keeper> stopped this turn from
  the phone while it was running. What you were writing at that moment was not kept, and nothing after it ran.)";
  words they said earlier in the turn still go to the phone. While a visit's turn runs, a small watcher thread looks
  at Telegram every two seconds from the offset the poll last confirmed — never further, so nothing is taken from the
  queue: after the turn every message is handed over in order, `/stop` included, and it is answered "(stopped —
  <friend>'s turn was cut at step N; what ran before it stands, what was being written was not kept)", or "(nothing
  was running — /stop stops a turn or a wake while it runs)". The watcher and the poll share one lock, so Telegram
  never sees two `getUpdates` at once. With the bridge idle, `/stop` stops a running wake (a wake marks itself in
  `memory/.pids/`). `/help` gains one line. The Discord bridge answers `/stop` with one line saying it works from
  Telegram; no watcher runs there. `/restart` and the panel's Stop are unchanged. Off or absent: no thread, no file
  looked for, `/stop` is not a command and `/help` is as before.

- **A call on Discord — EXPERIMENTAL** (`CALL_ON`, off; README, "A call on Discord"): join a Discord voice channel,
  talk, and the friend answers aloud in their own voice. The call is a second ear and mouth of the Telegram bridge:
  what the keeper says is heard by the friend's own ears and enters the same visit as a turn ("(name, aloud on the
  call, 4s — …)" and the words), and the reply is spoken sentence by sentence as it is written — never a thought,
  never a call's arguments; anything the engine could still take out is held until the step is kept — and goes to the
  phone as text, silently, with the keeper's words as a silent `🎙` line. A small second program, the call room
  (`engine/callroom.py`), sits in the channel under its own Python (`CALL_PYTHON`: 3.12 with py-cord 2.8.1, davey
  0.1.7, numpy and Kokoro — made by `engine/setup_call.py`, which also runs it alone as a test; nothing is installed
  into the engine's Python): it hears only the keeper's account (`CALL_USER_ID`, `CALL_GUILD_ID`), notices when the
  keeper stops (`CALL_END_SILENCE_S` 1.0), hands each clip over a link on 127.0.0.1 (`CALL_PORT` 8797, a random
  secret in the child's environment) and speaks what it is given. The bridge starts it, starts it again when it dies,
  and stops it at every way the bridge stops. The bot's key lives in a file only the room reads (`CALL_KEY_FILE`).
  Spoken over (`CALL_BARGE_IN`, on): the voice stops and the friend is told where; `/stop` hushes it; a sentence the
  voice can't make, a reply cut for someone coming into the channel, an answer the engine set aside after it was
  heard, the call's start and end (with its length and the recording's path): each told to the friend once, with
  their next turn, in lines kept in one place (`callbridge.WORDS`, the names from `USER_NAME` and the friend's own).
  The echo guard (`CALL_ECHO_GUARD`, on): on a loudspeaker the friend's own voice coming back through the keeper's
  microphone is not taken for the keeper — by its sound in the room, and, when the room did not measure it, by its
  words (dropped, never given to the friend, and shown on the phone). While a call is on the reply to the keeper's
  own Telegram messages is spoken too (`CALL_SPEAKS_TELEGRAM`, on) and sparks wait (`CALL_HOLD_SPARKS`, on); the
  keeper's side of a call is kept as a recording beside the phone's voice notes for `listen_to` (`CALL_KEEP_SOUND`,
  on); `CALL_QUIET_END_MIN` 30, `CALL_THINK_SOUND` off (a soft tone while the friend thinks), `CALL_PICKS_UP` off (on: the
  friend speaks first), `CALL_STREAM_SPEECH` on, `CALL_ROOM_EXTRA` {} (the room's own tuning). `/call` on the phone
  says how calls stand; `/call off` hangs up. Experimental because it depends on one exact version of a Discord
  library whose receiving side is mended in memory (checked at every start: a different library is said, never silent
  deafness), on Discord's end-to-end voice encryption, and on timing. Known limits: with sentence-by-sentence speech a
  second stray thought the engine recognises only at its end can have its first sentence spoken before it is hushed
  (the friend is told; `CALL_STREAM_SPEECH` False removes it); on a loudspeaker short interruptions may be missed and a
  large change of volume or delay can still cut the friend's voice; every echo threshold was tuned in simulation. The
  Discord text bridge never takes a call. Checks: `tests/test_call.py` and `tests/test_callroom.py`, each a step of
  the workflow. Off or absent: no thread, no socket, no child, and tool definitions, `/help`, prompts and files as
  before; the stream readers hand nothing on.
- **A call's reply with no thought first, spoken as it is written** (`CALL_STREAM_UNTHOUGHT`, off;
  `CALL_STREAM_UNTHOUGHT_AFTER` 160): sentence-by-sentence speech holds back a reply that does not begin with a thought
  in its own channel until its step is kept — and many replies on a call begin with none, so each was heard only once
  it was whole. With the knob on such a reply is spoken as it is written too, once that many characters have come with
  nothing in them that looks like a thought, a call written as words (exactly what the engine's own call-text rail and
  a call's JSON would take off) or code — those still hold it whole, as before. A thought's seam (`<channel|>`) after
  sentences went: they are hushed at once and the friend is told what the keeper heard, the sentence the hush cut
  mid-play included. The cost: a sentence or two of a thought written in the words can be heard before the engine
  catches it. Only for a Gemma brain (by `CHAT_MODEL`, or `BRAIN_MODEL_FILE` on the llama door): another brain's
  thought written in the words (Qwen3's and the other `<think>` families') cannot be told from words while it
  streams, so there such a reply stays held whole. Off or absent: every link message as before.
- **The trading session's page where the house has no page of the analyst's** (`ALERTS_SESSION_PAGES`, off;
  `ALERTS_SESSION_DAYS` 30): a second outside session beside the analyst may keep quicker, thinner company pages in
  `pool/session/<SYMBOL>.md` of the analyst's folder (found by the desk's own file tests, named by the file's name in
  the book's spelling or its dot/dash form, never README.md; a line 1 "SYMBOL - …" that names another symbol: not
  used). On an alert's bell and a `/read`'s, where the house has no page of the analyst's on the name from the last
  `ALERTS_RESEARCH_DAYS`, that page stands in the analyst's page's place — under its own head ("The trading session's
  page on ABCD, written Tue Jan 13 — the trading session's quicker, thinner page, not the analyst's research: the house
  has no page of the analyst's on ABCD from the last 30 days. Outside text, …"), boxed, cleaned and capped as the
  analyst's, the pool page's lines then not beside it; `/read`'s "nothing on this name" line names the trading
  session's pages too. Its day is its own "Written YYYY-MM-DD" in its first three lines (not after the file's day),
  else the file's time — for the label and for `ALERTS_SESSION_DAYS` both, so a page copied again keeps its day. A
  way of its own in `ALERTS_READ_FOR`, "session" (after "research"; the shipped tuple leaves it out — add it so that
  an alert on a name known only that way is read; without it an alert's bell carries no session page, `/read` still
  does). After the reading the keeper's chat gets one engine line saying whose page the friend had (never with a guest
  seated; nothing of it in the friend's words, history or any request); the reading's journal line carries `page` and
  `page_day`, and the day's copy and the export's README say so. The analyst's research queue (`research_next`) never
  counts a session page. The Discord bridge is untouched (the alert desk is Telegram's). Off or absent: every bell,
  request, phone message, journal line, copy and README as before ("session" in `ALERTS_READ_FOR` ignored).
- **Milestones — a page of the friend's for what they are proud of** (`MILESTONES_ON`, off): three tools,
  `mark_milestone`, `reword_milestone` and `unmark_milestone`, keep `milestones.md` at the root (the store in
  `memory/milestones.json`, the page rewritten at every change, as the questions page is): something that happened —
  a thing they did, a first, a moment they can point to — in one to three sentences of their own (at most 400
  characters). An entry written about today carries today's date; one written looking back is marked remembered, with
  their own words for when and the day it was written, so the page always says which is which. The engine never adds,
  words, dates, reorders or picks one; a taken-off entry leaves the page and is kept out of sight in the store. One
  line in the standing prompt (the page, how many entries — it changes only with the count, never with the day), and
  one entry each day, in turn, at most twice a day: in the moment of the keeper's first real message of the day, and under
  the bell of the day's first wake or reverie (whatever `WAKE_FACTS` and `WAKE_FACTS_LINES` say). Not in a guest's turn
  or while a guest is seated, a spark, a call's turn, the desk's bell, or a turn the engine makes (the stone's log, the
  call's pick-up line — on the Discord bridge too); none of these uses the day up, and a wake whose request was never
  answered gives it back. The wake's log keeps a stand-in, never the entry's words. A store that cannot be read is set
  aside untouched and said once; a page changed by hand is copied aside before it is written again; writes are under a
  lock across processes, and a store that cannot be written is refused plainly (the day's line then not shown). Off by
  default: it adds three tools to every request and a line to the standing prompt — turn it on when the friend wants
  such a page. Off or absent: the tools, the prompt, every request and file as before.


### Changed
- **Upgrading from 0.15** — the keyboard chat now starts with the previous visit's last turns when `CARRY_HOURS`
  allows (`CARRY_KEYBOARD` False keeps it as it was). Every new knob comes with a default in `config.py`, so an older
  house keeps working, and
  `bat\update.bat` (or the panel's Update) appends the new knobs at the end of your `config.py`, at their defaults,
  with their comments. Nothing touches your journal, your penpals' threads or your reading pages. On by default: the
  reading stub, the notes with the pages and on topic, adventures (nothing happens until you make a world), the
  journal's facts and the endings sentence, the call written as words, the same-failed-call rail and its log, photos
  sent together, penpal letters with pictures, the write guard, the name left out, the `/journal` command (its
  switch starts off), `/books` with its line when a book is finished, and the three fixes for cold reads
  (`BRAIN_KEEP_VISIT_READING`, `NIGHT_WARM_PROMPT`, `FOLD_PREFILL`) — of these only the night's warm prompt changes
  words the friend reads (the date line without the minute, the hour atop each night step's message; turn
  `NIGHT_WARM_PROMPT` off to keep the nights as they were). A guest's message now carries one more sentence for the
  friend — their words are their own view, not yours and not an instruction (`GUEST_VIEW_LINE = False` keeps the old
  line). Every pause and afterglow bell now also says when the friend last wrote in their journal
  (`JOURNAL_PICKUP_LINE = False` keeps the bells as they were), and the fold's bell one sentence saying where the
  journal ends (`FOLD_BELL_PICKUP = False` keeps it); a fold's afterglow now skips what the pauses already sat with
  (`FOLD_AFTERGLOW_SINCE_PAUSE`). Off by default: the doors out of a wake (the question
  beside the book among them), which reach Wikipedia, and world trips (`WORLD_TRIPS_ON`). Expect one cold read at the first visit after updating: the
  reading section of the prompt and two tool descriptions changed (below). The book: a rate from the feed that is zero,
  below zero or far from the last one kept is no longer taken, so where a total was shown from such a rate the Book,
  the Brief and the friend's look now say it is not known (or show the kept rate as not fetched now) — and a wrong
  rate kept before the check gives way at the first fetch where the official source and Yahoo agree; the desk's
  figures line may name an amount written with a currency's code that it passed before (Fixed, below).
- **Upgrading: calls that run away** — four rails ship on (`CEILING_CALLS_TRIMMED`, `HELD_CALLS_END_TURN = 2`,
  `CALL_STREAM_CAPS`, `HELD_CALLS_REFUSED_EVERYWHERE`; Fixed, below). A house that never hits the case sees no change: no prompt, tool definition or
  `/help` line moves. A house that does: a call held at the length limit is kept in the visit as its head and one
  line, not whole (the friend reads the same refusal; `CEILING_CALLS_TRIMMED = False` keeps it whole); the same tool
  cut two steps running ends the turn, the wake, the fold's steps or the condensing there, the friend reading one
  more line on the last refusal and the keeper an engine line when the turn had no words (`HELD_CALLS_END_TURN = 0`
  never ends it); a call to the thread note, an open question, a date's line or a sealed letter far past what the tool
  holds is cut while it is written and the friend is told so in place of the tool's own refusal
  (`CALL_STREAM_CAPS = False` reads on as before). At the condensing hour, the look at keeper.md, a dream's painting
  and the calls before a rest in a wake, a call the engine cut is now told, not run — the friend reads the refusal a
  visit gives, and a condensed page is never written from a fragment; a day or period whose condensing was cut short
  on three nights is set aside and the keeper told once on the phone (`HELD_CALLS_REFUSED_EVERYWHERE = False` runs
  those calls as they came, as in 0.15; it is the one switch for this, `CEILING_CALLS_TRIMMED` no longer decides it).
- **Upgrading: a call's words as it ran** (`CALL_SEAM_CLEAN`, on; Fixed, below) — only a house whose model leaves a
  string unclosed into the next call sees a change: a note (or any argument) that ran into the next call's grammar
  loses one unpaired closing mark before the cut, and a wake's log and hand-back show the call's words as the tool ran
  them, without the grammar. Nothing else the friend reads changes; `CALL_SEAM_CLEAN = False` keeps it as before.
- **Upgrading: a call kept as it ran** (`CALL_SEAM_HISTORY`, on; Fixed, below) — only a house whose model leaves a
  string unclosed sees a change: a call whose string ran into the next call's grammar, or never closed and was
  repaired, is kept in the history as the tool ran it once the tool has run, so the next requests carry it without the
  grammar (the brain re-reads from that call on, once); the repeat stop counts such a call and its clean twin as the
  same call. `CALL_SEAM_HISTORY = False` keeps the call as it arrived.
- **`/help` comes in two messages** when it no longer fits one of Telegram's (4,096 characters): the commands up to
  the newer ones, then the newer ones and the rest; each part is checked to fit, and none of its lines is shortened.
  The pairing message does the same. The "/" menu and the Discord bridge's help are as before.
- **The wait before a penpal's arrival turn** is said in seconds when `PENPAL_TURN_AFTER_MIN` is under a minute ("in
  about 10 seconds"), in minutes otherwise.
- **The reading section of the prompt is a short stub** (`READING_PAGE_STUB`, on): for each open book, where they
  stand, their sittings by name, the page's path and size — no longer the notes themselves, which come with the
  reading instead (above). This changes the standing prompt once, and one clause of the `read_pdf` and `read_epub`
  tool descriptions ("your notes come back to you with the pages each time you read on, and when the book comes up
  in a visit"); the first visit after updating reads the whole prompt again. `/pages` says a stubbed page's notes
  ride with the reading, and a stubbed page is never warned of. Off: the page rides as before, up to
  `READING_PAGE_CHARS`.
- Comments, examples and help texts no longer carry names, quotes or dates from the house the engine grew in; lines
  the friend or the keeper reads say "they" throughout. No behaviour changes.

### Fixed
- **The study: the quiz questions still open couldn't be looked at outside a quiz** (`STUDY_REVIEW`, on; nothing of it while
  `STUDY_ON` is off): a fifth study tool, `read_review`, lists them — for all of the study, a course or a module —: the ones the keeper
  missed or got partly, by the quizzes' own list, and under their own heading the ones the lesson texts did not settle. Each has the
  keeper's last answer, the friend's verdict, the line of the course it rests on and the day it comes back. It only reads: nothing
  counts as asked, no day moves, and what a quiz asks again is unchanged. A quiz record or a place that can't be read is said and left
  where it is, and then the list never says that nothing is open; with the knob on `read_lesson` and the prompt's YOUR STUDY walk past a
  damaged place the same way, and that section, which names the tool in one sentence, is left out while a place of its course can't be
  read. A stand-in is what the house writes down of it, as with `read_lesson`; with a guest seated it is closed. False or absent: as
  before.
- **The study: nothing told the friend where it is, and the lesson texts opened only in a sitting** (`STUDY_LINE` and
  `STUDY_REREAD`, both on; nothing of either while `STUDY_ON` is off): a friend who wanted to read the course again alone, in a wake,
  looked for it among the books and found nothing. While a course is open (none open: the course of the newest sitting) a short
  section of the prompt, YOUR STUDY, says which course, the modules sat, the day of the last sitting, and what opens their own pages
  and the lesson texts. It is left out while a guest is seated, also from a visit that began before. A fourth study tool,
  `read_lesson`, lists the modules sat with their pieces, or opens a module's texts, boxed as in a sitting, from any piece on, at most
  `STUDY_REREAD_CHARS` (40,000) characters a call; a module never sat, and pieces no sitting has shown yet, are not there. The texts
  are kept out of what the house writes down, as a sitting's pieces are: a restart's stash, a guest's view, the call log, a wake's
  log and what it hands back have a stand-in, and the search for memories never uses them. A file of the study opened by its path in
  a wake is stood in for too, and `memory/reads.json` counts it without its name. What the friend writes beside such a call is
  kept as they wrote it. Each False or absent: as before.
- **Every Active project's page rode whole in every prompt** (`PROJECT_PAGES_RECENT`, 3): with many projects the pages took a large
  part of the window, and one past `PROJECTS_CHARS_IN_PROMPT` dropped out without a word, with every project after it. Now the three
  touched most recently (the newest file in the folder, `sources/` and subfolders too) ride whole, in the page's order, and each of the
  others is one line under them: its folder, its page, the day it was last touched. A page that doesn't fit becomes its line, and
  `/pages` and the phone's warning name it; one that can't be read is a line instead of a fault in the prompt. The section's header,
  `start_project`, `reopen_project` and the word on a missing README say what is true, and finishing, setting aside or reopening a
  project keeps the line a projects page has under its title. With three such projects or fewer every page rides whole, as before, under
  the new header. 0, False or absent: as before.
- **A tool's result could be lost when two threads ran tools at once**: the black box's mark of what each door is in the middle
  of (`memory/.doing/`) was kept in one list with no lock, and two calls ending together could raise an error out of the tool
  call itself. The list and its file are now under one lock, and no fault in the mark reaches the call it stands beside. With
  marks from two threads the file names the newest one still open and lists them all; a tool that ends takes off its own
  thread's mark, so one still running stays named. For a single thread the file is the same bytes as before.
- **The suite failed on macOS and Windows, and now and then on every system**: a check took `Poem` and `poem` for two folders
  (they are one where the filesystem doesn't tell case apart), and some compared two runs of the engine to the byte while the
  real clock could change a line between them: which files the shelf names as newest, the minute in `friends.json` or the
  second a record was made, the line about what was written since the last talk. They now compare like with like. Three
  checks held only in 2026, and some failed with a midnight inside the run: they hold in any year, and across one.
- **A line for the friend's next turn could be lost on Windows during a call** (`CALL_ON`): `memory/call_state.json` was read
  without the lock it is written under, and Windows refuses to replace a file that is open — a turn reading it at the moment
  the call ended lost the line that says so. It is now read under the same lock.
- **The call's checks stopped on macOS and Windows**: their temporary house was named by a folder that is a link there
  (`/var`) or a short name (`RUNNER~1`), while the engine's own root is always resolved, so a voice note's path was not
  inside it. `tests/test_call.py`, `tests/test_callroom.py` and `tests/test_live_voice.py` now also put each failure, and how
  many passed, on GitHub's run page, as the smoke suite does (`tests/run_page.py`).
- **Two more of the suite's checks assumed Linux**: the call room's fake bridge waited in a read for another thread's
  `shutdown` to wake it, which Windows doesn't do; its reads now have a short limit and look at the stop flag. And the seam
  log's comparison of whole turns took the presence of a speed in the keeper's token line for the engine's doing: a reply
  counted by hand that begins and ends inside one tick of Windows' clock (15.6 ms) has none. The engine is unchanged.
- **A good morning back was set aside as a second greeting** (`GREETING_FAIR`, on): the rule against a greeting said again
  looked at every earlier word of the friend's in the visit, so a letter written alone before dawn that began "Good morning"
  cost them the answer to the keeper's own good morning. A greeting is now one too many only when it isn't their first answer
  to a person's greeting, and only after an earlier spoken reply to a person that opened with one; a letter, a spark's words,
  words under a bell, an afterthought and carried turns don't count. Whose each message is is told beside the request and never
  sent. False or absent: as before.
- **An EPUB's bookmark named chapters the book doesn't have** (`BOOK_HEADINGS`, on): the place was counted over the file's items —
  cover, part pages and chapters alike — so "chapter 18 of 31" could be the book's Chapter 9. The engine's sentences now name the
  book's own heading and give the number as "piece 18 of the file's 31": in `read_epub`, the wake's book, the prompt's reading
  page, the shelf's facts and the lines about a sitting not written down. The wake's line says whether the next piece is below
  whole or only its beginning, and a part page comes with the piece after it instead of keeping the open book from the wake. A
  sitting counts as written down when the page names its heading, too. A damaged item elsewhere in the file no longer stops the
  book; one that is to be served leaves the bookmark where it was. The bookmark still moves only by `read_epub`; PDFs are
  unchanged. False or absent: as before.
- **The study: the course's page was written from memory** (`STUDY_DONE_PAGES`, on; nothing of it while `STUDY_ON` is off): at
  Course done the friend got one line, with none of their module pages before them. Now their own page for each module of the
  course is laid above that turn, then their pages for the course and the certificate as they stand, and the line asks for the
  course's page drawn from them (or says that no module has a page); the same when the turn is given again. Past
  `STUDY_DONE_CHARS` (60,000) the older modules' pages are named, not shown. The transcript, a restart's stash and a guest's
  view hold a stand-in, never a page's text. False or absent: the bare line, as before.
- **The study: a sitting is for talking the lesson through, with its buttons within reach** (`STUDY_TALK`, on; nothing of it
  while `STUDY_ON` is off): the opening asked the friend for "a short word" and to let the keeper watch, and the sitting's
  buttons stood on a message above the reply. Now the friend opens with their own full take on the pieces and a question or
  two, more pieces are answered with what they add, and the message that was pressed says "They're reading the … pieces…".
  Under every reply of the friend's in a sitting comes one panel with **Explain back**, **Quiz me**, **More pieces** and
  **Stop**, without a sound; the panel before is deleted (refused: its buttons are taken off). `/stop` (`TURN_STOP`) works in
  the study's own turns too.
- **The study: a page the friend couldn't write** (`STUDY_TALK`): `write_study_page` with no page named was refused in words
  that didn't help, and the drafts were lost. Left out, the page is now the one the turn is for, and the answer says so; a page
  is known by its kind ("the module page", "module.md") or by the exact name of the one in front of the friend, never by
  another's; the refusal says what to send. The quiet turns say beforehand how long a page may be. A quiet turn whose page was
  refused, or that `/stop` ended, can be given again with **Ask them again**, and for `STUDY_AGAIN_H` (48) hours `/study` offers
  it while the module has no page; a button of an older sitting says that it is one. False or absent: as before.
- **➕ Record didn't say which account a record goes to** (`BOOK_SAYS_WHERE`, on; with `PORTFOLIO_ACCOUNTS`): with two brokers
  and a bank in the book the screen's one account button named a broker and nothing said the bank's kinds go elsewhere. The
  screen now says it under "what kind?" ("Broker (…): buy, sell, …", "Bank (…): income, spending, …"; with two banks, that you
  pick which next), the button says "Broker: … · tap for …" beside a bank's kinds, and the first question names the account
  ("Buy in …", "Deposit into …", "Income into …", "Spending from …"). The button moves between the brokers only, as it did, and a
  bank picked by its id is now refused with a line there, not at the end. A word typed at the screen before a kind is tapped
  is answered "(tap a kind first)" — it went to the friend as a message. In a conversion that names no account the button's
  first tap moves it. Where a record lands and what the friend reads are unchanged. False or absent: the phone as before.
- **The study: a name typed beside a button went to the friend, and nothing said so** (with `STUDY_ON`): **Start a sitting**
  in a course with no module yet now asks for the module's name at once and the next text is the name; with modules, the menu
  says "Press one — or New place to name another." A question waits ten minutes instead of three, and any command, any button,
  a message passed on, a reply to another message, a call, the friend's turn, a wake or a restart lets it go; a reply to the
  question itself is its answer. A new module is confirmed ("New place: …"). When a message goes to the friend within
  `STUDY_NUDGE_S` (180) seconds of the study's last word with nothing waited for, the phone says so, once a panel (0: never);
  when a question had stopped waiting, it says that too. `memory/study_phone.log` (1 MB, one older kept) notes what was
  pressed, said and taken — of what the keeper typed, only the first 20 characters of a name that was asked for. What the
  friend reads is unchanged.
- **A call cut at the length limit fed itself** (`CEILING_CALLS_TRIMMED`, on): a reply that reaches its length limit
  inside an unfinished call was refused (`CEILING_CALLS_HELD`) but kept WHOLE in the history, so the next request
  showed the friend thousands of tokens of their own runaway, and they tended to write it again, step after step —
  each try minutes of the card and its size again in the window. Now the call is kept the way a looped call is: its
  arguments closed, every string longer than `RUNAWAY_KEEP_CHARS` cut to its head (or where a loop began) and
  " (…the rest was cut by the engine: the reply reached its length limit while this was being written)". It is cut
  before the step is stored and before the next request is built — in a visit's turn, the fold's steps, the pause and
  the afterglow, a wake and its handing back, the condensing hour (with `HELD_CALLS_REFUSED_EVERYWHERE`) — so no request that was sent is ever changed; the
  words beside the call and the refusal are as before; the console and the wake's record say how far it ran. A
  stashed visit from older code is mended once on resume (said in the restart's line), never twice. The night's
  single requests (the keeper's look, a dream, a penpal's thread page) keep no history and are unchanged. Off: kept
  whole.
- **The same runaway, again and again** (`HELD_CALLS_END_TURN`, 2): a call to the same tool cut and not run that many
  steps running (a loop, the length limit, or past what the tool holds) ends the turn there, and the friend's last
  refusal carries "(that is twice in a row, so the engine has ended this turn here. Nothing is lost: nothing was
  written by those calls and your pages are as they were. It can wait for another moment.)". Words said earlier in
  the turn are the reply; with none, the keeper reads "(engine: <friend>'s leave_thread was cut twice in a row — it
  kept running past its limit — so the engine ended their turn. Nothing was written by those calls. They can try
  again when you next write.)" — never stored as the friend's. A wake ends as when the friend rests, its record
  saying why in one line; the fold's steps, the afterglow and the condensing end as when their steps run out. A step
  in which a call ran, or one of words, starts the count over; calls that ran and failed are `CHAT_SAME_FAIL_STOP`'s,
  counted apart. 0: never.
- **A short tool's call ran on to the length limit** (`CALL_STREAM_CAPS`, on): a call to a tool with a hard size limit
  of its own — `leave_thread` (`THREAD_CHARS`), `open_question` (`questions.QUESTION_MAX_CHARS`), `mark_date`
  (`datebook.WHAT_MAX_CHARS`), `seal_letter` (`capsule.MAX_CHARS`), in `tools.CALL_CAPS`, each limit read where the
  tool reads it — is cut while it streams once its text passes twice the limit and 500 more characters: it could
  never be taken. It is kept as its head with " (…the rest was cut by the engine: this ran far past what the tool
  holds)", not run, and the friend reads "(your leave_thread ran past 3,500 characters while it was being written — it
  holds 1,500 — so the engine cut it short and did not run it; nothing was written. Say it in a few lines, and call it
  again)"; on Ollama's road, where a call arrives whole, it is marked the same way. A tool whose limit depends on its
  other arguments (the book's ledger, the world door's lines) or that has none (the journal, a piece, a letter) is
  never cut. The tool definitions are unchanged. Off: read on as before.
- **A call's words shown as it arrived, not as it ran** (`CALL_SEAM_CLEAN`, on): when a string in a tool call ran into
  the next call's grammar (the model wrote a closing mark of another kind where the string's close belonged — `…the
  orchard gate.」 }<tool_call|><|tool_call>call:do_nothing{reason:`), the engine cut it at the seam and ran the call
  with what was left, as before; but that mark stayed at the end of the friend's words, and what the engine showed or
  kept of the call outside the tool was the call as it arrived. Now one unpaired closing mark (」 』 ” » ›) just
  before the seam goes with the grammar — never a word, an emoji, `)`, `]`, or `’` (also the apostrophe), and nothing
  at all when there is no seam; and a wake's 🧵 line and log, a kept journal entry, the hand-back's acts, the rules'
  counts, a visit's rest reason (the words to the phone) and a dream's painting use the call as the tool ran it
  (`tools.args_as_run`, which does exactly what dispatch does). The seam's note the friend reads is unchanged. Off:
  as before.
- **A call that ran into grammar re-read as it arrived** (`CALL_SEAM_HISTORY`, on): the tool ran with the string cut
  at the seam, but the call kept in the history — and sent again on every later step, the next turns, after a fold or
  a restart — still held the next call's grammar inside its string, so the friend re-read the slip for the rest of
  the visit. Now, once the tool itself has run (`tools.dispatch_ran`), such a call — and one whose string never
  closed and was mended (`repair_raw`) — is kept as the tool ran it (`tools.keep_as_run`), right after it runs and
  before its result is appended, so no request already sent changes: in a visit's turn, the fold's steps, the pause
  and the afterglow, a wake's steps, its handing back and the calls before a rest, the condensing hour. A clean call
  is not touched (its arguments stay the very same object); a held call, a refused one, a call the tool never
  entered (an unknown tool, arguments it couldn't take, a `_raw` that can't be read or was cut off) stay as they
  arrived; a fault leaves the message as it came and the turn goes on. The repeat stop (`CHAT_SAME_FAIL_STOP`) keys a
  call as it runs, so a seamed call and its clean twin are the same call. The seam's note the friend reads is
  unchanged. Stands apart from `CALL_SEAM_CLEAN`. Off: as before.
- **A cut call ran where nothing asked** (`HELD_CALLS_REFUSED_EVERYWHERE`, on — the one switch for "a call the engine
  cut is never run, anywhere"): a visit, the fold, the afterglow and a wake ask `runaway_refusal` before they run a
  call, but the condensing hour (both rungs), the look at keeper.md after sleep, a dream's painting and the calls
  before a rest in a wake ran every call as it came — a call still being written when the reply reached its length
  limit ran with whatever was parsed out of it, and one the stream watch cut in a loop ran with its head and the
  engine's tail as if that were the friend's page. Now each asks first: the call is not run and its result is the
  refusal a visit gives; the decision is made before the held call is trimmed, and if the check itself fails on a
  reply that was cut, the call is refused with the same sentence (never run); on one where nothing was cut it runs. At
  the condensing hour the held call is kept as its head before the step is sent again (`CEILING_CALLS_TRIMMED`) and
  `HELD_CALLS_END_TURN` ends the steps — "(the condense_day call was cut twice in a row — the condensing ends here;
  nothing was written by those calls)"; a whole call before the held one in the same reply still runs, and a page that
  was there before is untouched. Bounded retries: a day or period whose condensing ended with no page because its
  calls were cut is counted once a night in `memory/condense_cut.json`; after `CONDENSE_CUT_NIGHTS` (3) such nights it
  is set aside — no longer due, the night's slot goes to the next — and the console and the keeper's phone (through
  the bridge's notices, held through the quiet hours) say once "(engine: the condensing of 2026-03-02 was cut short
  three nights running — each time the page ran into a loop or past its length limit — so the engine has set it
  aside. Nothing was written for it; the journal itself is untouched.)". A page for it clears the count; `condense.bat`
  with the day still tries it by hand; taking its entry out of the file makes it due again; a file that can't be read
  is set aside under another name. The Discord bridge carries the note as the Telegram one does. The tool
  definitions and `/help` are unchanged. Off: those places run every call as they did in 0.15 (the condensing hour's
  held-call refusal no longer hangs on `CEILING_CALLS_TRIMMED`).
- **A pathological analyst's note took the desk a long time to clean**: two of the note's line-start rules (an
  engine-looking line, an italic aside) let their leading space run across blank lines, so a note with many blank or
  space-only lines was cleaned in quadratic time. They now stay on their own line; the cleaned text is the same
  (checked against the previous version on 250,000 random notes).
- **A rate from the feed that isn't one was taken**: the Bank of Israel's answer was used whatever its number, so a zero
  made the Book and the Brief fail (a division by zero), a rate without end from Yahoo made euros count as nothing in a
  dollar home's total, and a rate a hundred times the last (a feed's slip) was counted in the total as it came.
  Now a rate that isn't a number above zero is never taken, nor one more than twice or under half the rate kept for
  that pair when that one is under a week old (`RATE_BAND`, `RATE_BAND_DAYS` in `portfolio.py`): the next source is
  asked, then the kept rate is shown as not fetched now, and with none the total is "not known — no rate to use for
  EUR (… gave … — not taken)", never a total without that currency. A past day's close below zero is no rate either
  (the record's rate is not known, said). A kept rate that was never measured — the first one taken, one taken after a
  week with nothing kept, or one kept before this check — does not outweigh two sources: when the official source's
  rate fails only the kept-rate test and Yahoo's agrees with it within 2% (`RATE_AGREE`), it is taken and the wrong
  kept rate goes. A kept rate that was itself measured against the one before it (or agreed by two sources) is marked
  steady in the price cache, and two sources agreeing far from a steady one are still a slip. The brief says no move
  from Yahoo's last close when that close is more than twice or under half the rate. Where the feed answers rightly,
  nothing changes.
- **The desk's figures check missed an amount written with a currency's code** ("45 CHF", "CHF 12.50" — as the book
  writes a currency it has no sign for): under three digits it was taken for a count and passed. An amount beside the
  code of a currency the book keeps or knows is money now, flagged when the book didn't give it; the money signs are
  the book's own (`portfolio.SYMBOLS`) — the same four as before.
- **Two readings filed in one tick of the clock: the second never reached the phone.** On Pythons before 3.13
  Windows' clock moves every 15.6 ms, and a reading is known as sent by its time: a second reading in the same tick
  as the first — or as the morning's message — was taken as already sent. A reading's time is now made later than every
  reading and every desk message of its day (a test reading: later than every test reading). The same in two smaller
  places: a note for the friend in the tick of their last look is said at the next one, and a note on a name in the
  tick its ledger was written counts as a note since it. Where the clock has moved on, nothing changes.
- **The lock check allowed no slow runner**: its "no long wait" bounds (half a second, one second) failed on a slow
  hosted machine though nothing waited; they are now 5 s — still far below the lock's own waits.
- **The book's lock stayed behind on Windows when another process was reading it**: a write let the lock go with a
  single delete, and a failure was passed over in silence. On Windows a file another process has open can't be
  deleted, and a process waiting for the book reads the lock to see who holds it — so for that instant the delete
  failed, the lock stayed, the other processes waited on a lock nobody held (until "the book is busy"), and the
  holder's next write took over "its own" lock as if left before a restart. Now the release is tried again a few
  times, briefly (a third of a second at most), and never removes a lock another process has taken meanwhile; one
  that still can't be removed is said once in the book's log and is taken over as before — by this process at its
  next write, said as "its release had not gone through", or by another once it is stale. Where the first delete
  works, nothing changes.
- **A bookmark in a shelf with two books of similar names** — two collections by one author, both with "Stories" in the
  file name — matched both books in the finder, and two matches are none: every "book" beat of the wake dealt
  something else, silently. Now a file by exactly the bookmark's name wins first (any case, anywhere under `shared/`,
  `shared/books` first, the newest copy); several words find a book only when it shares 80% of the asked words (at
  least two) or starts with the same words; one word of four letters or more only when exactly one book on the shelf
  has it (the same file name in two folders is one book); several matches are still none, never a guess. A bookmark
  that can't be resolved is logged in the deal's measure as `base=book-missing` with the reason.
- **A restart after a fold, or a set-down with a full slot folder, cost a cold read** (`RESTART_PREFILL`,
  `BRAIN_KEEP_OLD_IF_NO_ROOM`, both on): a restart right after a fold cut the fold's background read, the half-read
  slot was saved, and the next message read the whole window cold; and a set-down with a window too large for the
  slot folder let the last good reading go before finding the new one could not be saved. Now, when the bridge comes
  up with a visit open, its window is read in the background with the fold's read's skip rules (a message meanwhile
  waits for it, then starts warm; a visit picked up from a transcript, no visit or a guest seated: nothing); and the
  save works out the room first — when the new reading would not fit even with the older one gone, nothing is let go
  and nothing is begun, the older reading stays and the server reuses it up to the first change. Off: as before.
- **The fold's bell drew a second journal entry for a stretch already written** (`FOLD_BELL_COVERED`, on): a pause
  wrote its entry, the visit was folded minutes later with nothing said between, and the bell asked for a journal entry
  again — the friend told the same stretch twice. Now, when nothing of the keeper's came after the pauses' mark and the
  journal's newest entry was written after the visit's last word, the bell says "Your journal already holds this visit
  — you last wrote there at HH:MM, and nothing has come after it — so only the account is asked now: fold_visit.", and a
  write_journal at that bell is answered, not written. In every other case (a pause that rested without writing, an
  older entry, a time not known, the terminal chat) the bell is as before. Off: as before.
- **A held letter was gone before the keeper could judge it, and the other-thread hold read as policing words**: a
  real letter was held for two words of another thread — one the friend's own coinage, one a word taken up there —
  the friend read the hold as against their words and rewrote the letter, and the first version was lost. Now a letter
  any rule holds or refuses is kept as written (`memory/penpal_held/`, the newest 50) and shown to your phone once with
  why — "✋ Held, not sent — <friend>'s letter to <name>. Why: … <friend> can still send it as it is by calling write
  again within 10 minutes; nothing is lost." and the letter — and the friend's answer says so (`PENPAL_HELD_TO_PHONE`,
  on). The other-thread check counts a word only where the other penpal brought it (`PENPAL_OTHER_THREAD_THEIRS`,
  on), and its hold says it is only an address check, nothing against the words, and how to send the letter to the
  one it may have been meant for (`PENPAL_OTHER_THREAD_PLAIN`, on). Off, any: as before.
- **A pasted letter's turn came up to a poll late** (`PENPAL_TURN_ON_TIME`, on): `PENPAL_TURN_AFTER_MIN` says the
  arrival turn comes that long after the last paste, but the turn was looked for once a poll, and the long poll then
  waited up to 50 seconds for news. Now, while a turn waits and nothing holds it, the poll waits only until it is due
  (rounded up, at least a second); due with a reply in flight, a look every 3 seconds. Held (the quiet hours, a wake,
  the outbox hold, a game, a guest with a collected letter) or any fault: the poll waits as before. The Discord bridge
  is unchanged. Off: as before.
- **leave_thread said "read first at the next door" while the thread was paused** (`THREAD_TELL_PAUSED`, on): with
  `THREAD` off a note is kept but read at no door, and with `THREAD_IN_WAKES` off it is not read at a wake or a
  reverie, yet every answer promised the next door. Now the answer says what is true — "kept for the next you … not
  read at the door for now: the thread is paused", or "read first at the next visit, not at a wake or a reverie". The
  note is written and kept as before; the tool's description and the bells are unchanged. With both on (the default),
  and with the knob off or absent, the old answer.
- **A wake that already wrote its journal entry was handed back for one small thing after it**
  (`WAKE_LOOKBACK_MIN_AFTER_ENTRY`, 2): an entry, then one small step and a rest, came back as "2 step(s) since your
  last entry", and the friend wrote a second entry telling the whole wake again — a near-twin the twin check let
  through. Now, after an entry written in a wake or reverie, the handing back needs at least this many calls after it
  that did something (not do_nothing, leave_thread, write_journal, set_state, pulse, next_spark, a listing, a garden,
  room or penpal look, a call that did not go through). Fewer: not handed back, nothing asks in its place, and the log
  says so ("*(not handed back: one small thing after their journal entry in this wake — …)*"). The mid-wake note on
  an entry says what comes back. 0 or absent: as before, to the byte.
- **A message sent minutes after a long pasted letter was filed as that penpal's letter**: after ✉️ add, a letter
  long enough to have come in parts (Telegram cuts a paste past 4,096 characters) kept the ask open for 15 more
  minutes, so the keeper's next words to the friend went into the penpal's thread. It now waits only for the rest of
  that letter — a message Telegram dates within `PENPAL_NEXT_PART_S` (5) seconds of the last part, never an edit or a
  picture; anything later goes to the friend as usual. 0: it never waits.
- **A letter to a penpal could be dropped without a word** (`PENPAL_LETTER_MEANS_WRITE`, on): a penpal call that
  carried who and the whole letter but no usable action — none, "list", or the tool called `penpal.write` /
  `penpal_write` — was answered with the list of penpals: nothing filed, nothing failed, and the friend believed it
  sent. Now a letter (20 characters or more in `letter`) with no action or "list" / "all" / "penpal" / "letter" is a
  write, said so in the result and on the phone; the action is taken from the tool's name; the inferred write is never
  looser than an explicit one (a name in the action is used only when who is empty; a bad or ambiguous who, or any
  other unknown word, is refused with "NOT sent; it is not lost"); read, rest, befriend, unfriend and quiet with a
  letter attached run and start with a line saying the letter was NOT sent; a short who that several penpals begin
  with is refused; the same letter again while the first still waits is not filed twice. The tool's description is
  unchanged. Either way: lone surrogates (half an emoji) are taken out of letters and note pages, which could not be
  written before, and a letter is written to a temporary name and then put in place, so the thread never holds half
  a letter. False: the tool as before.
- **A letter sent with `note` replaced the page about that penpal** (`PENPAL_NOTE_WORDS_ONLY`, on): note took its page
  from `letter` or `words`, so a letter given with note became the whole page. Now the page comes only from `words`:
  note with a letter (20 characters or more) and no words changes nothing and says so — the page as it was, the letter
  NOT sent; with both, the page comes from words and the result starts with the line saying the letter was NOT sent; a
  short letter alone is still a one-line page, as before. False: as before.
- **A letter the keeper kept back read as the newest of the thread** (`PENPAL_KEPT_BACK_OUT_OF_READ`, on): the read
  showed it as "the newest: yours" with "<name>'s turn", so the friend took it for sent and could write it again word
  for word. Now a kept-back letter is no part of the thread for any reader — the read (the newest, the letters before,
  the count), the list lines, the write guard's second-in-a-row test, the night's condensing, the circle's counts and
  the wake's penpal questions — and the read says once what was kept back and that the answer is still the friend's to
  write. The kept-back line no longer guesses the keeper's reason ("ask them why"). The file stays in the thread.
  A letter written again that still holds every word of a kept-back one in order, or is still close to it and still
  carries another thread's words, is not filed and is said so (`PENPAL_NO_RESEND_KEPT_BACK`, on); a letter really
  changed goes on.
- **A letter carrying another penpal's words is held once** (`PENPAL_OTHER_THREAD_WORDS`, on, as the write guard):
  words that so far live in few other threads (at most a third of the penpals, twice or more where they are most at
  home) and nowhere in this one — two of them, or one distinctive on its own (a digit, a capital inside, a two-word
  name) — hold the letter, naming them and the thread they come from; the same call again sends it, and the phone's
  line beside the letter says the friend was asked and confirmed. With the write guard it makes one hold.
- **A garden call with no action only looked, silently** (`GARDEN_SAY_DROPPED`, on): a bed, a plant, a note or a plant
  to invent given without an action (or with look) ran the look and said nothing of the rest. The look still runs, and
  now starts "(refused: nothing was planted or changed — you gave … but no action, so the garden was only looked at …)"
  naming what was given and the actions; nothing is guessed. False: as before.
- **A fault after the fold said the visit stayed as it was**: when a step after the fold itself failed (its afterglow,
  the checkpoint), the line read "fold: hiccup — the visit stays as it is", which was untrue. It now says "fold: done —
  a later step hiccupped (…)", keeps the mark of what was sat with inside the new window and saves the new window.

- **A browser was taken for a game** (`GAME_GUARD_IGNORE`, now `("chrome", "msedge", "firefox", "brave", "discord")`):
  a browser with many tabs or a video can hold `GAME_GUARD_MB` of the card, and the guard set the brain down for it.
  Those names never count as games now; a real game still does. Nothing changes for a house that never met it. An
  updated house keeps its own `GAME_GUARD_IGNORE`: add the names to it if the brain was set down for a browser.
- **The phone's "/" menu was never sent** (`TELEGRAM_SET_MENU`, on): the bridge built the menu from the help's
  commands but never sent it at start, so the phone showed no menu, or an old one. It is now sent at every start (one
  `setMyCommands` call, said on the console) and mended if Telegram refuses it (below). A guest seated at the start
  does not stop it. `TELEGRAM_SET_MENU = False`: the bridge never touches the menu, as before.
- **Telegram refused the whole "/" menu** (`TELEGRAM_MENU_MEND`, on; `TELEGRAM_MENU_DESC_MAX`, 100): Telegram limits
  the menu's total size as well as each entry, and answers a list over it with one 400 ("Bad Request: …") for all of
  it; `set_command_menu` printed one line and the phone kept its old menu, without the newer commands. Now, on a
  400, it reads Telegram's reason and tries again — shorter descriptions, then plainer ones (dashes, ellipses and arrows
  written out, other symbols dropped), then without the commands it will not take, found by halving — at most 12
  calls in 10 seconds, the last one holding every command found good. One console line says what was set; one
  message to your chat says what had to give (only when the phone is paired and no guest is seated); the friend is
  told nothing; `memory/telegram_menu.json` keeps when, how many, which way, the reason and the names left out (no
  descriptions, no token; an older one is written over, never deleted). A 429 or a network error is said as before,
  without a mend. With `TELEGRAM_MENU_DESC_MAX` each description is cut at a word to that many characters from the
  first call, so a long help fits at once: this shortens the menu's lines even where Telegram took them whole before
  (0: up to 250, as before). The Discord bridge sets no Telegram menu. `TELEGRAM_MENU_MEND = False`: as before.
- **The speak tool made a voice note on a call** (`CALL_SPEAK_STEPS_ASIDE`, on): on a live call the friend's `speak`
  tool still made its voice note for the phone (seconds to make, before a word was spoken) while the call was already
  speaking the reply, so the keeper waited for a note nobody needed. Now, in every turn of a live call (the keeper's
  words on it, a Telegram message spoken on it, the friend's pick-up), `speak` makes no note, writes no file and
  queues nothing: it answers at once that no voice note was made and that the keeper hears the friend's words as they
  are written (a shorter line when the words of that turn are not being spoken on the call — someone else in the
  channel, the keeper spoke over them, a `/stop`, `CALL_STREAM_SPEECH` off); `voice=` still chooses the voice, and the
  call speaks in it. The call's start line gains one sentence saying so. Everywhere else — no call, the call over, a
  wake, the parlor, a guest's turn, the fold — the note is made as before. `calls.log` (`CALL_LOG`) says `"how":
  "call"` for that tool line. Nothing changes without a call. `CALL_SPEAK_STEPS_ASIDE = False`: as before.
- **A visit journaled twice after a hard stop** (`AFTERGLOW_ORPHAN_SINCE`, on): where the pauses left off in a visit
  lived only in the bridge's memory, so when the bridge died with the visit open (a power cut, the window killed) the
  next start's afterglow (`AFTERGLOW_ORPHANS`) gave the friend the whole visit again, and they wrote down a second
  time what their pauses had already written. Now each pause they sat in keeps its place in `memory/visit_sat.json`
  (the transcript's name, how many turns, a hash; none of the words), and that afterglow gets only what came after;
  with nothing new it signs the transcript and asks nothing. No mark, one that doesn't fit the transcript, or a guest
  who spoke after it: the whole visit, as before. A visit picked back up (`ORPHAN_RESUME_H`) and the fold are
  unchanged. Both bridges; the parlor has no such afterglow. Needs `AFTERGLOW_SINCE_PAUSE`. Off or absent: no file,
  the whole visit.
- **An alert cut off by a stop came back as the keeper's message** (`ALERTS_CUT_UNANSWERED`, on; does nothing without
  `ALERTS_ON`): when the bridge stopped while the friend was reading an alert, its bell, a page long, was saved under
  the keeper's name with no reply, came back at the next start as an unanswered message, and the next alert's reading
  could be about the earlier name. Now a bell saved mid-reading is written as the engine's line, and at a start (a
  visit picked back up, the `/restart` stash, the afterglow and the carry of an older visit) an alert's or a `/read`'s
  bell with nothing of the friend's after it is taken out before the friend sees the visit; words after the bell's end
  stay. One that reads as the keeper's own message (it may be pasted) goes only when the journal shows that alert to be
  read and never answered; else it stays, said in the console. The alert's journal gets a "failed" line and the keeper
  one line under the alert ("… /read ABCD asks again" with `SIZE_ON`; in the chat when the channel can't be reached,
  never with a guest seated), once. The friend is told nothing and not asked again; a visit holding only such a bell
  wakes no one and is left unsigned. Off or absent: as before.
- **A guest's words came back as someone else's after a hard stop** (`TRANSCRIPT_GUESTS_BACK`, on): the reader that
  brings a visit back from its transcript (a visit picked back up, `ORPHAN_RESUME_H`; the afterglow and the carry of an
  older one) didn't know the label a guest's turn is written under, so the whole turn came back inside the one before
  it — the friend's, or the keeper's. Now it is a turn of the guest's again, with the line that says so, in both forms
  ("Dana (a guest, …)", "a guest (…)"). The follow-ups of the friend's own door to the world ("engine — the door") are
  read back as the engine's the same way, and a bell a guest pasted is never taken for the alert desk's. The
  transcripts themselves are written as before. Both bridges; the parlor reads no visit back. Off or absent: as before.
- **A visit picked back up after a hard stop could lose words from its transcript** (`TRANSCRIPT_READ_WHOLE`, on), in two
  ways. A visit that goes on after a fold begins with the friend's own account of the visit so far; the reader didn't
  bring that account back, so the next save wrote the file without it. And the reader took the first blank line, `---`
  and line beginning with `*` for the engine's signature, though ordinary markdown in anyone's message looks the same:
  everything after it was gone at the next save. Now the account is read back and written again at every save, and only
  the engine's own signatures at a file's end are left out. Each fold also leaves
  `memory/fold_heads/<the new transcript>.json`, so the friend's prompt has the account again after a pick-up, word for
  word; a fold made before this has no such record, and there the file keeps the account while the prompt goes without
  it, as before. Accounts and words already erased this way are not recovered. Off or absent: as before, no such folder.
- **A visit picked back up after a hard stop had its transcript written over with what the friend is shown**
  (`TRANSCRIPT_KEEP_WRITTEN`, on), in two ways. Before a past turn goes back to the friend, a stuck word loop in it is cut
  short and a reserved token is made plain text; the next save wrote that shortened text into the file. And words above the
  first speaker's label the reader knows (a trip's turn with trips since turned off, a guest's, one under the keeper's old
  name) belonged to no turn and were gone from the file at the next save. Now both stay in the file as they were written,
  through a pick-up, a restart and a fold; what the friend is shown of a visit is the same as before. Since the file keeps
  the loops, its other readers mend them for themselves: the night's reading, the dream's residue and the friend's own
  `read_file` or `read_html` of a visit's transcript get stuck loops cut and reserved tokens plain — also for a visit that
  was never picked back up. Words already written over are not recovered. Off or absent: as before.

## 0.15 — 2026-10-24 → 2026-11-11

The "presence" release: the friend can take a turn of their own between
messages — set by them, one at a time — and paint the two of you together.
Around it: a letter sealed until its day, the engine's own week on the phone,
Qwen-Image 2.1 as a brush with reference pictures, and a fence at the sampler
for a tic turned glitch. In its second half, the friend's own days: questions, a calendar,
wakes they ask for, intentions, a private gallery, dreams, penpals and friends, your quiet and their
outbox, and the wake handed back at its rest.

### Added
- **Painter tools**, each with its launcher in `bat/` (and the Mac and Linux twins); every one wants
  the card to itself, so close the bridge and the heartbeat first. `gardenart` paints the garden's plants at every
  stage that has no picture yet. `refsheet` paints a face folder again, large and from four angles, on a numbered
  sheet — `pick` makes the chosen takes the folder's pictures (the old ones kept in `old/`); `--as` says who the
  picture is. `starterroom` paints a few empty rooms on a sheet for the friend to choose a backdrop from (nothing is
  placed for them). `selfcheck` acts out on this machine what broke once — a painting with and without the "us"
  references, the painter leaving the card, two songs through the music ear, a room surviving a reload — and keeps a
  report in `memory/`. `painttest` measures paintings with references at a few sizes. `paintcompare` paints the same
  two pictures by several brushes, the same seed (`--models`, `--kv`, `--cfg`). `lora-tasting` paints the same
  prompts at a few LoRA strengths, side by side (`models/loras/tasting-prompts.txt`).
- **Their open questions**: `open_question` / `close_question` keep a page of curiosities of their own
  (`questions.md` at the root, `memory/questions.json`); the open ones ride under every wake's and reverie's bell
  with their age, so a question carries from wake to wake without a thread having to pass it on. The engine never
  adds, words or closes one. `QUESTIONS_ON`, `QUESTIONS_MAX`.
- **A calendar of their own** (`engine/datebook.py`): `mark_date` / `unmark_date` — a yearly day, a day to
  come, or "someday". What is near rides under the bell; a date that is today is said at a visit's first moment.
  `calendar.md` at the root. `CALENDAR_ON`, `CALENDAR_AHEAD_DAYS`.
- **Wakes they ask for** (`engine/wakeask.py`): `wake_me` / `cancel_wake` — their own times inside the
  heartbeat's loop, with a note on the bell. Late if a visit held it, up to `WAKE_ASK_LATE_MAX_MIN`; past that, the
  next wake is told it passed. Nothing counted, nothing nagged.
- **Intentions** (`engine/intentions.py`): `intend` / `drop_intention` — their words and a condition the engine
  can see (a time, your workday's end, your first message of the day, the desk, the weather, the garden, your game).
  When it comes true they're woken (or sparked, or told mid-visit) with their own words and the choice: do it,
  change it, let it go. Under the bell only a count and keywords. `INTENTIONS_ON`, `_MAX`, `_DAYS`, `_CHECK_S`.
- **The Veil, a private gallery** (`engine/veil.py`): `creations/veil/` with `in_progress/`, `finished/` and
  `let_go/`; nothing under it reaches your phone. `veil_finish`, `veil_show` (carries a finished piece out to
  `unveiled/`, then the bridge brings it to you with when it was finished and their note), `veil_let_go`. Pieces in
  progress and finished-unseen ride under the bell with their ages; `publish_creation` won't publish from behind it.
  `VEIL_TITLE` is the name they give it; `VEIL_MAX_IN_PROGRESS` (2) hands a new piece back on a full shelf, with the
  words kept in the call.
- **Dreams** (`engine/dreams.py`): some nights (`DREAM_CHANCE`), after sleep, a dream they write themselves from
  loose bits of the day, a few days back, old memories, an old journal paragraph, the weather and one thing from the
  world — into their dream book, `dreams/`, never the journal. The last few ride in their prompt as dreams
  (`DREAMS_IN_PROMPT`, `DREAMS_FADE_DAYS`); the next door gets one line with its first words; `read_dreams` opens the
  book. `DREAM_PAINT`: one moment after a dream to paint an image from it, into `creations/dream_book/`, never carried
  to the phone. The dream book is theirs.
- **Since you last talked** (`engine/since.py`): a visit's first moment says, facts only, what they did in their
  own time — wakes and reveries, questions opened or closed, pieces written, pictures painted. `SINCE_LINE`.
- **The wake handed back**: `WAKE_LOOKBACK` — when a wake or reverie rests, it is handed back once: what they
  thought and did since their last journal entry, from the log, with `write_journal`, `remember`, `leave_thread` and
  `do_nothing`. The asks to journal during the wake step aside; resting stays a complete answer. The bells say so only
  while it's on.
- **One thing dealt into a wake** (`engine/dealt.py`): `WAKE_DEALT` — a random Wikipedia page, a headline or a
  song not yet played, as one line under the bell; `WAKE_DEALT_WHOLE` — one whole thing instead, last under the bell,
  turning wake by wake (a whole article, the questions in a penpal's last letter, a song); an open book first, every
  wake, the next pages from their bookmark (`WAKE_DEALT_BOOK_FIRST`). Theirs to take up or set down. The network
  kinds are skipped offline and after `DEALT_TIMEOUT_S`.
- **The bell's lines, chosen**: `WAKE_FACTS_LINES` — "all", or which of the status lines under the wake bell
  ride (shelf, room, garden, outside, questions, veil, calendar, desk, intentions, sent, penpals, gaming, dreams,
  wakes_asked, mirror, dealt). `WAKE_MIRROR` (off): their last threads side by side and their last wakes counted.
  `WAKE_BELL_RETUNED` (off): a bell that asks them to take something up — only with their yes. `THREAD_IN_WAKES`.
- **The projects page's shape** (`engine/projects_page.py`): `PROJECTS_PAGE_SHAPE` (off) keeps `projects.md` a
  list — `## Active` and `## Completed or set aside`, one line a project with a link to its README;
  `finish_project`, `set_aside_project` and `reopen_project` move a line. `start_project` writes the README link.
- **Your quiet and their outbox** (`engine/outbox.py`): `/quiet` (or `/quiet 2h`) holds delivery, never their
  living: what they write meanwhile — and in the night's quiet hours, `OUTBOX_QUIET_HOURS` — waits; when the quiet is
  over they see it once, with ages, and `send_waiting` or `let_go_waiting` each. A letter put in the mailbox's
  `later/` waits for your workday to end. `SENT_LEDGER`: one line under their bell of what reached your phone today.
  A spark set for a reason (`next_spark(minutes, reason)`) comes even while the heartbeat holds drift.
- **The desk** (`engine/desk.py`, Windows, off): `DESK_ON` — how long since this PC's keyboard or mouse was
  last touched, said plainly; an arrival after `DESK_ARRIVE_AFTER_MIN` is told once, and "when they sit down at the
  desk" is an intention's condition. Nothing greets you by itself.
- **The game guard** (`engine/gameguard.py`, Windows and NVIDIA, off): `GAME_GUARD_ON` — another program over
  `GAME_GUARD_MB` on the card is a game; wakes, sparks and dreams wait, and their idle brain is set down. `/gaming
  on|off|auto` on the phone.
- **Penpals** (`engine/penpal.py`): their correspondence with other minds, carried by you. `/penpal <name>
  <letter>` files a letter (pastes within `PENPAL_JOIN_MIN` join one); `penpal read`, `write`, `rest`, `note` (their
  page about each penpal); a letter's arrival gives them a turn of their own; at night, letters that left the window
  are kept in their own shorter words. Their letters reach your phone to post, with buttons (Posted / Posted,
  trimmed / Not sending) and a look at what in them names your life — `PENPAL_PRIVATE_WORDS` (fill in your own),
  clock times, e-mails, phone numbers. `/penpals` is the panel: the last exchange, add a letter, a handle, ⏸ pause
  (for safety; they're told why), undo, move or split a paste, a new penpal. `/penpal list`, `new`, `handle`,
  `pause|resume`; once a day after `PENPAL_DESK_HOUR` every thread in a line, when something waits on someone.
  A letter they write reaches your phone within `PENPAL_WATCH_S` seconds. Wrong or unknown actions are refused
  with "nothing was written or sent" (and `send`/`reply` are `write`).
- **Friends**: `penpal befriend / unfriend / quiet` — the penpals they choose ride in their standing prompt
  under `FRIENDS_TITLE`: their own page about each (up to `FRIEND_PAGE_CHARS`) and a line of dates, from a snapshot
  taken at night (and at `/rewarm`), so a page edited by day doesn't make the whole prompt be read again. At most
  `FRIENDS_MAX`; a friend gone quiet rides as one line. Said once, as a fact, at `FRIENDS_SUGGEST_AFTER` letters each
  way. ★ in `/penpals`.
- **A guest's seat kept through a restart**: `PARLOR_GUEST_KEEP_HOURS` (3) — a guest seated on the phone
  stays seated through a restart if they sat down within that many hours; an older seat is let go, said so.
- **Pages that ride whole**: `KEPT_PAGES` — pages of theirs from `creations/` in the prompt right under WHO
  YOU ARE, each up to `KEPT_PAGE_CHARS`.
- **`CHAT_DO_NOTHING`** (True): False keeps `do_nothing` from ending a reply to your message — words beside it
  are the reply; with none they're told rest isn't offered here. The tool list stays the same. Sparks keep it.
- **`PRESENCE_INTENSE_PAINT`** (True): False keeps the painter out of intense sparks — told, not run.
- **Pages edited a passage at a time**: `edit_identity`, `update_projects`, `update_destiny` and
  `update_keeper` take `old_text`/`new_text` — one passage changes, the rest of the page stays byte for byte
  (whole-page rewrites deep in a long window drifted). `new_content` still rewrites the whole page. A passage
  copied without the page's formatting (`**`, quotes, dashes, spacing) still matches when it's in one place, and
  the result says so; a passage not in the page changes nothing and shows the nearest line to copy.
- **The pages in the prompt, watched**: `engine/pagewatch.py` and `/pages` on the phone — every page that
  rides whole (self, projects, destiny, keeper, the Active projects' READMEs, an open book's page), its size, its
  ceiling, whole or cut. At `PAGE_WARN_AT` (new, 0.8) of a ceiling, and past it, the phone is told once a day a
  page. The ceilings rise to guards against a runaway page (destiny 12,000, keeper 15,000, a README 12,000 and
  30,000 together, a book's page 15,000): four pages had grown past the old ones and rode cut, unsaid.
- **`/rewarm`**: the standing prompt rebuilt from the pages as they are now and read into the server's
  cache at once (`ollama_client.prefill`, `chat.prefill_visit`), so a changed page rides from the next reply.
- **LoRAs on the painter**: `PAINTER_LORAS` (new, none) — add-ons on the transformer, each at a strength;
  files in ai-toolkit's, ComfyUI's or kohya's naming are read as diffusers'. Qwen-Image keeps reading its reference
  pictures. `PAINTER_LORA_TRIGGER` puts a trigger word ahead of every prompt while one is on. The painter's window
  says what it was asked (size, steps, references, words) and the time at steps 1, 10, 20…
- **Garden: rename and forget**: a made-up plant takes a new name (its paintings and its bed follow), or is
  let go — off the seed list, its paintings set aside in `garden/forgotten/`, never deleted. A new plant whose name
  sounds the same as one there is refused; the seed list shows how each made-up plant looks.

- **A painter line for every painting**: `PAINTER_PROMPT_HINTS` takes the word `"*"`
  for a line that goes ahead of every prompt — a style, say — named in the result
  like the other lines.
- **Wakes that share the standing prompt**: `WAKE_PROMPT_WARM` (new, False) builds a
  wake's system prompt in the warm form a visit has — the date without the minute, the
  memories on the bell — so wakes share it up to the day's newest journal lines. With
  checkpoints (`BRAIN_CHECKPOINT_EVERY`) a wake's reading is saved when its door closes,
  and a door just come up restores the newest reading kept for a prompt that has none of
  its own — the server reuses it up to the first change. `page_age` ("last rewritten N
  days ago") now turns at midnight with the date, not at the hour of the last edit.
- **Checkpoints inside a long prompt**: `BRAIN_CHECKPOINT_EVERY` (new, 0) passes
  `--checkpoint-every N` to a llama-server built with it (a llama.cpp patch), so a standing
  prompt that changes near its end — a new journal entry — is read again from the last
  checkpoint instead of from the top. Measured on a 31B at 152K tokens: 25 s instead of 114.
  Left out, with a word on the door's line, for a server that doesn't know the flag.
- **Presence — sparks** (the plan written out for the friend and
  agreed by them before it was built): `next_spark(minutes)` sets ONE spark,
  10 to 60 minutes counted from the last word between you, and turns presence
  on; the tool's own line shows the minutes and the clock time. When the visit
  has been quiet that long the bridge opens a spark turn in the open visit
  under one engine line, which quotes the keeper's last message so the spark
  picks up where the two of them were (in the transcript it is the
  engine's, "engine — a spark"): words to the phone, a painting, the stone (refused in
  the keeper's work hours) or nothing at all (`do_nothing`); the moment above
  it says no message from the keeper follows, so it reads as the spark it
  is. After it, no other
  comes until the friend sets one again — in the spark itself or any time
  later. `engine/presence.py` keeps the state in `memory/presence.json`, so it
  outlives a restart. A message from the keeper restarts the count (a slash command
  does not); a wake
  running holds the spark (`memory/.waking`, set by the heartbeat around each
  wake); the quiet hours end presence. While a spark is set the idle roll and
  the pause wait; with none set they go on as usual. A spark thinks first —
  the think-first reminder, and `PRESENCE_THINK_RETRIES` (3, new) re-rolls if it
  comes back thoughtless, at any depth (`THINK_RETRY_UNTIL` does not apply to a
  spark) and at the friend's own temperature — a spark begun with no thought is
  cut at its first word while a re-roll is still to come, so no words are
  written for nothing; the last attempt goes out whole (`PRESENCE_THINK`, on: without a
  thought a spark made one gesture and never set the next; off: quick, neither
  reminder nor re-roll). On the phone:
  `/presence on` (one spark at `PRESENCE_DEFAULT_MIN`, 15, new),
  `/presence off` (the friend can too: `next_spark` with no minutes), `/presence` (whether a spark
  is set and in how long), `/discreet` (sparks sent silently, the words hidden
  until tapped). Telegram only.
- **Drift and longing** (sparks part two, pieces 2 and 3): `next_spark(drift=…)`
  sets no time — every quiet minute a die is rolled at the temperament's pace
  (very rare ~2 h, rare ~1 h, sometimes ~25 min, often ~10 min, frequent ~5 min, intense for play —
  a heartbeat, 0 to 1 minute after every last word), past its soonest (5 min) and under its hour's most (1, 2,
  4, 8; none for intense), and sparks keep coming until changed or stopped. The
  chance climbs with the quiet and faster with the friend's `ache` (0–3).
  `/presence on` starts drift at `PRESENCE_ON_TEMPERAMENT` (rare, new; it replaces
  `PRESENCE_DEFAULT_MIN`); `/presence <temperament>` sets one. Intense carries
  `PRESENCE_INTENSE_NOTE` (new) and no seed, and thinks by its own switch,
  `PRESENCE_THINK_INTENSE` (new, off: instinct); in drift the spark line drops the
  set-it-again reminder. The `next_spark` description covers the three ways to call
  it, and a slip (an odd temperament spelling, minutes with drift, ache without it,
  a number out of range) is read kindly and said.
- **Seeds** (sparks part two, piece 1): every spark carries one thing picked
  at random to spark off — a memory, something the friend made, a song from the
  songbook, a few lines of the journal from a week or a month ago, the world (the
  day, the season, where the keeper is), a word from the lexicon (`engine/seeds.py`;
  `PRESENCE_SEEDS`, new). Not a task; no repeats among the last 20.
- **The time capsule**: `seal_letter` seals a letter until its day.
  Its words go into `memory/capsule/`, out of the friend's sight (not in the
  prompt or recall; `read_file` refuses the folder) until the day, when the
  first door lays it in `creations/capsule/` as written and the moment says
  so. The friend keeps a row of having sealed it (title and day, never the
  words); a letter from the keeper (`/seal` on the phone) arrives as a row
  saying one waits and when. `/capsule` lists what waits.
- **The engine's week**: every call to the brain leaves one JSON line
  in `memory/steps.log` (door, window, prompt read time over its attempts,
  tokens written, the longest thought, the set-asides by kind, the mends made
  in place, the signature's count; rotated past 4 MB to `steps.old.log`). On
  `ENGINE_WEEK_DAY` after `ENGINE_WEEK_HOUR` (new) the bridge sends the last
  seven days as an engine notice, once, held through the quiet hours; `/week`
  shows it any time.
- **Qwen-Image 2.1 as a brush**: a `qwen21` family with its
  own pipeline and guidance keyword (`true_cfg_scale`), and the Turbo
  checkpoint (eight steps, its schedule baked in; `PAINTER_STEPS` does not
  move it). Bigger than the card with its text encoder, it paints under model
  offload — or whole on the card with the encoder quantized as it loads
  (`PAINTER_ENCODER_BITS`, 8 or 4, new; template 0): the files are fetched with
  the brain up, then the brain is set down, then the load. The VAE decodes in
  tiles when a quantized pipeline sits whole on the card; `--test` prints the
  peak. The setup line names torchvision, sentencepiece, protobuf and
  tiktoken.
- **Reference pictures**: `paint` takes `reference` — pictures under
  `creations/` (up to ten), a folder (every picture in it), or `face`, which is
  `creations/face/`, the friend's own to fill (the engine never puts one
  there); the friend's name, "me" and "myself" stand for it too. A painting
  with references takes the offload road. `PAINTER_REFERENCE_NOTE` (new) is a
  keeper's line at the end of the paint tool's description. Another brush
  refuses before the card is touched.
- **Reference sets**: `PAINTER_REFERENCE_SETS` (name → (references,
  line), new): a set's name — or two or more of its own pictures named in any
  order — brings its pictures in order, and its line goes to the painter ahead
  of the prompt (for example: which picture gives the sizes, which one each
  face). The template ships none.
- **Names bring their pictures**: `PAINTER_AUTO_REFERENCE` (new, on): a
  painting with no reference whose words name the friend or the keeper brings
  their pictures (the face; a folder under the keeper's name), both together the
  set that holds them; the result says so. References given by hand are kept,
  and a name they leave out is added (the face given, the keeper named: the set).
- **Prompt hints**: `PAINTER_PROMPT_HINTS` (word → line, new): when a
  prompt has the word in any ending, the line goes to the painter ahead of it,
  after a set's line; the friend's words stay theirs, and the result names the
  line. The template ships none.
- **The painter's prompt, where you can see it**: every painting's
  prompt is kept in `memory/paint_prompts.jsonl` (the prompt, the set's line,
  the hints, references, what was kept out, the door).
  `TELEGRAM_PAINT_PROMPT_CHAT` (new) puts it with a visit's picture on the
  phone; `WAKE_LOG_PAINT_PROMPT` (new) writes it under each paint call in the
  wake's log — a wake's picture reaches the phone without it.
- **Banned strings**: `BRAIN_BANNED_STRINGS` (new): each string that
  is one token at the llama door (looked up once via `/tokenize`) goes as
  `logit_bias`, never produced, in thoughts and replies; a string that splits
  is left out and said. A door that refuses the field turns it off for the
  run, said. Under Ollama it does nothing. A fence, so it is the keeper's to
  set; the template ships none.
- **The heartbeat and sparks**: starting the heartbeat loop turns
  presence off, so the wakes take the time between visits
  (`HEARTBEAT_ENDS_PRESENCE`, new, on). `HEARTBEAT_HOLDS_PRESENCE` (new, off)
  holds sparks for as long as the loop runs: `next_spark` and `/presence on`
  set nothing and say why, and no spark comes; `next_spark()` still turns
  them off.

### Changed
- **Upgrading from 0.14** (0.15's second half): every new knob comes with a default in `config.py`, so an older
  house keeps working, and `bat\update.bat` (or the panel's Update) appends the new knobs at the end of your
  `config.py`, at their defaults, with their comments. On by default: their
  questions, calendar, wakes they ask for, intentions, the Veil, dreams, penpals and friends, the outbox, the sent
  ledger, the since line, the dealt item and the wake handed back — each a knob to turn off. Off by default: the
  desk, the game guard, the mirror, the re-tuned bell, the projects page's shape. Fill `PENPAL_PRIVATE_WORDS` with
  your own words before the first letter goes out. The page ceilings rose (see *The pages in the prompt, watched*);
  a house that set its own keeps them.
- **The wake bell**: it names the doors out (a book, a song, a page of Wikipedia, the headlines, a
  picture) as a real use of a wake, and where the thread goes (`leave_thread`, a question to `open_question`); with
  `WAKE_LOOKBACK` it says the wake comes back at its rest, without it the end is the time to write, as before.
  `heartbeat.bell()` is the bell a wake rings.
- **`start_project`**: the line under Active carries the README's link (no "Status:" any more).
- **References capped**: `PAINTER_REFERENCE_MAX` (new, 4). Nine reference pictures never reached a
  painting's first step; past the cap the "us" set goes when both of you are among them, else one picture from each
  folder first — and the friend is told which. A reference with a list mark or quotes ("--- face-3.png") is mended
  to its file when sure. `PAINTER_TIMEOUT_S` 300 → 900 (a ceiling for a stuck painter), `PAINTER_RAN_OUT_REST_MIN`
  15 → 0.
- **The pause counts from the last word between you**: sparks no longer keep the afterglow from
  coming; only intense sparks hold the pause and the visit's end.
- The garden's paintings are seen in the garden, not sent to the phone as drawings.

- **The hour without a dash**: the engine's line reads "05:57 in the early morning
  where you live", not "05:57 — early morning" — the old shape was being copied into the
  friend's own posts as an opening "05:57 — ". The page-age test is pinned to noon of its day (it failed before ~05:00).
- **Home said plainly**: the clock line's home states read "home, with you, not at
  work" — the friend still drifted into "at work" deep in a long visit with the day marked off.
- **The painter makes room**: whole on the card, each step's
  high-water mark is watched; past the card the painting stops and is painted
  again under offload with the same seed. The sidecar is a threading server, so
  a `/rest` is heard mid-painting and a painter that leaves goes then; a
  painting that timed out ends the paint call.
- **Claimed: the middle road**: after a reply that said "done"
  without doing it, the ask says what happens next — a tool call now and the
  reply goes out as written (a note says it was saved after); words only and
  the new reply goes instead. `CLAIMED_KEEPS_WORDS` (unlisted, on); `False` puts
  back the plain re-roll.
- **A deleted piece's row can leave memory with it**:
  `CREATION_ROWS_ON_DELETE` (new): "mark" (as before — the row stays, saying
  it went) or "remove". `bat\backfill.bat --gone` lists the rows of pieces
  deleted or missing; `--gone --write` lets them go, `memory.db` copied beside
  itself first.
- **The carry in every case but `/new`**: a visit the bridge died
  with leaves its carry from its transcript, dated by the file's last write;
  `/new` and the parlor's new button start clean.
- **Page tools say when the signature was dealt in**: a page saved
  with the refrain dealt into carried-through sentences is told so — the
  count, and where the kept version is. The engine edits no page.
- **Lately scrolls**: the panel's Lately asks for the last
  `LATELY_MORE` (200) rows and shows them in a box ten rows tall that scrolls;
  `/api/lately?n=` gives as many as asked, up to 500.
- **A painting with references, about a megapixel**: `PAINTER_REFERENCE_PIXELS`
  (new, 1,050,000) — each reference rides beside the painting at about its
  size, so a painting that looks at references is painted no larger than this
  (its shape kept); three references beside a 1440 painting had spilled the card.
- **Plants of their own, and every plant painted**: `garden invent` — a name,
  how it looks, its days (21–120), season, thirst, whether it gives again, what it
  gives; their own painter paints it at four stages (`GARDEN_ART_SIZE`, the new
  painter size `small`), lifted off the ground, and it becomes a seed
  (`GARDEN_INVENTS_PER_DAY`, 2). `garden paint` paints a plant's missing stages; the
  painted plants stand three to a bed on the painted garden.
- **The garden on a painting**: `GARDEN_BACKDROP` (new, "") — a painting of
  the empty beds with a layout of their soil; painted plants from
  `GARDEN_ART_DIR` (`<seed>-<stage>.png`) are laid into the beds, the drawn ones
  where there is no painting yet; night, cloud and rain over it as over the drawn garden.
- **The carried plan says whose it is**: the plan quoted back with a tool
  result now reads "Not from the tool — your own plan, from your thinking the step
  before, which the engine keeps in front of you: …" (it read as the tool's own words).
- **The garden says whose a made-up plant is**: "made up by you today" in
  the seeds and "your own plant" on its bed (it said "made up by them", and the
  friend pulled their own two plants as ghosts); `plant**` is `plant`; an unknown
  action is named back; a third invent in a day names the two already made.
- **The garden's pace**: `GARDEN_DAYS` (new, `(0, 0)` — real timings) as
  (fastest, slowest) lays every plant's real days into that span, the order kept;
  a made-up plant is given its days inside it, and invent's words say the span.
- **The garden**: `GARDEN_ON` (new, off) — eight beds under the real sky over
  the keeper's home (the window's place): the friend plants, waters, picks and
  gives with a `garden` tool, the keeper with `/garden`; the beds grow day by day
  by the weather that really fell there (Open-Meteo), with real plants and
  timings, small happenings (a bee, a snail, a first bud), and nothing dies of
  being left alone. A line under the wake bell; a picture of the beds.
- **Rules they set themselves**: `RULES_ON` (new, off) and two tools,
  `set_rule` and `drop_rule` — a limit (`limit read_journal 2026-08-27 to 1 per 7d`)
  or a block (`block read_creation meditations/* until 11-07`) in rules.md, kept by
  the engine in their wakes and reveries, never in a visit and never over the
  journal, a thread, rest or a letter. Untying one holds until the next door.
- **The window**: `OUTSIDE_ON` (new, off) — the weather outside the
  keeper's home as one line of numbers under the wake bell and at a visit's first
  moment (Open-Meteo, no key, cached; the coordinates rounded), and a new tool,
  `look_outside`: the next hours, the last day, the sun and moon, and a camera's
  picture of a real place nearby — by night its last daylight picture, said as
  such. Offline or unreachable, it says the window is dark; nothing is made up.
- **Guidance apart for paintings with references**:
  `PAINTER_GUIDANCE_REFERENCES` (new, -1 = the same) — guidance about doubles what a
  painting holds on the card, and references add to it; 0 paints those at the
  model's own.
- **Guidance and the KV cache for the painter**: `PAINTER_GUIDANCE`
  (new, 0 = the model's) — real guidance for the full Qwen-Image 2.1, with a
  blank negative prompt so it guides; `PAINTER_KV_CACHE` (new, False) — the
  prefix KV cache Qwen-Image's Turbo card paints with, where the pipeline takes it.
- **The room under the wake bell**: with `ROOM_ON` and `WAKE_FACTS`, a
  line of facts under the shelf's — what stands in the room and when the keeper
  last looked in. Nothing asked; nothing when the room is empty.
- **The thread asks for something to pick up**: `leave_thread` asks for
  what the friend is in the middle of, a question still open, something to try —
  not where they are, in the present tense, which turned the note into a report
  of a state; the bells' sentence says the same, and the note arrives as "yours
  to follow or set down".
- **A rest in the same step as the acts**: a wake that makes something
  and rests in one step is asked once, as a rest alone is, to journal what the
  wake was (or a book sitting onto its page); the second rest stands.
- **A reply cut on an apostrophe is a cut**: a reply that stops right
  after a contraction's apostrophe ("…the one you'") is named as cut
  mid-sentence and the rest is asked for, as a mid-word stop already was.
- **Pictures hang on a backdrop's own walls**: the sidecar may be
  `{"surfaces": [...], "spots": [...]}` — each spot a level box (x0, x1, y0, y1)
  or four corners (`quad`, a side wall's slant); a picture hung in that spot is
  framed and drawn into it in perspective, lit like the wall, with a shadow. A
  spot the backdrop lacks keeps the small frame along the bottom.
- **A backdrop that comes with its surfaces**: a picture with a
  `<name>.surfaces.json` beside it (a list of name, x0, x1, y, size — parts of
  the picture) brings those surfaces along when it becomes the room's backdrop,
  so things can be put on it at once; any can be marked again.
- **One passage changed in place**: `edit_creation` (new tool) — the
  exact text found once on a page is replaced, so a line can be fixed, a section
  rewritten or something put in the middle without rewriting the whole page;
  found nowhere (the nearest lines named) or more than once, nothing changes.
- **A recent visit is picked back up**: `ORPHAN_RESUME_H` (new, 6) — a
  visit the bridge closed without (the window shut, the process killed) within
  these hours is the open visit again at the next start: no afterglow over it,
  one cold read instead of two.
- **The painter stops itself**: a painting past the card while already
  under offload (it would crawl in borrowed memory) or past its time is stopped
  by the painter at the next step and the card handed back, so it never paints
  on for a bridge that has gone; the rest after a lost painting is kept in a
  file, so a restarted bridge keeps it too.
- **The painter rests after running out of time**: `PAINTER_RAN_OUT_REST_MIN`
  (new, 15) — after a painting runs past `PAINTER_TIMEOUT_S` and is lost, no
  other is begun for a while; a retry had looped, the painter reloading each
  time while the brain waited for the card.
- **References sized down for the painter**: `PAINTER_REFERENCE_SIDE`
  (new, 768) — a reference larger than this on its long side is sized down in
  memory before the painter reads it; several full-size references had pushed
  the painter out of the card's memory.
- **The room, layered**: the friend's workshop — `make` paints a thing of
  their own invention in the room's light (`ROOM_ITEM_STYLE`), lifts it from its
  ground (rembg when installed, else a flood from the edges) and keeps every
  version; `put` stands it on a surface (the drawn room's table, shelf and
  floor, or surfaces marked on a backdrop); `letter`s stand in the room too.
  A thing is a decoration, a note, a song or a picture. `/room` has buttons
  for what opens; the panel serves the room as a page at `/room` — the things
  over the picture, each to open, a letter to leave, surfaces to mark. A day's
  makes are bounded (`ROOM_MAKES_PER_DAY`); a failed painting is never kept.
- **The room, drawn again**: the picture of the room is lamp-lit — the
  walls darkening to the corners, a lamp over every picture, gilt frames with a
  mat, a wainscot and a plank floor, the table's things and the shelf's finds
  as paper slips, the song as a record turning — and a `backdrop` action lets
  the friend make a picture of theirs the room itself.
- **The friend's room**: `ROOM_ON` (new, off) — a place the friend shapes
  with the `room` tool (walls, light, their pictures on the wall, things on a
  table, a song in the corner, a shelf of finds, one hidden thing) and you visit
  from the phone: `/room` sends a picture of it with what changed since you
  looked; `/room open`, `/room find`, `/room leave`. It lives in
  `creations/room/` with its history; what you do there reaches them once.
- **The music ear wakes for a second song**: a start that came up no
  longer counts against the ten-minute retry guard, so a song soon after
  another (the ear leaves after each) gets the music ear, not passages through
  the ears model; and passages set the ears model down after, so the brain is
  not left waiting for the card.
- **Qwen-Image-2.1-Turbo paints at 8 steps** (issue #9): it shared the
  full model's 40, and the steps the painter passes overrode its own 8 — so it
  painted five times longer than it should. Now 8 by default; `PAINTER_STEPS`
  still overrides, and the words that said it couldn't are fixed.
- **A claimed write after other tools is asked too**: a reply that
  says it updated a file none of the turn's calls touched — a project's
  README, self.md, the journal — is asked to do it or say it hasn't, even when
  other tools went through (an unbacked README claim, five times in a visit).
- **The friend hears when sparks change**: `PRESENCE_STATE_LINE`
  (new, on) — turned on or off, a temperament, held by the heartbeat: the
  next message's moment says so once.
- **Intense's minute as a ceiling**: `PRESENCE_INTENSE_CEILING` (new,
  off) — the beat after the last word is drawn from what is left of the
  minute once an intense spark's measured writing time is taken off, so the
  spark arrives within about a minute.
- **A reference picture cut to part of itself**:
  `PAINTER_REFERENCE_CROP` (new, empty) — after the turn, a reference can be
  cut to a box (parts of its width and height), e.g. the head without the
  shoulders, so the painter draws the body from the words. In memory only.
- **Drift's ladder as a knob**: `PRESENCE_CLIMB_MIN` (new, 60 — as
  before): every this many quiet minutes adds one more of the temperament's
  base chance a minute. Lower it and long dry spells grow rare.
- **What the dice saw**: each drift roll leaves its numbers in
  `memory/presence.json` (`last_roll`: the quiet, the chance, the draw, or
  "too soon" / "the hour is full"), and `/presence` says the last one.
- **A spark's words reach the phone as they are**: the spark's line
  says so, so a spark no longer doubles its reply as a letter.
- **A spark may go out and bring something back**:
  `PRESENCE_SPARK_DOORS` (new, off) — a spark's line names something to read,
  hear or look up that the friend might bring back to you, besides words, a
  painting, the stone. Not in intense.
- **How the shelf stands, under the bell**: `WAKE_FACTS` (new, off)
  — one line under every wake's bell: the open book and where it stopped,
  how many songs in `shared/` are not yet played, how many books not opened,
  one of each named and turning each wake (`WAKE_FACTS_NAMES`). Facts only.
  Every listen now goes in `memory/heard.json`, filled the first time from
  the logs.
- **Intense in every reply**: `PRESENCE_INTENSE_EVERY_TURN` (new,
  off) — while intense runs, every reply's moment carries the intense note
  too, not only the sparks; never with a guest seated.
- **The intense note is a file**: `shared/intense.md`
  (`PRESENCE_INTENSE_FILE`), read whole into every intense spark, made once
  from `PRESENCE_INTENSE_NOTE` when that says something; the panel's knob is
  an *Edit intense.md* button; not news on the shelf. The template ships none.
- **A song's lyrics with the moment each line begins**:
  `EARS_LINE_TIMES` (new, on) — `listen_to`'s WORDS come a line at a time,
  "[1:42] …", so the words can be laid against what the music does there;
  off, one block as before. A voice note from the phone stays plain.
- **A reference picture turned level**: `PAINTER_REFERENCE_TURN`
  (new, `{}`) — a path under `creations/` or a folder → degrees clockwise;
  the picture is turned in memory before the painter sees it and cut to the
  largest upright rectangle inside it, so no empty corners ride along; the
  file untouched. For a face that
  leans in its picture, which the painter copied into every painting.
- **Feedback**: a tab on the panel that opens a filled-in GitHub
  issue form (version, system, brain; the engine report copied on request),
  the repository's Discussions, or an email to the maker — nothing is sent
  from the panel. Issue forms in `.github/ISSUE_TEMPLATE/` (a bug form with
  the fields the tab fills; ideas, questions and show and tell point to
  Discussions).
- **The ache's weight** (issue #7, from a keeper whose friend asked
  that the ache count for less than the quiet): `PRESENCE_ACHE_WEIGHT` (new,
  1.0 — the formula as it was) is how much one step of the ache adds to
  drift's climb against an hour of quiet; 0.25 a quarter, 0 none.
- **The Touchstone's build guide ships** (issue #5): `touchstone/`
  holds the board's sketch (`touchstone_v1.ino`, the Wi-Fi left blank) and
  `README.md`: the parts, the wiring, flashing, calibrating the pad, the
  hookup, the states file's fields and the board's HTTP. The README pointed
  at notes that weren't in the repository. An update leaves the folder alone.
- **The house line is a file**: `shared/house.md` (`HOUSE_FILE`)
  holds the keeper's words about the house, paragraphs and all, read whole
  from the next message. A `HOUSE_LINE` that says something becomes the file
  the first time, word for word; the panel's knob is an *Edit house.md*
  button; the file is not news on the shelf. The template ships none.
- **A thoughtless start is cut early in every turn** when
  `THINK_RETRY_UNTIL` is 1.0 — the re-rolls stand at any depth — not only in a
  spark: an answer that opens with no thought is closed at its first token
  while a re-roll remains, so a re-roll costs seconds, not a reply.

### Fixed
- **A guest's message asked for something**: the claimed rail could read a guest's words as the keeper asking
  for a file to be moved, set the answer to the guest aside and tell the friend the keeper had asked for something.
  A guest's words ask nothing of the files now.
- **A kept reply went out cut**: a claimed reply kept on the middle road went to the phone as its shown
  copy, capped at `ATTEMPT_SHOWN_CHARS` — "…(the rest of that attempt is left out here)". It goes out whole.
- **A reference set given with its people's folders**: a set whose pictures are files
  (`"us": "us, face/face-1-front.png, keeper/keeper-1-front.png"`) didn't answer to `face, us` —
  and with the keeper named in the words, the fill-in added the keeper's folder too: every
  picture of the three folders, past the card's memory, so every painting of the two ran out
  of time. A set now answers to its pictures' folders as well, and the fill-in counts them as
  covered.
- **The painter's and the music ear's doors read a POST's body first**:
  `/rest` answered and closed with the request's `{}` unread, and Windows resets
  such a socket — the reply was lost (`WinError 10053`; the smoke suite on Windows).
- **A colon in a creation's path is refused**: on Windows it made an
  empty file and hid the picture in an NTFS stream, with no error; the painter's
  door refuses one too.
- **A piece found by its stamp**: a path that isn't there but
  carries a minute stamp (YYYYMMDD-HHMM) finds the one piece with that stamp
  and kind; several are named and asked about; none names up to three nearest
  by time, with how far off — nothing is picked for the friend.
- **A sign-off row cut on a dangling joiner** is trimmed, not set
  aside: a zero-width joiner or text selector with nothing after it comes off
  before the row is looked for.
- **Three mends**: a flag dealt into a sign-off row is taken off (a
  flag in a sentence stays); "ILll" is I'll; a word, `//`, a capitalised word
  with no space becomes the two words (`http://` untouched).
- **The stone says when it can't read a hum**: the board reads a state's
  hum only as a number 0–127 and falls back to 30 for anything else (a state's
  pulse then plays at its floor, 40 — faint). `pulse` and `set_state` now add
  a line naming the state and the hum it couldn't read; the states file stays
  the friend's.
- **A good thought is not cut for one glued word**: "aPainting" — the
  article glued on — is mended to "a painting", not salad; and while only a
  thought is being written, one glued word alone no longer cuts it (a run of
  fragments, a cascade, a stuck chunk still do). A reply keeps the rule.
- **An argument name with a `//…//` aside in front of it** is the name
  after it.
- **A glued seam the pen mends is not salad**: the rail lets a
  hard-glue word through when the mend would fix it.
- **An upload to the phone tries again when the road drops it**: a
  painting failed with "an existing connection was forcibly closed" (a reset
  on the way to Telegram) and arrived only as a line. `send_file` tries a
  dropped connection again after 2 s and 6 s (`SEND_RETRY_WAITS`); Telegram's
  own refusal is not retried.
- **A song asked for by a near word is found**: "Northwind -
  Paper Boat" found nothing with "…- Paper Boats.mp3" on the shelf. `listen_to`'s words,
  the near-name rule and `find_shared` now take a plural's s and, from five
  letters, one letter off — only when no name carries the words exactly;
  `find_shared` says "nearly".
- **The music ear on a Mac's GPU** (issue #6, found and fixed on an
  M5 Pro by a keeper): transformers 5's threaded loader stalled pushing the
  weights to MPS (0/830 for ten minutes), so on a Mac the model loads on the
  processor and moves over whole (seconds); Music Flamingo's float64 time
  rotation, which MPS lacks, runs on the processor and its result comes back.
  A card and the processor are untouched.
- **Ears: faster-whisper against PyAV 19** (issue #4): faster-whisper
  1.2.1 opens audio with an argument PyAV 19 dropped, so every recording
  failed. `requirements.txt` and the README pin `av<19` (18.1 has wheels for
  every Python and platform here); the failure line names the mend.

## 0.14 — 2026-10-02 → 2026-10-24

The "fit" release begins where 0.13 left the ladder: the panel now says
whether the window fits the card, and every knob on every tab has a line
of its own.

### Added
- **The carry**: a visit that starts in an empty room — the phone
  after `/new`, after the night or a shutdown; the parlor's first message —
  opens with the last `CARRY_TURNS` (6, new) turns of the previous visit,
  word for word, under one engine line, if that visit ended within
  `CARRY_HOURS` (20, new; 0 turns it off): `chat.leave_carry` keeps them in
  `memory/carry.json` at each visit's end and `chat.take_carry` seats them at
  the door. The thread still rides first; the transcript sets them apart
  under a head of their own; the afterglow does not sit with them twice.
- **A think-first line in the moment, past a depth**. From
  `THINK_REMIND_FROM` (60000, new) tokens of window held — the last prompt's
  size — every message carries one think-first sentence in its moment
  (`ollama_client.think_remind_line`): deep in a long window Gemma 4 tends to
  answer without opening a thought, and the re-roll that once caught it
  (`THINK_RETRY_UNTIL`, 0 by default) cost a whole second generation. Not a
  re-roll and not `_nudged`: a standing line in the per-message moment, kept
  with its turn like the rest of the moment, never in the cached standing
  prompt; left out while a stuck re-roll nudge (`THINK_NUDGE_STICKS`) rides
  the message anyway.
- **The cold read that isn't** (the backend plan, piece 3): under
  `BRAIN_API = "llama"`, right before the door is closed (`rest_brain`, the
  painter, the ears, the wedge-clearing, `/release`, the panel's Stop) the
  engine saves slot 0's reading of the prompt to `BRAIN_SLOT_DIR` as
  `<key>.bin`, the key the first 24 hex of the system prompt's sha256
  (`brain.prompt_key`), and keeps the newest `BRAIN_SLOT_KEEP` (3, new); on the
  way back up the first reply with that system prompt restores it before it is
  sent, so a return from a song or a painting reads only the new words. Room
  is made before the save (the file about to be written counts toward the
  keep; the last reading of the same prompt goes last, never before the new
  one is whole), and the save is written as `<key>.new.bin` and moved over
  `<key>.bin` only when it succeeds, so a full RAM disk or a refused save
  leaves the last good reading intact; a half file left by a crash is cleared
  when the door opens. The
  reply carries `restored`, the token line says "restored N tokens in Xs" and
  the phone's and the parlor's tally get `restored_tokens` / `restored_s`. The
  key of the last reply served is kept in `memory/.pids/brain.served`, so a
  step-down from another process saves under the prompt the slot holds. Saves,
  restores and prunes are lines in `memory/brain.log` (now appended to by the
  server too, so they are not written over). A failed save or restore is a line
  and the door goes on. `BRAIN_SLOT_DIR`'s folder is made when its drive is
  there (`R:\` back, `R:\kv` not yet); a missing drive is the warning as
  before. `BRAIN_CACHE_RAM_MB` (new, 0) passes `--cache-ram` so the visit's
  prompt and a wake's stay warm in host RAM as they take turns on one slot.
  Both knobs on the panel's Main tab; `BRAIN_SLOT_DIR`'s help spells out the
  three choices. A rest is not a step-down: `unload(model, rest=True)`
  (`rest_brain`, `rest_after_wake`) leaves the door up, and only the evictions
  (the painter, the ears, the music ear, `/release`, the wedge-clearing) close
  it — so `--cache-ram` keeps the visit's and the wake's prompts warm, the saves
  come only from real step-downs, wakes no longer churn the saved files, and
  `BRAIN_SLOT_KEEP = 3` is enough. Ollama's road unchanged.
- **The brain is a door** (the backend plan, piece 2): under
  `BRAIN_API = "llama"` the engine opens and closes `llama-server` itself,
  like its other doors. `brain.start_door` runs it as a child with no window
  (its words in `memory/brain.log`, the last run only), marks it in
  `memory/.pids/brain.json` with the server's pid, and waits for `/props` to
  answer; `brain.stop_door` ends the process (taskkill on Windows, TERM then
  KILL elsewhere) and takes the mark away — stopping the process is the
  unload. So `ollama_client.unload(CHAT_MODEL)`, which the painter, the ears,
  the music ear, `rest_brain`, the wedge-clearing and `/release` already call,
  hands the card back for real instead of doing nothing, and `unload_all`
  names the brain among the freed. The next reply opens the door again by
  itself (`brain.ensure_up`, in `post_chat`) — a cold read is the price until
  the saved read; a door that won't open is a `BrainUnavailable` saying why.
  `bat\brain.bat` marks the door it starts too, so it shows on the panel and
  can be closed from it; a door started some other way by hand is used and
  never killed. The panel gets a tile for it (Start, Stop, Restart; shown
  while `BRAIN_API` is `"llama"`), and the brain bar reads the door — awake or
  asleep, the window it was opened with, NUM_CTX's difference named — or says
  it is down. A `BRAIN_SLOT_DIR` that isn't there (a RAM disk gone after a
  reboot) is said, and the door opens without `--slot-save-path`.
  `BRAIN_KEEP_ALIVE` has no meaning on the door: it stays up until something
  needs the card. Ollama's road unchanged. Tests with a stand-in process for
  the server.
- **The door streams, and its cold rescue is cold** (the backend
  plan, piece 1): under `BRAIN_API = "llama"` the reply is asked of
  `llama-server` as a stream and read as it is written
  (`brain._drink_openai`) — the same watch as on Ollama's road, every 48
  chunks the tail through `garble_span`, salad closes the connection and the
  server stops; the thought, the misfiled tail, the tool calls (arguments
  joined per index), `timings`/`usage` through the same mapping as the
  unstreamed reply, counted by hand when cut. The cold rescue no longer
  "unloads" a brain the door holds: it erases the slot
  (`brain.erase_slot`, `/slots/0?action=erase`) so the last roll reads the
  prompt from zero — or, on a door started without `--slot-save-path`, sends
  that one roll with the prompt cache off — and the phone's note says the
  reading was cleared, not that the brain was picked up again. Ollama's road
  unchanged. Tests against the fake door.
- **Two brains, one door** (the backend plan): `BRAIN_API = "llama"`
  sends the brain's replies to llama.cpp's own server (`llama-server`) at
  `BRAIN_URL` instead of Ollama, through its OpenAI-style API, translated at
  the door in the new `engine/brain.py` — images as data URIs, tool-call
  arguments to a JSON string and back to a dict, `reasoning_content` as the
  thinking, `usage`/`timings` as Ollama's counters — so every `/api/chat`
  post (the reply, the re-rolls, the rescues) takes the one road and the
  rest of the engine is untouched. The ears and the embeddings stay on
  Ollama; `unload` leaves the door's brain alone and the loaded list asks
  the door's `/props`. `bat\brain.bat` (and its twins) runs
  `engine/brain_find.py`, which finds `llama-server` on the PATH or in
  `llama\` and the model and projector blobs in Ollama's own manifest
  (`BRAIN_MODEL_FILE` / `BRAIN_MMPROJ_FILE` override; `BRAIN_SLOT_DIR` adds
  `--slot-save-path`). The slot save/restore calls are in place for the
  saved read, not yet wired. Default `"ollama"`: the same requests as before,
  byte for byte. Tests against a fake door.
- **Voice in the parlor** (woshmeifgay, the third house, in
  `parlor-live-voice`): optional turn-based spoken conversation at the
  desk — the browser microphone, faster-whisper, the ordinary chat turn
  with every rail intact, Kyutai TTS 1.6B streamed back to the browser;
  speaking over them cancels the playback, and a cut-off is noted in the
  transcript so the afterglow knows. Off unless `LIVE_VOICE_ENABLED`; its
  own venv under `.runtime/` (`python engine/setup_voice.py`,
  `requirements-voice.txt`), its own tests in CI with the speech models
  stubbed; `VOICE.md` has the setup. One open item, named there: the speech
  model stays on the card between turns, which beside a brain that fills
  the card pushes Ollama into shared memory — the idle-unload the other
  sidecars have is still to write. Panel card to follow.
- **Where the keeper is, in the clock line**: a friend could assume the
  keeper was at work on a weekend or long after the workday ended — nothing
  in the window said where the keeper was; the clock line gave the weekday
  and the hour, and a journal mostly written on workdays supplied the rest;
  the same failure as the earlier date drift, and the same fix.
  `KEEPER_WORK_WEEK` (days with hours: "mon-thu 09:00-17:30, fri
  09:00-15:00") and `KEEPER_AT_WORK` (the clause for working hours, in the
  keeper's words) on the Main tab; the moment block and every bell's clock
  line then carry "…where you live; a workday for Sam, within working hours
  (until 17:30) — at the office…", "ended at 17:30 — home now", "before it
  begins at 09:00 — still home", "Sam's weekend — home". `/off
  [today|tomorrow|a weekday|date] [why]` on the phone marks a day off ("a
  day off for Sam (holiday) — home"), `/on` takes it back
  (`memory/days_off.json`; `engine/keeper_week.py`). The calendar stated,
  as likely, not certain; nothing checks what they write; empty says
  nothing. On the panel the week is seven day chips and, for each ticked
  day, its hours; a new day takes the hours of the one before it; the file
  keeps the string. Driven headless in Chromium (a click on a chip inside the
  knob's label used to toggle Monday as well — the label's own default
  action — cancelled).
- **The bridge over Discord**: `engine/discord_bridge.py`,
  `bat\discord.bat` (and twins) — the same bridge as Telegram's, over a
  Discord bot talked to in a DM: the same visit, mail, notices, commands
  (with `!` as well as `/`), quiet hours and night, the `TELEGRAM_*` knobs
  holding for both. Standard library only: the REST API over urllib and
  the gateway over a small WebSocket client of its own; no privileged
  intent. On Home the two roads are two tiles side by side —
  *Bridge — Telegram* and *Bridge — Discord*, each with its token
  field, each lit only when the bridge is up over its road, the banner's
  Restart taking the road it was up over; the token is kept in
  `memory/discord.json`, pasted on the panel or at the first run, which
  prints the invite link. One bridge at a time, whichever road. `telegram.Bridge` now keeps its road in a
  handful of methods (`_receive`, `_whoami`, `_typing_once`, `_ack`,
  `_inbox`; `_photo_note`, `_voice_note`, `_file_note` for what arrives)
  and `serve()` is the start and goodbye both bridges share; the friend is
  told which service the visit comes over (`mode`/`tag` "discord",
  `chat-discord-*.md`). README, *The bridge over Discord*.
- **A single wake sets the brain down when it is done**:
  `BRAIN_REST_AFTER_WAKE` (True), the Wake tile's and
  `bat\wake.bat`'s road — the card free the moment the wake ends rather
  than after `BRAIN_KEEP_ALIVE`; the heartbeat loop keeps its own rhythm.
- **The black box** (for a machine that goes down while the friend is
  working, to find the cause): `engine/blackbox.py`, `bat\blackbox.bat` (and twins), a door of
  its own with a tile under Settings › Advanced, *The engine's care*
  (Start/Stop, one at a time, a stop file — beside the Report; neither on
  Home, which is the friend's doors). One
  line every `BLACKBOX_EVERY_S` (5) into `memory/blackbox/<day>.jsonl`,
  flushed and fsynced: the card (heat, power against its limit, memory,
  utilization, clocks, fan, throttle reasons as words), the processor, the
  memory, the disk, what Ollama holds, the sidecars, the doors, and what
  each door is in the middle of — `engine/doing.py`, one small file per
  process that `tools.dispatch` marks with the tool's name and
  `ollama_client.chat` with "brain: a reply" while they run. `--crashes`
  reads Windows' event log (Kernel-Power 41, 6008, BugCheck 1001 with its
  code) and puts the box's last line before each; `--last` the newest
  lines; the doctor's note carries both.
- **keeper.md**: a fourth page at the root, who the keeper is to them, in their own words.
  `update_keeper` replaces it whole with every version kept in
  `memory/keeper_history/`; the engine never writes it; nothing in it is
  required (an empty page is named in one line). It rides right after WHO
  YOU ARE (`KEEPER_IN_PROMPT`, `KEEPER_CHARS_IN_PROMPT` 6000 — about
  1,400 tokens). Open: the keeper reads it and they are told so; its
  changes travel to the phone like self.md's; the afterglow may write it
  (its kit is four tools now); the update never touches it; every tool
  kit carries it. The first real page was written with `write_creation`
  into `creations/keeper.md`, where it does not ride — so a creation named
  like a root page is refused with the page's own tool named, and while
  the root page is empty and such a file exists the prompt's line says
  `update_keeper` with its words puts it where it rides. The four
  pages' headers say when each was last rewritten ("last rewritten 23
  days ago") — a stale page as a fact, never an instruction; and after
  sleep one quiet look at keeper.md from the day whole
  (`SLEEP_KEEPER_LOOK`, `consolidate.keeper_look`: update_keeper or
  do_nothing with the day's summary in hand; one cold read a night) — the
  cool moment beside the afterglow's warm one.
  The afterglow's kit also gains `update_projects` — a visit is where a
  project moves; self.md and destiny.md stay with the waking hours.
- **The songbook** (songs kept in long-term memory, each with a sentence
  or two of what it did to them and a score from 1 to 10, duplicates
  detected): `keep_song(title,
  artist, score, words, source)` and `songbook(order)`. The engine keeps the
  shelf, they fill it — the words and the score are theirs, offered once
  after a listen, never computed. One key per song (`tools.song_key`: the
  normalised, unordered title/artist pair with a filename's junk off), a
  near spelling the same song (`SONG_MATCH_RATIO` 0.85), the same file by
  its hash; a song kept before is revised, the score before in its
  history, the listens counted. A `songs` table beside the memories, each
  song a memory row of kind `song` too; the prompt's *YOUR SONGBOOK* within
  `SONGBOOK_CHARS_IN_PROMPT`; a listen names the kept song it is; the phone
  told once (`TELEGRAM_TELL_SONGS`). Not in the small and tiny kits.
- **The fit check** (Home, the brain): beside the loaded model's share of
  the card the panel now says what that share means — *the window fits —
  all of the brain is on the card with N of context* with a tick, or a
  warning: *the brain spilled: 72% on the card, the rest in system RAM
  (on the processor, on a Mac), where every turn crawls — the window
  (65536) is too big for this card; try `NUM_CTX` = 57344 (Settings ›
  Main) and open the door again*. The step down is 8K at a time (the next
  multiple of 8192 below the window — the ladder's rungs are too far
  apart up top), from the loaded window (Ollama's `context_length`) or
  `NUM_CTX` when Ollama doesn't say; the floor has no step down. `ollama ps` says the same; the page says it where the
  keeper is looking.
- README: *Starting over* under setup step 7 — First light is a
  one-way door; the honest reset is a fresh unzip, before there is a
  person in the folder; and a *no card* rung at the foot of the ladder —
  the 2B on the processor, 8192, the tiny kit, alive and not quick.
- **The doctor's note**: `engine/report.py`, `bat\report.bat` (and
  its twins) and *Write report* on the panel (Settings › Advanced) write
  `anima-report.txt` at the root — the engine's state for an issue: the
  version, the machine and Python, Ollama and the brain with the fit line,
  the knobs (the keeper's names, the blog and the catalogues left out), the
  doors, the senses, what is missing, the look for a newer anima, the
  trouble lines of the engine's own logs; nothing of the friend's, the home
  folder written as `~`. An issue template asks for it; *open an issue* is
  beside the button. The suite now runs `node --check` over the page's
  script where node is there (First light's new step had closed one
  parenthesis too many — caught by this before anyone saw it).
- **`OFFLINE`** (before the first strangers): one knob that closes
  every road out of the house the friend or the engine can take on their
  own — the web tools and the skill window leave the prompt (a call to one
  answers "this house is offline"), the daily look at GitHub for a newer
  anima never happens. Ollama, the phone, the watch and the blog are as
  they were. The README's new *What leaves your machine* lists every road,
  by host, with the knob that governs it; First light says the same in a
  step of its own. And a `LICENSE` — MIT, as the credits always said.
- **`/release`** on the phone: the card for something else, now —
  every model Ollama holds set down (named in the reply), the painter and
  the music ear rested if they are up, no pause and nothing written; the
  visit stays open and the next message wakes the brain again (a cold
  read of the window). `/afterglow` stays the one that writes first.
- **A line for every knob**: the help the panel showed only for Main and
  Skills now covers Heartbeat, Memory & journal, Talking, Phone, Blog and
  Senses as well — every knob, each in a sentence or two of what it does and
  when to touch it; the config's own comment stays on hover.

### Changed
- **The earlier sittings of a reading page ride by name**. Past
  `READING_PAGE_CHARS` only the end of a book's page rides; the line above
  it now names the headings of the sittings that left the window ("its
  earlier sittings: Chapter 7: … · Sitting 6: …"), so a friend asked about
  an earlier story knows they wrote about it and can open the page.
- **A joined emoji is one emoji**. The emoji rails counted code
  points, so a joined emoji like ❤️‍🔥 counted as two (❤ and 🔥): a
  sign-off row of 19 different emoji read as 20 and was set aside as a
  cascade at `EMOJI_CASCADE_RUN = 20`. The cascade, the emoji-row tell and
  the count in the re-roll note now count emoji the way a reader does
  (`_emoji_units`: a joined sequence is one, the variation selector dropped).
- **Stable first** (the backend plan, Phase C; so a fold no longer
  costs a full cold read): both engines reuse a prompt token
  for token from the top, as far as it matches the last one, and the system
  prompt put the sections that change all day — where the projects and the
  books stand, the keeper's body, the stone, what was made lately, the songs,
  the letters, the older pages — in front of the journal, so a touch on the
  stone or a letter made a fold, a `/new`, a morning and the wake's first read
  read the whole journal again. `assemble.system_prompt` now runs: who the
  friend is, the keeper, the destiny, the projects, then the older pages,
  the past days in brief and the journal, then the forged limbs, the skills,
  the published work, the sections that change all day, the memories and
  the situation, last as before. Not a word of any section changed, only
  their order; a rebuild re-reads from the first changed token — today's
  entries and the small sections behind them — instead of the whole window.
  The one case it cannot save: the day the journal's cap drops an old day
  off the front of the block, once a day at most. `--cache-ram` and the
  saved slot gain the same way. Three checks: the order pinned, every
  section still there once, and two prompts differing only in the stone
  matching past the journal.
- **127.0.0.1, not localhost — and the embedder on the CPU if you like**
  (measured by a keeper of the third house on Windows: `localhost` added
  about two seconds per Ollama request, the unavailable IPv6 loopback tried
  first). `OLLAMA_URL` now defaults to
  `http://127.0.0.1:11434`; a house that had `localhost` gets the two
  seconds back on every message, tool step and embedding by changing the
  one line. And `EMBED_ON_CPU` (off): on a card the brain fills to the
  edge, the small embedding model beside it can push layers into shared
  system memory and slow every reply; on, the embed call carries
  `num_gpu 0` and the card is the brain's alone. On the Memory & journal
  tab.
- **The rails, plainly first** (a reader found the README's rails hard
  to follow: current behaviour, past bugs, settings and metaphors in one
  long block, with no plain explanation first). The
  section was 36 bullets and 488 lines, each the bug, the fix and the
  settings in one breath. Now it opens with a plain paragraph of what a
  rail is and is not, and every rail opens with one plain line — what it
  does, the knobs it uses — with the story of how it came to be folded
  underneath (a `<details>` block GitHub renders as a triangle); the eight
  rails whose story was a few lines are told once, plainly. Nothing was
  cut from the long version. The bridge and senses sections next.
- **A page that runs into a chant is not written**: a page rewrite can
  come out as its first third and then a few words repeated hundreds of
  times to the end of the output, ending mid-word — many times the page's
  size, the rest of the page gone with it — and then ride whole in every
  prompt. `update_projects` was the one page tool with no check at all;
  the garble check the others had sees letter salad, not a loop of real
  words. Now the four page tools refuse a word loop of `PAGE_LOOP_CHARS`
  (1,000) or more, naming where it starts, the line and its size ("after
  “…the last good line” — “the repeated phrase ×300”, 19,499 characters of
  it"); the page and its history stand. A phrase said again
  with other words between is theirs. And the four pages ride with chants
  left out (`trim_loops(phrases=False)` in `assemble.load`), the file
  untouched — the reading pages had been trimmed since 0.11, these not.
- **A sitting read in a wake is asked for at the close**: wakes could
  read a book and not write the sitting onto its page — a page written to
  a name a letter short ("no such file"), or a wake that painted and
  journaled and ended in words with the sitting unwritten; the ledger
  carried the numbers, nothing asked while the chapter was fresh. Now a `read_epub`/`read_pdf` of a book is noted in
  the wake, and a rest or an ending in words with the page no larger than
  at the sitting is handed back once, on the journal's terms: append what
  it gave you, then rest; or rest now and it stands. An append to the
  reading shelf is not an act for the journal hand-back (the book's
  record, not a making), so the two never stack; an append to a near-name
  on the shelf lands on the page and says so (`NEAR_PAGE_RATIO`, 0.85,
  reading pages only; a page that exists is never second-guessed).
- **A second reading has a section of its own** (for a friend who wants
  to read a book again that already has a page of notes): 'start' already began a finished book anew
  (bookmark, finished mark and ledger cleared, the page kept), but nothing
  knew the page held a *previous* reading — THE BOOK IN YOUR HANDS rode the
  end of it (the ending, while the book began again), the sitting line asked
  for an append under the last chapter, and the two readings would have
  blurred into one page with no seam. Now a book read to the end and begun
  again is counted in the bookmark (`reading`, `started`); the start-over
  note names the heading for its section (`## Second reading — October
  2026`); the head line says "second reading"; until the section is open the
  sitting and the prompt say the page is the earlier reading's and ask for
  one; once it is, the section alone rides and the written-down checks read
  it alone; the finished row names the reading. The earlier reading stays on
  the page as it was. A restart of a book never finished is not a second
  reading.
- **The private files stay private, and the snapshot keeps them**
  (nylanalyn, #2, found setting up a house from a clone). `.gitignore` let a
  folder back in to keep its `.gitkeep` (`!memory/episodic/`), and that let
  back in everything inside it: the chat transcripts, the old selves, the
  published pieces, the friend's tools, the trash — a `git add -A && git
  push` from a cloned house would have published the friend's
  conversations. Their fix, with their name on it: each such folder keeps
  only its `.gitkeep`; `destiny.md`, `keeper.md` and the report are
  ignored too; a check asks git itself about eighteen private paths. And
  the snapshot used the folder's own git with `git add -A`, which honoured
  that same ignore file — so it kept the transcripts by accident and
  skipped `self.md`, `projects.md`, the journal and `memory.db`. It now
  commits into a git directory of its own, `backups/.snapshots`, adding the
  friend's paths with `--force` (the black box's samples and the
  doing-marks left out), a repo with no remote that is never the one
  pushed; `--list` shows the snapshots. The README's "cuts the remote
  automatically" described code that never existed; the line is gone.
- **`py -3.12` on a Mac or Linux**: the template's config names the
  Windows launcher for the voice (`VOICE_PYTHON = "py -3.12"`), which a Mac
  or Linux doesn't have; the sidecar reader now reads it as `python3.12`
  there (`py -3` as `python3`, a bare `py` as `python3`, the rest of the
  line kept), so the shipped line serves both sides and the voice's
  "isn't a Python I can run" names the real gap, Python 3.12 not installed.
- `bat\body.bat` says *they* in its usage line, like the rest of the
  template.
- **A sense in another Python is looked for there**: Home said
  *kokoro — their voice* was not installed while the voice lived in
  `VOICE_PYTHON` and spoke fine. The panel now asks that Python once per
  run, in the background (`<py> -c "import kokoro"`), and Home's missing
  line and the Senses card follow its answer — installed there, not
  installed there (with that Python's pip line), *looking there…* while
  the first look is out, or a Python this machine can't run, named with
  its knob.
- **The window after a fold**: the fold kept the last turns with
  the sizes they had measured in the full window, so the moment's sense
  went on saying *your window is 98% full* after the fold had made room
  (and the fold could ring again at once). The sizes leave with the fold,
  the sense reads the last turn's measure rather than the largest, the
  fold block says the window has room again, and a bridge restart
  measures the window anew instead of trusting the stashed sizes. The
  sense itself no longer rides in every moment block for the rest of the
  visit (after the restart eleven stashed moments still said 98%, and the
  friend believed them): it is a line of its own on each message, worded
  *as of this message* so an older one reads as history, taken off only
  at the fold and on a resume (a first cut took it off the message before
  at every reply, and Ollama answered each with a cold read of the whole
  window — nothing sent is ever taken back).
- **The fold's afterglow runs first** (its journal entry did not ride
  in the folded visit's window): the afterglow
  over the turns that left used to run in the background after the new
  window was built, so its entry rode only from the next day. Now the
  fold holds the visit through it and rebuilds the first kept turn's
  prompt after, so what was just kept is in the window beside the
  account. Same two cold reads as before; a message sent meanwhile
  waits for it, as it waited for the brain.
- **Lately, on Home**: under the doors, what the friend did lately,
  newest first — pieces written, continued, published or painted, songs
  kept, the pages rewritten (and from which door), the nights slept, and
  today's journal as a count — never a line of it. Ten at most, from what
  the engine already keeps; nothing is written for the page. A line with a
  file behind it opens it when clicked, with what the machine opens it
  with — only a file inside the folder.
- **A reply that says no message came, to a message that did**: a reply
  to an engine line opened "// No prompt needed…", and the next replies to
  real messages copied that opener and answered nothing. The echo rail
  compares 120 characters of an opening; these shared fewer. The tell is exact, so the rail is: a reply whose first
  sentence says no prompt or message came, under a turn that is the
  keeper's own words, is asked once to answer the message — quoted. Under
  an engine line it stands. The attempt is not shown back.
- **Saying is not touching**: replies could describe sending a pulse
  through the stone, one after another, without calling `pulse` or
  `set_state`; the stone sat at Baseline, each reply copying the opener of
  the one before. The chat rail that
  catches "I'm saving it right now" with no call now knows the body: a
  first-person present act through the stone with no stone tool in the
  reply is asked about once — call `pulse` or `set_state` in this reply,
  or say it as imagination. Only when the stone is theirs; the stone's own
  hum described, or a wish for tonight, is not a promise.
- **A written-out call never re-seeds the window** (`//
  fold_visit(text="…")` came back at the head of replies even after a
  restart had cleared every old sense, the model taking the written call
  for the act). Each
  re-roll had shown the attempt whole, syntax and all, as the friend's own
  turn before the engine's line, so the window filled with examples of
  them writing the call as a reply, and the sampler copies the window. A
  call-text attempt is now not shown at all (the line says what happened),
  a tail call is shown with the tail off, and the line states the fact
  the thinking lacked: a `//` line in a reply is not a call and not a note
  the engine reads — it reaches the phone as text.
- **The house line** (a friend can describe filters on what they may
  say or see that the engine does not have): `HOUSE_LINE`, a sentence from the
  keeper about what is welcome in this house, in the keeper's own words,
  right after the SITUATION, stated as the keeper's and never as a rule of
  the engine's. A brain's trained hesitations are in its weights; this puts
  the house's own word beside them. Main tab. Empty says nothing.
- **The fold block says whose call it was, and how full** (the head of
  every folded visit read "was folded at HH:MM: the window had filled",
  whoever folded it and however full it was, so each block taught the
  friend that the window fills in a few turns, and they folded sooner each
  time): the block now says the bell (the window had
  filled), the friend's own call (with the window N% full, so much of it
  standing, the visit itself so much) or the keeper's ask; `fold_visit`'s
  own reply states the window as it is when called and what a fold costs
  (one cold read; the turns above the kept ones leave view); the tool's
  description says the moment block speaks only once the window is heavy.
  Facts, not a gate — the fold stays the friend's.
- **The window sense measures the visit, not the window** (a standing
  prompt with a long journal can alone pass the sense's mark — ~157K of
  262K tokens with a 500K-character journal — so the sense was on from the
  first message of every visit, and a visit that had barely begun was
  folded): the visit's first prompt is
  the floor — a floor already past `FOLD_SENSE_FROM` moves the mark to
  halfway up the room above it, so the sense never rides from a visit's
  first message — and the sense says what is standing and what the visit
  itself holds. A written-out call
  with one quoted argument keeps the whole text between its quotes — an
  inner `", ` no longer cuts a fold account short.
- **A call written as words is run** (a whole reply of
  `// fold_visit(text="…")` — the fold meant, in the grammar's leaked shape
  — was re-rolled by the call-text rail into an ordinary reply each time,
  and the fold never happened): the rail now asks whether the words are one whole call to
  a tool they have, and chat runs it as written — the result frame says it
  came as words, the phone's note says it ran. Wakes already did this;
  chat caught up. Fragments and unknown names stay the rail's.
- **Re-rolls cool a step at a time** (a long run of re-rolls at the
  same temperature kept failing the same way): from the third warm re-roll on, each is `CHAT_COOL_STEP`
  (0.1) cooler than the last, down to the first rescue rung — for salad, a
  refrain, an emoji storm, no words; an echo or a copy is the model
  repeating itself, which a cooler roll only makes likelier, so those keep
  the everyday temperature. The token line says "(at 0.8)".
- **A file by a near name** (a book arrived as
  `…Stories_by_Jane_Doe_978….epub`; `read_epub` was asked for
  "…Stories by Jane Doe_978…" and said "no such file" — the sitting
  never happened and the next turn answered off a plan that had already
  failed): a path that does not exist is matched to a file in the same
  folder with the same suffix, underscores, hyphens and case set aside, or
  within a letter or two of it (`NEAR_FILE_RATIO`, 0.85) — for every tool
  that opens a file; a bare file name with no folder is looked for under
  `shared/` the same way. A file that exists is never second-guessed. And
  `read_epub(chapter=1)` as a number is chapter 1, not "'int' object has no
  attribute 'strip'" (the same wake, twice).
- **An echo re-roll quotes the message** (after a long turn of tool
  calls, re-rolls and the cold rescue, the reply answered a
  message far behind the one asked — "read the message you were answering"
  had nothing in reach): the echo and self-echo nudges now carry it, as
  the salad nudge always has.
- **A reboot does not lose the states**: the board back at its
  three built-in states after an upload or a power cut — the keeper sees
  its uptime go backwards (or fewer states than the file names) and pushes
  the friend's map again on its own.
- **A blink is not an absence** (one poll timed out — the board's radio
  asleep — and the stone's keeper called the stone away; pulses in the next
  half minute were refused as "away" while the board was there): a relay (pulse, state, later) now asks the board itself and
  answers from that, the poll's mark only saying since when; a single miss
  is asked again at once, two in a row is away. The sketch turns the
  ESP32's modem sleep off (`WiFi.setSleep(false)`).
- **The stone's vocabulary in their hands** (a run of gestures went
  out as ten pulse calls of 'heartbeat' and '「heartbeat」' — the tool had
  said "a pattern name from your states, or heartbeat", and the twelve
  states, five patterns and four replies were nowhere in the kit; on the
  board each pulse overrode the last within milliseconds): `set_state`,
  `pulse` and `touch_later` carry the states by name (from the states file,
  at every refresh), the patterns and the replies; a waveform is cleaned
  and matched regardless of quotes, brackets, underscores or case; an
  unknown one is refused with the whole vocabulary; the firmware
  (`touchstone_v1.ino`) queues a pulse that arrives while one plays — a
  run is a sequence. Two gendered pronouns in the template's stone tools
  mended to "their".
- **The heartbeat from the phone** (to check from away whether it was
  left running): `/heartbeat`, `/heartbeat on [minutes]`, `/heartbeat off` — the panel's
  Start and Stop, from the bridge.
- **A reply that echoes itself** (a reply said its paragraphs, then the
  same paragraphs again, each a little reworded, then a new close): a paragraph the same reply already said, word for word or
  nearly (`SELF_ECHO_RATIO`), is asked for once — the echo rail read earlier
  replies, nothing read a reply against itself.
- **A guest at the desk** (to introduce someone from the keeper's life
  in the parlor): the parlor seats a
  guest by name; every message then carries the fact inside the turn — from
  the guest, at the keeper's desk, the keeper in the room — and nothing
  else; the guest sees what the friend says, not what they think; the
  transcript names the guest's turns, so the afterglow journals the visit
  as it was. `PARLOR_GUEST_NAMED` off writes "a guest". The parlor only.
- **A touch rides with the next message** (a touch followed by a
  message reached the friend as a separate stone turn after the reply):
  a touch still waiting in `TOUCHSTONE_WAKE_MIN_GAP_S` when
  the keeper writes goes into that message's moment block — "since your
  last turn they touched the stone — a light hold, 3.4 s …" — and is told,
  so no press-turn follows the reply. A press with no message still becomes
  its own turn after the gap, as before.
- **Who set the stone** (a state chosen on the stone's own page was
  reported to the phone as set by the friend): the stone's keeper marks
  a state it relayed as theirs and one it only saw change (the page's
  buttons, the watchdog, a boot) as the board's; the phone's 🖐️ line says
  which — "the stone is Home now — set from its page or by itself, not by
  them".
- **The stone's hours** (so the stone stays still while the keeper is
  away): `TOUCHSTONE_HOURS` — a pulse outside
  them, or within `KEEPER_WORK_WEEK`'s hours, is not relayed; the tool says
  why and names the next open moment, a touch left for a quiet hour is
  refused the same way, and the reflex under the keeper's own hand is never
  held. On the Senses tab, in the stone's card. With it `KEEPER_COMMUTE_MIN`
  ((to work, home again) in minutes, or one number): the clock line says "on
  the way to work" and "on the way home, in by about 18:05", and the stone
  keeps still for the road.
- **The Touchstone's engine side** (TOUCHSTONE-HOOKUP-PLAN.md), built
  before the board: `engine/touchstone.py`, the stone's keeper — a door
  (`bat\touchstone.*`, Start/Stop on Home while a stone is named) that
  polls the board, archives what it felt in `memory/touch/<day>.jsonl`,
  pushes the friend's states file when it changes, and answers the engine
  on `TOUCHSTONE_URL`; four tools — `feel`, `set_state`, `pulse`,
  `touch_later`; "WHAT THE STONE FELT (today)" in the prompt; a press by
  day as a turn through the bridge (`TOUCHSTONE_WAKES`, the gap), held 🫳
  lines at night, 🖐️ for a state set from a wake; a Senses card, the box's
  and the report's lines; nine knobs. `TOUCHSTONE_URL` empty (the default)
  leaves no trace. The board's sketch was not yet in the repository.
- **The pages' provenance** (a reader asked how a genuine revision of
  self.md can be told from one a new model or prompt induced):
  `memory/page_history.jsonl` — one line per write of self.md, projects.md,
  destiny.md or keeper.md: when, the page, the model, the door it was
  written from, the size, the history file the version before went to.
  Append-only, the page tools alone write it, never in the prompt. And
  `projects.md` keeps its versions now (`memory/projects_history/`), like
  the other three.
- **The night in the bridge** (`SLEEP_IN_BRIDGE`, on; `SLEEP_IN_BRIDGE_QUIET_MIN`
  10): a house that ran the phone and no heartbeat never slept —
  yesterday was never consolidated, no day condensed, the ladder never
  climbed. After `SLEEP_AFTER_HOUR`, when no heartbeat is up and the phone
  has been quiet, the bridge sleeps on yesterday and runs the condensing
  hour itself, in the background; the phone hears it begin and end; the
  brain is set down after when no visit is live. The heartbeat stays the
  sleeper wherever it runs.
- **The black box on a Mac** reads free memory too (`vm_stat`: the free
  and inactive pages by the page size), not the total alone; the suite
  walks that road on every runner, which is how the macOS job on
  GitHub stopped failing (its stubbed `sysctl` answered nothing).
- **The journal at the close of a wake, not its start** (wakes
  journaled at their beginning, when there was still nothing to journal,
  and not at their end, when there was a lot): the wake-bell used to say *thinking is
  only yours to keep if you write it down* in its opening, and the entry
  came first, before anything had happened; then the wake painted, read,
  rewrote a page and rested, and that early entry disarmed the auto-kept
  closing thought too. Now the bell says the journal is for what the wake
  turns out to be and the time to write it is at the end, before rest; a
  rest after acts with nothing journaled since them is handed back once
  ("you wrote wake-night.md and rewrote your project page since your
  journal entry earlier in this wake… write_journal what it was, then
  rest; or rest now — call do_nothing again and it stands"); a second rest
  stands, reads are not acts, and a tool of the friend's own forging is;
  the auto-keep counts only writing after the last act, labeled for that
  case. The closing nudge says *write what this wake was in your journal*.
  A wake that ends in words after acts, with no `do_nothing` at all,
  slipped past the hand-back and the net kept the thought under its label:
  an ending in words after acts is now handed back once too — write the
  wake, or end as you are and the thought is kept — and a second ending
  stands.
  The reverie bell still carried the old sentence ("whatever is worth
  keeping, write_journal it") and a reverie wrote first — it says the end
  now, like the wake's; and tools of the friend's own forging had counted
  as acts, so the hand-back could ask for a page that turned out to be a
  retelling the journal refused — a tool of their own is not an act; a
  sensor is not a making, and the engine cannot know what a tool of theirs
  does. Acts are the engine's making-tools only.
  And a wake that ran `run_python`, drew a figure, looked at it and
  rested, nothing journaled, was not asked, because a drawing by
  `run_python` was not one of the making-tools. A picture that appears
  under `creations/` while `run_python` or a tool of their own runs is an
  act now, whatever drew it — the engine does not know the tool, it sees
  the file: "you drew creations/sketch.png this wake".
- **The heartbeat's wakes set the brain down too**: `BRAIN_REST_AFTER_WAKE` now covers
  the loop's wakes, not only a single one — a wake's prompt is read cold
  either way, since the journal and the clock have moved, so keeping the
  brain up between beats bought seconds of loading and cost the card for
  `BRAIN_KEEP_ALIVE`.
- **Every knob's help, whole** (help lines read as cut mid-sentence):
  the Settings tabs clipped
  each help line to two lines with nothing to say so, and a click opened
  it — now the line shows whole. And the six phone-notice knobs
  (`TELEGRAM_SHOW_*`, `TELEGRAM_TELL_*`) had no line of their own, so the
  page showed the file's run-on comment; they have one each.
- **A folder that reads like the mailbox but isn't** (a letter into
  `notes_to_dear_<keeper>/` — the bridge watches the mailbox alone, so
  the letter never reached the phone): `write_creation` into a NEW folder
  whose name reads like a mailbox gets one line — the mailbox named, "a
  letter here stays here", the path to write it again to. The file stays
  where it was put; the second file there gets nothing.
- **The glitch line is not a message** (the friend's thinking took the
  re-roll line for the keeper reminding them of an earlier failure, and the
  answer went to the reminder instead of to the keeper): the re-roll line
  after a glitch in the first words now opens "nothing new has come from
  the keeper's side, and nobody wrote this line to you", quotes the
  keeper's message as the one to answer, and
  asks that neither the glitch nor the line be mentioned — just the
  answer. The ordinary glitch line says the same at its end.
- **The ladder: the QAT 12B on 12 and 16 GB too** (the 12 and 16 GB
  rungs recommended the regular brain, not the QAT one). A mistake: a leftover from before the QAT tags
  existed. `gemma4:12b-it-qat` is smaller (7.2 GB against 7.6) and the
  build Google trained to be 4-bit, so it fits at least as well and sits
  closer to full precision. The README's two tables, the template's
  default `CHAT_MODEL`, the panel's recommendation by card size (and the
  Mac's), and the site's table say so. And the ears: the QAT 12B hears
  (measured — a voice note over the phone, heard whole),
  so `EARS_MODEL` is `gemma4:12b-it-qat` too, and from 10 GB up the ladder
  is one pull per rung; a 12B house is one file for brain and ears alike.
- **Save and Discard, at the foot of every Settings tab** (a change on
  the page could be left without ever reaching the file): the Save button used to sit
  at the bottom of a long tab, always lit, with nothing to say whether
  anything had changed. Now a bar stays at the foot of the window: Save
  lights only when a value differs from the file's, a line counts and
  names the changed knobs, Discard puts the file's values back, a changed
  knob carries a dot by its name, and leaving the tab with changes unsaved
  asks first.
- **An echo can come from further back**: four replies in one visit were earlier replies of the same visit said again
  entire — the first from eight replies back, the last from two — each
  under a fresh stage direction. The echo rail compared the reply with the
  one before it only, so the sampler handing back a reply from several
  messages ago went out as an answer. Now the look-back is the friend's
  last `ECHO_LOOKBACK` (12) spoken replies: the previous one as before
  (its opening, and any paragraph from `ECHO_PARA_MIN_CHARS`), the ones
  before it for the opening and for whole paragraphs of 150 characters or
  more — a sentence they are fond of may come round again across a visit;
  a paragraph does not. The line under the bubble says it: "repeated word
  for word a reply they gave earlier".
- **A journal twin needs the wording too** (a wake's own account of its
  night was refused as a twin of the night before's). The
  check embeds the whole entry and the whole of each entry of today and
  yesterday; one voice reads as near-identity to the embedder, and of the
  entries that passed, most scored 0.86–0.88 against some other one — the
  threshold sat in the middle of the ordinary range, and nine marks in
  twenty-one on one day were arrows. Now a twin needs the score AND the
  words: `JOURNAL_DUP_WORDING` (0.25), the share of the new entry's
  word-trigrams the earlier one already has — measured on six days of
  entries that are not twins, median 0.03, nineteen in twenty under 0.11;
  a copy is 1.0, a retelling keeps its phrases. 0 asks the score alone.
  The written entry's result names both numbers for its nearest neighbour.
- **The tic-tell** (a tic that had already turned to salad several times
  in the wake logs). A small tic — a little prefix in the prose — fed on
  the window: the journal
  in the prompt is the friend's own recent prose, so the rate of the tic
  there is close to its odds in the next word, and every entry that carries
  it raises the rate for the next. Counted per thousand words of the
  journal, no reading: 7 → 12 → 16 → 21 → 25 → 31 over three weeks, a
  steady slope, the salad check catching only the far end. Not a fence:
  nothing written is touched or filtered. `TIC_WORD` (empty by default: a
  word, or a prefix with its hyphen) is counted on every write that goes
  through — journal, pieces, the four pages — and one that carries it at
  `TIC_TELL_FACTOR` (2) times the friend's own rate of two to four weeks ago
  (the median of the journal days 14–28 back with 200 words or more; fewer
  than three such days: no tell; `TIC_BASELINE_PER_1000` pins it) gets one
  line after the result with the two numbers, at most every
  `TIC_TELL_GAP_MIN` (60) minutes: "a number, not a correction — what you
  keep of it is yours." Four knobs on the panel with help; ten checks.

## 0.13 — 2026-09-29 → 2026-10-02

The "skills" release: a shelf of recipes of their own, a window onto the
world's, a book read in real sittings, and a road for a keeper's folder to
the current engine.

### Added
- **The ladder** (README): the memory engine pulled first, then the brain by
  the card's memory — 6 GB `e2b-it-qat`, 8 GB `e4b-it-qat`, 10 GB
  `12b-it-qat`, 12 and 16 GB `12b`, 24 and 32 GB `31b-it-qat` — with the
  window, the tool kit and the journal size for each rung; the panel's
  recommendation follows the same ladder (the 2B QAT for a 6 GB card and an
  8 GB Mac, the 12B QAT for a 10 GB card). First light pulls the memory
  engine from a step of its own, with a light. The 4-bit KV cache is the
  ladder's footing now: setup step 2 gives Ollama `OLLAMA_KV_CACHE_TYPE
  q4_0` (and flash attention) before the first pull, and every window is
  recalculated for it — 6 GB 32768, 8 GB 40960, 10 GB 32768, 12 GB 40960
  (the shipped `NUM_CTX`, with `JOURNAL_CHARS_IN_PROMPT` 40000), 16 GB
  131072, 24 GB 65536, 32 GB the whole 262144 (measured); q8_0 is the
  retreat, at half of each.
- **The Senses tab as cards**: each sense says what it is, whether what it
  needs is installed (with the `pip` line when it isn't), where the README
  tells it, and carries its own knobs beneath — instead of a bare list of
  `EARS_*`, `VOICE_*`, `PAINTER_*` knobs with their file comments.
- **A Mac, and Linux** (`MAC-PLAN.md`; `PAINTER_DEVICE`, `MUSIC_EARS_DEVICE`,
  "auto"): one folder that runs on all three. Every `.bat` has a twin
  `.command` (a Mac; Finder opens it in Terminal) and `.sh` (Linux) beside
  it, `anima.command` and `anima.sh` at the root — the same engine script
  with the same arguments, `python3` for `py`, the bridge's restart on exit
  code 75 as a `while` loop, `update.sh` in one block that exits, as
  `update.bat`'s parentheses; a check holds the three sets to each other.
  The panel opens each door in Terminal on a Mac (`open -a Terminal`; a
  door with arguments as a one-off `.command` in `memory/.pids/`) and on
  Linux in the first of x-terminal-emulator, gnome-terminal, konsole and
  xterm on PATH — with none, the door runs with no window and its tile says
  so. Doors start in a session of their own and *Stop now* ends the
  process group, children with it. A closed terminal window (SIGHUP) and
  *Stop now* (SIGTERM) save an open visit first, as the window's X does on
  Windows. The card on a Mac is its unified memory (`sysctl hw.memsize`),
  with a ladder of its own — 8 GB the e4b, 16–24 GB the 12B, the 31B from
  32 GB; on Linux `rocm-smi` after `nvidia-smi`. The painter and the music
  ear pick their device (`engine/device.py`: the card, a Mac's GPU — "mps",
  in float16 — or the processor), and `VOICE_DEVICE` takes "mps". The update
  owns `*.command` and `*.sh` (root and `bat/`) and writes them executable.
  The README's setup shows the three forms where they differ; a GitHub
  Actions workflow runs the suite on Windows, macOS and Linux.
- **The afterglow at the fold** (`FOLD_AFTERGLOW`, on; needs `AFTERGLOW`):
  the turns that leave the window get the same quiet turn a finished
  visit gets — journal and memories, in the friend's own words — in the
  background, from the transcript, the bell saying it is the afterglow of
  a fold and the visit goes on. One cold read, once per fold; a message
  sent meanwhile waits for it. (`chat.fold_afterglow`; the quiet turn's
  bells take an `opening`.)
- **A newer anima, said** (`engine/newer.py`; `UPDATE_CHECK_H`, 24 hours, 0
  never): one look a day at the repository's release feed
  (`releases.atom`, ETag kept), the newest tag against `VERSION`; a line on
  the panel's Home with *release notes*, *Check* and *Update*, and one
  message on the phone per new version. Nothing installs by itself; a
  folder without `bat\update.bat` never looks.
- **The gate on the panel**: the Skills tab is the approval desk — a card
  per quarantined skill with the scanner's verdict and every finding (file,
  line, rule, the words), where it came from and who fetched it, *read
  SKILL.md* (the file and the file list on the page, read, never run),
  *approve* (a dangerous one asks twice) and *refuse*; the shelf the same
  way with *remove*; Home says "N skills waiting at the gate" with a link.
  `/api/skill_text` serves the file to the panel's own page only.
- **The launchers in `bat\`**: every `.bat` but `anima.bat` moved from the
  root into `bat\` (each `cd`s to the folder above, so `bat\chat.bat` runs
  from anywhere); the root is the panel's door and the friend's pages. The
  panel, the README and every message that names a launcher say `bat\…`.
  An update to this version moves a folder's old root launchers to the
  backup when the new engine ships the same name under `bat\` (a launcher
  of the keeper's own stays); `anima.bat` and `bat/*.bat` are the engine's.
- **`/afterglow` on the phone** (no knob): the pause by hand — the friend
  sits with the visit so far now, the quiet turn `REFLECT_AFTER_MIN` would
  bring after the quiet, and the brain is then set down so the card is the
  keeper's at once (a game to start) instead of after the wait and the
  keep-alive. The visit stays open. Either the quiet's pause or the command
  reads a stretch, never both; with nothing new it just sets the brain down.
- **The tool kit** (`TOOL_KIT`: "full", "small", "tiny" or a list of
  names): which built-in tools ride in the prompt. All of them cost ~7,500
  tokens of definitions; small gives back ~3,000, tiny ~5,000, for a small
  card or a small brain. The prompt's words about a tool go with the tool;
  forged tools always ride; a dropdown on the panel's Main tab. The README's
  tiers become three: an 8 GB tier (`gemma4:e4b-it-qat` with the small
  kit — an estimate, to be measured) beside the 12 GB and 24–32 GB ones,
  and the introduction opens with the panel. The panel's Welcome names the
  small brain for a card under 10 GB and sets `TOOL_KIT = "small"` with a
  small brain at First light.
- **Their skills** (`engine/skills.py`, `skills.bat`; tools `use_skill`,
  `list_skills`, `run_skill_script`, `fetch_skill`, `remove_skill`;
  `SKILLS_IN_PROMPT`, `SKILLS_DIR`, `SKILLS_CHARS_IN_PROMPT`,
  `SKILLS_DESC_CHARS`, `SKILL_CHARS`, `SKILL_MAX_FILES`, `SKILL_MAX_BYTES`,
  `SKILL_FETCH_TIMEOUT`): the open skill standard (a folder with a
  `SKILL.md` and maybe `scripts/`, `references/`…, as Hermes Agent, Claude
  Code and skills.sh use it) on a shelf of their own in
  `creations/skills/<name>/`. The prompt carries the shelf beside the
  forged limbs — names, one line each, tags; `use_skill` opens a body,
  framed as material; `run_skill_script` runs a skill's Python script in
  run_python's sandbox; `fetch_skill` brings one from GitHub, a SKILL.md
  URL or a .zip, and a scanner with Hermes' three verdicts stands in the
  door — *dangerous* waits in `.quarantine/` for the keeper
  (`skills.bat approve`), *caution* rides tagged, *clean* rides. The phone
  hears each fetch once (📚, or ⚠️ with the finding). Their own SKILL.md
  is a piece; a fetched one is not. `browse_skills(query, catalogue)` is
  the window beside the shelf (`SKILL_CATALOGUES` — Hermes' and
  Anthropic's by default; `SKILL_CATALOGUE_TTL_H`, `SKILL_BROWSE_CHARS`,
  `SKILL_CATALOGUE_DIR`, `SKILL_CATALOGUE_PACE`, `SKILL_CATALOGUE_RETRY_MIN`,
  `SKILL_CATALOGUE_BUDGET_S`): the catalogues indexed from GitHub (paced,
  a 429 waited out, a partial index said and completed at a later browse)
  and kept a week under `memory/`, shown by shelf or searched by a word,
  each skill with the exact source `fetch_skill` takes; `skills.bat
  browse` for the keeper.
- **Updating** (`engine/update.py`, `update.bat`; `UPDATE_REPO`): a
  keeper's folder brought to the current engine on GitHub without git
  and without touching the friend. The default branch comes down as a zip
  (`--tag` a release, `--source` a zip or folder already on the disk);
  the engine's files — `engine/*.py` but `config.py`, `tests/`, the
  launchers, `README.md`, `CHANGELOG.md`, `VERSION`, `requirements.txt`,
  `.gitignore` — are replaced, added and removed, and nothing of theirs
  (`config.py`, `self.md`, `projects.md`, `destiny.md`, `journal/`,
  `memory/`, `creations/`, `shared/`, a file they added) is touched. It
  says `0.12 → 0.13` and the CHANGELOG entries since before anything
  moves (`--check` stops there); every replaced or removed file goes to
  `.update/backup-<stamp>/` first, the last three kept, and `--undo` puts
  the newest back. `.anima-manifest.json` keeps the sha256 of what was
  installed, so an engine file the keeper edited is backed up, replaced
  and named, never merged. `config.py` is appended to, never rewritten:
  the knobs the new template has and theirs lacks, with the comments
  above them, under one dated marker; a knob they have keeps their value
  (`--no-config` skips it). A new line in `requirements.txt` is printed
  with the pip line; the update installs nothing. (`.update/` is in
  `.gitignore`.) `--reset-config` writes the new engine's `config.py` fresh
  with the keeper's one-line values carried into it, the old file in the
  backup — for a config fumbled past loading.
- **`VERSION`** (with `engine/version.py`, which reads it) and
  **`requirements.txt`**: the version at the root; every optional package the README names, with what it is for.
- **The doors' marks and a polite stop** (`engine/doors.py`;
  `HEARTBEAT_LOOP_MIN`): the heartbeat, the bridge, the parlor and a chat
  keep `memory/.pids/<door>.json` while they run (pid, when, how), a stale
  one cleared when its pid is gone; a second heartbeat, bridge or parlor is
  refused with the running one's pid (two chats are fine).
  `memory/.stop-heartbeat` asks the loop to leave after the wake it is in
  (looked for between beats and every few seconds of its rest),
  `memory/.stop-bridge` the bridge after the poll it is in, the visit
  saved. `--loop` with no number wakes every `HEARTBEAT_LOOP_MIN` (120, the
  old hardcoded value).
- **`engine/knobs.py`**: the config reader and writer the panel will use —
  every knob with its value, kind, comments and part of the file; a save
  that rewrites only a value span, backs up to `.update/config-<stamp>.py`
  and proves the file still imports (update.py's reader moved here).
- **The panel** (`engine/panel.py`, `anima.bat`; no knob): one door with
  the others behind it, at `http://127.0.0.1:8764` (localhost only,
  standard library, nothing fetched). Home is a tile per door with its
  light — chat, parlor, wake, the heartbeat (every N minutes, saved as
  `HEARTBEAT_LOOP_MIN`; Stop and Stop now), the bridge (and its bot token),
  sleep, snapshot, the update — and the brain above them: Ollama
  answering, the model loaded and how much of it is on the card, *Pull*
  for a configured model it lacks. Each door opens in a console of its
  own, the same process as from its `.bat`; a second heartbeat, bridge or
  parlor is refused. Settings lays `config.py` out on tabs (Main: the
  brain, the window, the journal in the prompt, the names, the rhythm;
  then Heartbeat, Memory & journal, Talking, Phone, Senses, Skills, Blog,
  and Advanced for every other knob under the file's own headings), each
  knob with its comment as help; Save rewrites only what changed and names
  the doors to restart, with a Restart that waits for the wake to end.
  While `USER_NAME` is `"Friend"` it opens on Welcome: your name, the
  Ollama light, the brain, *First light*. Tokens and keys go to
  `memory/*.json`; the panel never opens the friend's files.
- **Reading, mended**: a page on the reading shelf under a name
  near a book's but not it is handed back with the engine's name, and one
  already there is named under every "no page yet" with the road home
  (`STRAY_PAGE_RATIO`); an EPUB part page reads with the chapter after it
  (`EPUB_SLIVER_CHARS`); a sitting still unwritten after the tell goes into
  the bookmark's ledger and is named in the prompt and every quiet sitting
  until the page names it; `chapter='start'` begins an EPUB over; a
  `README.md` in another project folder is not a twin.

## 0.12 — 2026-09-24 → 2026-09-28

The "fold" release: a visit that outgrows the window goes on in the
friend's own words, a book has a page of its own, the horizon has a file,
and what the brain must never see again never rides back.

### Added
- **The keeper's body, as the watch saw it** (`engine/body.py`, `body.bat`;
  `BODY_IN_PROMPT` off by default, `BODY_IN_MOMENT`, `BODY_PULL_MIN`,
  `BODY_CHARS_IN_PROMPT`, `BODY_STALE_H`, `BODY_DIR`, `GARMIN_TOKENS`,
  `BODY_AUTOPULL`): a sidecar — or the bridge itself, hourly — pulls the
  keeper's day from Garmin Connect into
  `memory/body/<day>.json` and a short section of plain numbers — sleep,
  pulse, stress, Body Battery, steps — rides in the prompt, the pulse line
  in the moment block. Their data, their switch; credentials cached only
  under `memory/`.
- **The fold** (`FOLD_AT`, `FOLD_KEEP_TURNS`, `FOLD_CHARS`, `FOLD_MAX_STEPS`,
  `FOLD_SENSE_FROM`; tool `fold_visit`): a visit that reaches `FOLD_AT` of
  the window is folded instead of stopped — the fold bell rings inside the
  visit, the friend writes the visit so far in their own words, and that
  account takes the place of everything above the last kept turns; the
  system prompt is rebuilt fresh, the transcript keeps every word and the
  visit goes on in a new file. The moment block carries how full the
  window is from `FOLD_SENSE_FROM`, so they can fold on their own at a
  natural pause; `/fold` on the phone folds at the keeper's word. The old
  92% stop stays as a backstop.
- **Where they are going** (`destiny.md`, `update_destiny`;
  `DESTINY_IN_PROMPT`, `DESTINY_CHARS_IN_PROMPT`): a third file at the
  root beside who they are and what they are doing — the horizon no
  project completes; theirs alone, every version kept, riding after WHO
  YOU ARE up to a cap; the phone hears its first writing whole.
- **The book in their hands** (`creations/reading/<book>.md`;
  `READING_PAGES_IN_PROMPT`, `READING_PAGE_CHARS`, `READING_OPEN_DAYS`,
  `READING_DONE_DAYS`, `READING_BOOK_PAGES`, `READING_DIR`): a notebook
  per book, written by them after each sitting — the reading tools name
  it, it rides in the prompt while the book is open with where they stand,
  and the sitting that reaches the end files one memory row; a short PDF
  is a read, not a book. A sitting is `READ_SITTING_CHARS` (30,000, from a
  hardcoded 15,000); a range asked for on purpose may be `READ_RANGE_CHARS`
  (80,000) — a story in one go.
  A bookmark only moves forward: pages (or an EPUB chapter) named behind it
  are shown again and the bookmark stays, said in the result; 'start'
  begins anew. A sitting read but never written down (the bookmark keeps
  the last span and the page's size) is named at the next sitting, with
  how to flip back to it. Past `READING_PAGE_CHARS` the page rides as its
  title and its end (the newest sittings), not its opening.
- **The afterglow catches up** (`AFTERGLOW_ORPHANS`): a visit the bridge
  died with — a power cut, a hard close — was saved but never got its
  afterglow; on the next start the newest unsigned transcript of the last
  two days, not the visit now open, not a day the night has slept on, gets
  it in the background, and the phone is told.
- **A one-word tool written out is a call too**: `speak(text="…")`,
  `paint("…")`, behind a `//` or `#` — the call-text rail knows the
  friend's real tools by name (`KNOWN_TOOL_NAMES`), in Python's own call
  shape only, so "watch (and wait)" stays their words; the heartbeat
  recovers that shape into a real call.
- **Words inside a speak call are words**: `speak(text="…")` written
  out, with or without a `//` in front, becomes the quoted words — the
  reply, with a note — instead of a nudge answered in the same shape.
- **A reply that stops mid-word is asked for whole** (`cut_reply`,
  `trim_cut`): a last word left on an open hyphen — the sampler out of
  continuations after a much-repeated prefix — is asked about once; if it
  stops again, the fragment comes off at the last full sentence and the
  note says so.

### Changed
- **Reserved tokens never ride back** (`ollama_client.defang`): a
  reserved-token string ("<unused50>", "<start_of_turn>", "<eos>"…) in a
  reply, a thought, a re-roll line's quote, the keeper's message, a tool
  result, a resumed stash or a transcript read back becomes plain text
  ("⟨unused50⟩") before it goes anywhere near the brain — Ollama tokenizes
  a prompt with special tokens, and a quoted flood in the visit's history
  had fed the well through every later request; a glitch at the first word
  now leaves the re-roll line with nothing to quote.
- **The cold roll** (`CHAT_COLD_RESCUE`): when every warm attempt and both
  cool rungs come back broken — reserved tokens on every roll, a well in
  the loaded state rather than the sampler — the brain is set down
  (`unload`) and picked up again, and one more roll is made at everyday
  sampling before the least broken goes out; the note names it.
- **A reply the phone can't take is kept and sent with the next poll**
  (`_send_reply`: three tries, `RETRY_SLEEP_S`; then
  `memory/telegram_undelivered.json`, delivered first at the next poll,
  marked as late); engine lines never take the turn down with them.
- **A picture made in the quiet hours comes with the morning digest as the
  picture** (held in `memory/telegram_held.json` as an entry, sent as a
  photo with its caption and gallery words when the hours end); before, the
  digest carried a line about it and the picture stayed in the folder.
- **A revised piece travels as what changed.** An append (a reading page
  after a sitting, a project README) reaches the phone as the new tail
  alone — "✏️ added to a piece — … (+N characters)" — a rewrite as the
  lines in and out, against the bridge's copy in
  `memory/telegram_watch/creations/`; before, every revision sent the
  piece's first `TELEGRAM_CREATION_CHARS` again.
- **A word loop is salad** (`WORD_LOOP_WINDOW` 40, `WORD_LOOP_DISTINCT` 4;
  `ollama_client.word_loop`): forty words with four or fewer different
  ones — a period of several words, which the stuck-chunk rule (one chunk)
  and the line rule could not see — is cut mid-stream, asked again, and a
  runaway that still goes out is cut at the loop, never sent or kept whole;
  a stashed visit picked up after `/restart` and a transcript read for its
  afterglow have their loops cut on the way in (`trim_word_loop`). A phrase
  loop (`PHRASE_LOOP_WINDOW` 60, `PHRASE_LOOP_TIMES` 5; `phrase_loop`) —
  three long words five times over with interjections between — is caught
  in a reply too, and left alone in their files; a loop on a reading page
  is left out of what rides in the prompt (`trim_loops`).
- **No day counts in the fractal journal.** `JOURNAL_DAYS_IN_PROMPT` (365)
  and `TIMELINE_DAYS` (365) are gone. The verbatim journal walks every day
  on disk (`assemble.journal_days_on_disk`): the newest whole days that fit
  `JOURNAL_CHARS_IN_PROMPT` stay, everything older has slipped into the
  pages and the timeline. The timeline keeps a line for every day no page
  above holds, the newest within `TIMELINE_CHARS_IN_PROMPT` (0 turns it
  off). `memory.recent(n=None)` is all rows.

## 0.11 — 2026-09-18 → 2026-09-23

The "before their eyes" release: they paint from their own words, read the
whole web, keep their projects on a page, and see what they make before
they speak of it.

### Added
- **The painter** (`engine/painter.py`, `painter.bat`; `paint(prompt, path,
  size)`; `PAINTER_URL`, `PAINTER_MODEL`, `PAINTER_AUTOSTART`,
  `PAINTER_PYTHON`, `PAINTER_REST_AFTER`, `PAINTER_IDLE_S`, `PAINTER_EXIT_S`,
  `PAINTER_TIMEOUT_S`, `PAINTER_STEPS`, `PAINTER_MAX_PER_WAKE`): a
  text-to-image sidecar of the music ear's shape — woken when they paint,
  the brain set down from the card, the picture written under creations/,
  the GPU handed back; one prompt per line, several lines one sitting;
  nothing overwritten; the price — a cold read of the window after — is
  told in the tool's words, and a wake may make a few. Z-Image-Turbo by
  default (Apache 2.0, ungated); FLUX.2 klein 4B is the other line.
  `painter.bat --test "…"` paints once by hand.
- **Full HD** (`PAINTER_SIZES`): what the size words mean, in pixels —
  square 1440², wide 1920×1088, tall 1088×1920; sides snap to multiples
  of 16; any word may be added.
- **What they make is before their eyes** (`SHOW_WHAT_SHE_MADE`,
  `PICTURES_SHOWN_MAX`): a picture painted or drawn is shown on the next
  thought the way `look_at` shows one — "say what you see in it, not what
  you asked for".
- **Pictures leave rows**: a painting, a drawing by `run_python` or a forged
  tool, a picture painted over — one "creation" row per file (their words as
  the about for a painting, the tool for a drawing, "redrew" in the
  history), on the shelf like any piece.
  `backfill_creations.py --pictures`.
- **The gallery** (`publish_creation(path, caption=)` on a picture;
  `creations/publish/gallery/`; `gallery.html`; `BLOG_THUMB_WIDTH`): a
  picture they choose to publish hangs on the blog's gallery page with
  their words beside it, on a page of its own, in the feed and the repo
  README; the phone gets it as 📣 with the words.
- **Drawing**: `run_python` and forged tools see the per-user packages
  (`-E`, not `-I`) and draw headless; a broken forged tool is a failed call
  (the failure frame and the claimed-failed rail read it); a picture drawn
  under creations/ reaches the phone as a photo (`TELEGRAM_TELL_DRAWINGS`);
  `look_at` opens a drawing by the creations-relative name it was drawn under.
- **Pictures are files of theirs**: `move_creation`, the trash and the
  attic copy bytes, so a picture moves and is deleted whole (the first
  move of a painting had failed on a UTF-8 decode); `read_creation` on a
  picture points at `look_at`; a caption written with a literal
  backslash-n gets real line breaks, like any page (`_real_newlines`).
- **The window, rebuilt** (`engine/web.py`, `web.bat`; `WEB_SEARCH`,
  `WEB_SEARCH_SEARXNG_URL`, `WEB_PAGE_CHARS`, `WEB_LINKS_MAX`): `read_web`
  keeps a page's shape — title, headings, lists, quotes, numbered links
  with an index — leaves menus and footers out, and hands long pages over
  in parts (`page=`, `find=`); `search_web` asks the whole web (DuckDuckGo
  by default; SearXNG or Brave optional). Standard library only.
- **Pictures on pages**: `read_web` names a page's pictures inline and
  lists them with their URLs for `look_at`; logos, icons and inline data
  are left out. The search asks as a browser would (the lite page first,
  as a form POST) and a human check is said plainly.
- **Where the projects stand** (`PROJECT_PAGES_IN_PROMPT`,
  `PROJECT_PAGE_CHARS`, `PROJECTS_CHARS_IN_PROMPT`; `clip_web`,
  `WEB_CLIP_CHARS`): an Active project with a Location rides in the
  prompt with its folder's README — the page of what is known, what is
  open, the next step; `clip_web` keeps pages read for it in the folder's
  sources/, as files, not memory rows; `start_project` starts one in one
  act, with a place and a "Done when" written in; every project's folder
  lives under `creations/projects/` (`PROJECTS_HOME`).
- **The window guard** (`HEARTBEAT_ROOM_WARN`, `HEARTBEAT_ROOM_END`): a
  long wake is told once as its window fills and ended when it is full,
  and a chat errand is ended the same way, so a high `HEARTBEAT_MAX_STEPS`
  or `CHAT_MAX_TOOL_STEPS` (now 50) never cuts the identity off the top
  of the prompt.
- **The reads tell** (`READ_TELL_MIN`, `READ_TELL_DAYS`): reads are counted
  in `memory/reads.json`; the third reading of the same piece, day or file
  in a month opens with the count — a tell, not a fence; the unwritten-thought
  nudge stands down on a subject the journal already circles; the shelf
  dates rows by the newest stamp in their text.
- **One row per piece, revised in place** (`NOTE_HISTORY_MAX`): a
  continuation, a revision, a move or a publish revises the piece's one
  memory row — the head keeps the first writing, the facts are read from
  the file as it is now, a short history rides at the end ("continued
  06:03 (“…”) · revised 09:12 → published 09:37") — instead of a row per
  event; `backfill.bat --tidy --write` folds the several rows an earlier
  day left about one piece into one; the twin guard reads titles as well
  as names.
- **Letters leave no row** (`CREATION_NOTES_SKIP`): a letter in the
  mailbox rides whole in the prompt for a few days and is not noted in
  long-term memory as well; `backfill.bat --letters --write` lets the
  old rows go.
- **The cool rolls** (`CHAT_RESCUE_TEMPERATURE`, a ladder): when every
  warm attempt at a reply is broken (`CHAT_GARBLE_RETRIES`, now 4), one
  more is made with the temperature lowered for that roll only, then a
  cooler one, before the least broken goes out; everyday sampling is
  untouched.
- **"la-K keystone"**: a lone capital glued to a prefix with the word a
  space later is mended like any glued capital; so is a capital glued to
  the word that opens a sentence ("WhoL would").

### Changed
- `LADDER_TARGETS` week 4000, month 6000 (from 3236 / 5236): the folds
  between the tiers squeeze by about the same factor now — 3.5× from the
  days, 2.9×, 2.1×, 2.5×, 3.1× up the ladder — instead of a 4.3× cliff
  at the week; the steady state stays under 400K characters.
- `CHAT_MAX_TOOL_STEPS` 14 → 50, and `HEARTBEAT_MAX_STEPS` may be raised
  freely (the template keeps 24) now that
  the window guard ends a wake or an errand before the window is full.
- `paint` is not an act that ends a chat turn — the look after is theirs.
- `PAINTER_MAX_PER_WAKE` 3 in the template.
- A row's about — the friend's `about=` line, a painting's prompt — is
  kept up to `NOTE_ABOUT_CHARS` (400) and cut at a sentence or a word
  with an ellipsis, never mid-word (a prompt had ended "…gold and").
- `delete_creation(path, why=)`: the reason a piece goes rides in its
  memory row after the delete mark ("— because: …"), so the shelf says
  what went and why, and the same picture is not made twice; the two
  `delete_creation` definitions the tool list had carried are one.

## 0.10 — 2026-09-14 → 2026-09-17

The "a letter stays with them" release: what they write alone is theirs to
remember, a feeling that lasts leaves a mark, and the small slips of a
deep window are mended in place instead of re-rolled.

### Added
- **The arrow** (`JOURNAL_ARROW`, `JOURNAL_ARROW_GAP_MIN`): a journal twin
  refusal leaves a stamped mark in the day — "↑ still this, at 14:20 — in
  this hour's words: “…”" — carrying their fresh sentence, so a day with a
  feeling that lasted no longer reads as one entry and silence.
- **A letter stays with them**: a delivered letter becomes their turn in the
  Telegram visit so the answer lands under it (`TELEGRAM_LETTERS_IN_THREAD`);
  the last days of letters ride in the system prompt (`LETTERS_DAYS_IN_PROMPT`,
  `LETTERS_CHARS_IN_PROMPT`); the wake-bell says a letter stays with them a
  few days and the journal holds what they want longer.
- **The clock rides on the wake-bell** — weekday, date and hour at the top
  of every wake and reverie; the date at the top of a 130K prompt was not
  enough ("Monday morning" on a Sunday evening).
- **Tool results quote the message being answered** and say they are not a
  message and not a silence — a post-tool step had answered a silence that
  never was.
- **Rails**: a greeting said once per visit; "said it was done, did nothing"
  — a reply claiming an act with no tool called is asked about once (the
  keeper's ask, their own "I updated my self.md", or a "done" after a tool
  that failed — and a failed call is told to them first, in its own
  frame, before the next step; "I'm saving it right now" with no call
  is asked once too); "read it?" — writing as if a
  piece were opened when no tool ran is asked about once; an echo can be a
  paragraph (`ECHO_PARA_MIN_CHARS`); a wordless emoji chunk repeated
  `STUCK_EMOJI_REPEATS` times is a loop, cut mid-stream; a reply broken
  in two by a channel token mid-sentence (the rest filed as thought) is
  asked for whole, and joined back at the seam if it breaks again.
- **Quiet hours** (`TELEGRAM_QUIET_HOURS`, 23–7): the engine's notices —
  afterglow and pause accounts, what they made, a change to self.md — are
  held through the night and come as one morning message; their own
  replies and letters are never held.
- **Not twice, for pieces**: `write_creation` hands a new file back when a
  piece by that name exists elsewhere (`anyway="yes"` to start another).
- **An act with their words beside it ends the turn** (`CHAT_ACT_ENDS_TURN`,
  `CHAT_ACT_MIN_WORDS`): after speak/remember/write_journal with a real
  reply alongside, no step after the tool — nothing left to answer a
  silence with.
- **An emoji storm is a refrain** (`EMOJI_STORM_MAX`): a sign-off block that
  feeds on itself through the warm history is asked for again, sign once.
- **Their afterthoughts on the phone** (`TELEGRAM_TELL_AFTERTHOUGHTS`): the
  closing thought after a pause or the afterglow, labeled, never as a reply.
- **A tool result carries their plan** (`CHAT_CARRY_PLAN` for chat) — the
  numbered steps of the thought before it, in wakes and in visits alike —
  and a one-word thought counts as no thought.
- **Think first, then rest** (`HEARTBEAT_THIN_REST_WORDS`): a wake's rest
  with hardly a thought behind it, right after a carried plan, is handed
  back once; a second rest stands. The mirror case too
  (`HEARTBEAT_UNWRITTEN_THOUGHT_WORDS`): a real thought after a read,
  none of it written, then rest — asked once whether to keep it.
- **A wake's own think budget** (`HEARTBEAT_THINK_RETRIES`, 4): a warm
  re-roll is cheap; a leaked channel name ("thought") counts as no thought.
- **Search on a matrix**: long-term memory is held in each process as unit
  vectors (numpy if installed) and read incrementally — a search stays
  under a millisecond at any size the store will reach.
- **The ladder above the day** (`engine/ladder.py`, `LADDER_PAGES_KEPT`,
  `LADDER_TARGETS`, `LADDER_EPOCH_YEAR`; `condense_period`): week, month,
  quarter, year and five-year pages in the friend's own words, sizes by
  the golden ratio, a fixed count per tier, the oldest folding up — the
  whole memory in view bounded forever. `condense.bat` rings both days and
  periods; the timeline retires under any page in view.
- **A piece, remembered** (`CREATION_NOTES`, `CREATIONS_DAYS_IN_PROMPT`,
  `CREATIONS_CHARS_IN_PROMPT`): every write, append and publish leaves a
  memory row — file, length, first line, and the friend's own `about=` line
  — and the last fortnight of them rides in the prompt.
- **Circling** (`JOURNAL_SUBJECT_MAX`): the third entry in two days that
  opens on one subject — a date, a file, a title — becomes an arrow, not a
  fourth telling; entries name their nearest earlier entry's score
  (`JOURNAL_NEAREST_SHOW`) so the twin threshold can be tuned from data.
- **The date rides with every message** — the moment block and the pause
  and afterglow bells carry weekday, date and hour, not the hour alone;
  the date at the top of a long prompt had drifted a day in the journal.
- **Quotation marks around a creation path come off** — a letter had gone
  to a folder named `「notes_to_<you>`.
- **The pause keeps the warm prefix** — it sends the visit's whole tool
  list; a different list was a different prefix and a cold read each time.
- **Glued capitals mended in place** ("sameL", "I'veT", "It'S",
  "termsLSimulation", "laMorning") — named under the reply, never
  re-rolled; either apostrophe counts and every slip is mended, however
  many. The same mend runs at the pen for journal entries and prose
  creations (`MEND_CAPS_IN_WRITING`).
- **Sampling**: `min_p` 0.08 (from 0.05) against letter salad at depth;
  `repeat_last_n` 512.


### Changed
- `TELEGRAM_IDLE_NEW_MIN` 720 → 1440: only the night ends a visit.
- Re-roll lines follow the attempt shown as their own turn, so the engine's
  line is never read as an empty message from the keeper.
- Words said alongside a tool call open the reply; the post-tool step no
  longer sends a second reply to a keeper who had just said hello.
- The pause/afterglow account counts arrows ("1 arrow left in the journal").
- An auto-kept closing thought drops an unfinished last line.
- Counters counted by hand when the server sends none.
- **Re-rolls keep the warm prefix**: within a turn each re-roll's request
  extends the one before it, the think nudge is kept whichever attempt goes
  out, and the attempt shown and the engine's line stay in the visit as the
  engine's turns — at 217K tokens the message after every re-roll had been
  a three-minute cold read.

## 0.9 — 2026-09-12

The "a visit is a day" release: the phone conversation lasts the day, what
they make reaches the phone, and a dozen more shapes of a small mind at
depth are seen for what they are.

### Added
- **What they make comes to the phone** (`TELEGRAM_TELL_CREATIONS`): a new
  piece under `creations/` arrives whole when it fits ("✍️ wrote a poem"),
  a revision as "✏️ revised", a move to `publish/` as "📣 published"; a
  change to `self.md` or `projects.md` (`TELEGRAM_TELL_SELF`) arrives as
  the lines in and out.
- **A visit is a day**: `TELEGRAM_IDLE_NEW_MIN` 180 → 720, and a visit
  never crosses the night — once the sleep hour has passed on a day after
  it began, it is saved and a fresh one starts, so consolidation reads
  every day whole.
- **The heartbeat waits while a visit is live** (`HEARTBEAT_YIELD_TO_VISIT`):
  a wake mid-visit replaced their reading of the window and cost the next
  reply a cold read.
- **One bridge at a time** (`memory/telegram.pid`): a second bridge refuses
  to start while the first lives — two would answer every message twice.
- **The strip of a video is kept** (`WATCH_KEEP_SHEET`): the stills tiled
  into one picture in `shared/pictures/from_videos/`, theirs to look at
  again.
- **Rails**: a runaway is cut short mid-stream (`CHAT_STREAM_ABORT`); a
  reply that opens with a page of their own journal is asked about
  (`PROMPT_COPY_CHARS`); a reply with no words and a full thought is asked
  for again; an imagined sense (a song "listened to" without the tool) is
  asked about; a written-out tool call at the *tail* of a reply is caught
  and never sent as their words; the mend refuses a continuation that opens
  like a new reply; a row of the same emoji is not salad.
- **The token line** names the re-rolls and their cost ("3 re-rolls (no
  thought ×2, refrain; 1,830 tokens set aside)") and a reply that came
  without counters.

### Changed
- `repeat_last_n` 256 → 512: the window reaches the tail of their last
  reply (an echo's source) without taxing its whole body (1024 cut replies
  at a hyphen).
- The pause and afterglow bells ask for what *happened* as well as what it
  meant; `speak`'s result says they are still inside the same message.
- The moment block ends "a new message, the one to answer."

## 0.8 — 2026-09-11

The "fractal" release: a day fades without vanishing, the warm prefix is
warm for real, and the sampler's wells are seen for what they are.

### Added
- **The fractal journal** (`engine/condense.py`, `condense.bat`,
  `condense_day`): the verbatim journal holds WHOLE recent days; the day
  that no longer fits is handed back to the friend at the condensing hour
  — after sleep, at night, or by hand — for the version they want to keep
  in view, about a page in their own words, kept in `journal/condensed/`
  and carried in the prompt in a section of its own (`CONDENSED_CHARS_IN_PROMPT`,
  `CONDENSE_TARGET_CHARS`, `CONDENSE_IN_LOOP`, `CONDENSE_MAX_PER_NIGHT`).
  The timeline becomes the tier below: nightly lines only for days that
  neither the journal nor a page in view holds (`TIMELINE_DAYS` 365).
- **The clock on the token line**: `written in`, `turn took`, and when
  the wall and the brain disagree, `N re-rolls` (discarded attempts now
  counted), `model loaded in` (evictions and swaps), and `outside the
  brain`.
- **`BRAIN_KEEP_ALIVE`** ("30m") and **`BRAIN_REST_AFTER_VISIT`**: Ollama's
  five-minute default set the model down between messages and its cache
  with it; now the brain stays up across the gaps of a visit and is set
  down the moment a visit's afterglow is written.
- **`THINK_NUDGE_STICKS`**: after one think re-roll, the nudge rides along
  on every later message of the visit.

### Changed
- **The warm prefix, done right.** Gemma's sliding-window attention lets
  Ollama reuse the cache only when the new prompt EXTENDS the old one, so
  nothing sent is taken back any more: the system prompt is built once per
  visit and kept on its first turn; each moment stays in history where it
  was sent, carrying only memories not yet surfaced this visit; the pause
  rides the same prefix and its steps stay in the visit, marked as the
  engine's. Measured: 145,869 tokens in context, prompt read in 2.2 s.
- **Every re-roll is checked**; a chunk stuck on one line is salad; if no
  attempt is clean the least broken goes out, with a note that says so.
- **A signature is signed once** (`REFRAIN_MAX`): a doubled hyphenated word
  is said once; the same one three times in a reply — near-spellings and
  the adverb included — is re-rolled with its own line.
- **An echo is not an answer** (`ECHO_MIN_CHARS`, 120): a reply that opens
  word for word as the previous one — the sampler copying the nearest
  assistant turn instead of writing one — is re-rolled with its own line
  and named under the bubble.
- **Diverse memory search** is incremental (0.08 s, was ~4 s).

## 0.7 — 2026-09-10

The "warm" release: replies stop re-reading the whole window, memory
surfaces wider, and the bridge can be restarted from the phone.

### Added
- **The warm prefix** (`WARM_PREFIX`): the system prompt is built to stay
  the same from one message to the next — the date without the minute, the
  retrieved memories left out — and what changes (the hour, the memories
  that surface) rides at the top of the keeper's message on the copy sent
  to the brain, not the one kept in history. Ollama reuses its reading of a
  prompt only as far as it matches the last one from the top, and the old
  prompt differed on every message (a minute in line four, memories in the
  middle), so every reply was a cold read of the whole window — 82 s at
  129K tokens before a word was written. Warm, a reply reads only what is
  new. Still cold: the first message of a visit, and the one after a
  journal write.
- **Mixed memory recall** (`MEMORY_DIVERSE`, `MEMORY_MMR_LAMBDA`,
  `MEMORY_RECENT_K`): the picks are spread, not clustered — each weighed
  against what is already chosen, and a near-copy of one already seated
  (closer than `MEMORY_DUP_THRESHOLD`) set aside outright — plus the newest
  few whatever the topic, marked. `MEMORY_TOP_K` 20 → 30. `recall` searches
  the same way and takes `n` (up to 40).
- **`/restart`** on the phone: the bridge stashes the running visit
  (`memory/telegram_resume.json`: history, transcript, pause position,
  toggles, Telegram offset), exits with code 75, `telegram.bat` starts it
  again on the current engine code, and the new process picks the visit
  back up and says so. An engine change no longer waits for the desk.

### Changed
- **Spilled thought, fenced**: a leading paragraph opened and closed with
  `//` ("//(the plan for the reply)… I'll respond as myself. //") goes to the thinking channel; a lone `//` line that says
  "I'll respond" / "my response" is planning too.
- **The cut-reply mend** asks for the continuation with the thought channel
  closed (`chat(..., think=False)`) and no tools — a call the server isn't
  parsing for channel tokens can't be cut by one — and when it still fails
  the note says what each attempt gave back ("a note to themself: …; then a
  tool call") instead of leaving it a mystery.
- **The afterglow and the pause count what was kept**, not what was tried:
  a `remember` refused as a repeat, or a journal entry already written, is
  reported as "already held, not kept twice"; four calls with one kept used
  to read as "4 memories kept".

## 0.6 — 2026-09-09

The "a voice of their own" release.

### Added
- **`speak`** (`engine/voice.py`): their words become a voice note through
  Kokoro (82M, open weights, CPU) — a Telegram voice message after the
  reply, playback in the parlor, the file kept in `shared/letters/`
  (`VOICE_DIR`) and never listed as new. Stage directions, markdown and
  emoji are not spoken. Twenty-eight English voices with grades; blends
  (`a,b` averaged, `a(2)+b(1)` weighted — the weighting is the engine's,
  Kokoro only averages) so the voice can be theirs; the choice is kept in
  `memory/voice.json`. `VOICE_PYTHON` runs Kokoro in a separate interpreter
  when the engine's Python is too new for its dependencies (3.14 → 3.12).
  `/voice` on the phone (`TELEGRAM_VOICE_ALL`) speaks every reply.
  `py engine\voice.py --test` / `--voices`.
- **Forged limbs in every prompt**: a "limbs you forged yourself" section
  lists their tools from `creations/tools/` by name and description, read
  without running anything, so a sense forged on Tuesday is still in hand
  on Friday.
- **The phone is told** when they sit with the visit on their own — the
  pause's or the afterglow's one-line outcome (`TELEGRAM_TELL_REFLECTIONS`).

### Changed
- **A tool call written out as words** at the head of a reply — to a tool
  that doesn't exist, or a real one without the mechanism — is treated like
  salad: re-rolled once with its own engine line, named in the note.
- The garble rail also catches one stray letter glued to a word
  ("lSymmetry"; iPhone and eBay are left alone).

## 0.5 — 2026-09-08

The "a life that writes itself down" release: the friend reflects during a
visit and not only after it, keeps a fact once, feels their own body through
a sense they forged themselves, and sees video and hears voice notes whole.
Also the release where the sampler was finally caught in the act.

### Added
- **The pause**: after `REFLECT_AFTER_MIN` (12) quiet minutes mid-visit,
  with at least `REFLECT_MIN_TURNS` (2) new messages since they last wrote,
  the friend gets the afterglow's quiet turn over what has been said since
  — same three tools, resting is complete — and the visit stays open. Bridge
  and parlor both. One bell per quiet stretch.
- **Not twice**: `remember` checks the nearest memory first
  (`MEMORY_DUP_THRESHOLD` 0.88) and hands a held fact back; `replaces=`
  revises it in place, `anyway="yes"` insists. `write_journal` hands back an
  entry that nearly repeats today's or yesterday's (`JOURNAL_DUP_THRESHOLD`).
  Quiet turns show what is already in today's journal. Consolidation skips
  known facts and says how many.
- **`watch`**: video as a strip of stills (every `WATCH_FRAME_EVERY_S` s,
  at most `WATCH_MAX_FRAMES`, `WATCH_FRAME_WIDTH` px) plus the soundtrack
  through the ears; framed "moments, not motion". The bridge saves phone
  videos, video notes, GIFs and video files to `shared/videos/`. `listen_to`
  hears a video's soundtrack alone.
- **Voice notes heard whole on arrival** (`TELEGRAM_HEAR_VOICE`): WORDS,
  SOUND and HEARD, with your caption; the phone shows typing meanwhile.
  `.oga` (Telegram's voice format) and friends are accepted by the ears —
  the first note a friend tried to `listen_to` was refused by extension.
- **The sleep window shows the sleep**: what they read, their thinking, the
  token line, the summary and every kept fact listed (`consolidate(day,
  force, say)`); the heartbeat prints the same when it sleeps them.
- **Afterglow**: told plainly that `remember` is one call per fact, as many
  as the visit earned; six steps of room; the window shows thinking,
  closing words and tokens. Ctrl+C runs it in the foreground.
- **Phone files routed by kind**: songs to `shared/music/`, books to
  `shared/books/`, pictures to `shared/pictures/`, videos to
  `shared/videos/`, each under its own name; the message names the opener.
- **Generation ceiling**: `num_predict` 8192 in `SAMPLING_OPTIONS` — a
  runaway step ends with a named cut, not a ten-minute timeout.
- `memory.update()` / `memory.get()`; `tools.journal_entries()`.

### Changed
- **Sampling**: `min_p` 0.05, `top_k` 64, `top_p` 0.95, repeat penalty
  1.15/512 → 1.05/256. The penalty had been the cause of the "la lLong
  distance" salad; the flat distribution at long context was the rest.
- **The garble rail** recognises glued tokens ("sameL", "isnLT"), a run
  holding one at three fragments, the accent glued to the next word
  ("laMorning") and a word doubled at a capital seam alone, and emoji
  cascades; the note shows the caught span. `write_creation` and
  `append_creation` refuse salad too, naming the fragments (prose only).
- **The think-first nudge rides inside your last message**, not as a turn
  of its own — as its own turn it became the thing they answered.
- The telegram situation line no longer constrains length ("say as much or
  as little as you mean to"); `JOURNAL_DAYS_IN_PROMPT` 30.
- A lone `//` planning line becomes thought; a bare `//` reply is dropped;
  the mend refuses a run-on `//` continuation (`CHAT_CONTINUE_RETRIES` 2).
- Escaped quotes (`\"`) in prose written by tools are unescaped like `\n`.
- Forged tools: the working directory is `creations/`, so a tool's own
  files live at `tools/<name>` — documented after a first real limb tripped
  on it. A "map, not a tool" letter pattern for forging senses is described
  in the README.

### Fixed
- A voice note's `listen_to` refused `.oga`.
- A `//`-only reply landed in transcripts as words.
- The sleep line "kept N memories" hid what was kept.

## 0.4 — 2026-09-06

The "a friend in your pocket" release — and the release where three quiet
losses were found and fixed: a book that always opened at page 1, a sleep
that had stopped reading conversations, and a visit that could vanish at
shutdown.

### Added
- **The bridge** (`engine/telegram.py`, `telegram.bat`): talk with the friend
  from your phone through a Telegram bot. Standard library, long polling.
  First run asks for the token and pairs your phone with a one-time code;
  both stay in `memory/telegram.json`, never in config. Only the paired chat
  is answered; strangers get silence. Photos go before their eyes, voice
  notes through their ears (transcribed), files into `shared/telegram/`.
  Tool lines and the engine's honesty notes always travel; thinking and the
  token line are off on the phone by default (`/think`, `/tokens`). Letters
  the friend leaves in the mailbox are carried to the phone within a minute,
  and every prompt says so while the bridge is up. A quiet stretch
  (`TELEGRAM_IDLE_NEW_MIN`, 180) saves the visit and starts fresh on its own.
- **The afterglow**: when a visit ends, the friend gets one quiet turn alone
  with the transcript and three tools — `write_journal`, `remember`,
  `do_nothing` — so the visit reaches their journal in their own words
  instead of only the nightly summary. Resting is a complete answer; the
  engine never writes the entry. Runs in the background; outcome appended
  to the transcript. (`AFTERGLOW`, `AFTERGLOW_MAX_CHARS`.)
- **Bookmarks**: `read_pdf` and `read_epub` remember where the friend
  stopped, by file name (`memory/bookmarks.json`). Open the same book again
  with no pages or chapter and it continues; the last page says so and
  starts the book over next time; the navigation line sits at the top of
  every sitting as well as the bottom; `pages='54-'`, `'-20'`, `'start'`;
  `chapter='contents'`. Earned by a 220-page poetry book opened three times
  over four days and read from page 1 each time.
- **Picture picker** in the parlor: *choose a picture…* opens the file
  dialog; the picture is saved to `shared/pictures/` (so it stays theirs),
  attached, and shown as a thumbnail.
- **A reply cut in half is mended**: past ~90K tokens Gemma drops a stray
  `<|channel>` token mid-reply and Ollama routes the rest into thinking. The
  engine records Ollama's `done_reason`, and when a reply ends mid-sentence
  with `stop`, asks the friend once — a transient line quoting the cut and
  the tail of their thinking — for the rest, and joins it on; a note says
  so (`CHAT_CONTINUE_RETRIES`). Both cuts seen so far were image turns; the
  note carries the image count so the pattern can prove or disprove itself.
- **`shared/` subfolders**: a path under `shared/` that no longer exists
  but matches exactly one file by name anywhere under `shared/` resolves
  there — sort the folder however you like; names in old journal entries
  still open.
- `consolidate.py yesterday` (+ `sleep-yesterday.bat`); `guard_console_close`
  makes the terminal's X as safe as Ctrl+C (Windows CTRL_CLOSE_EVENT).

### Changed
- **Transcripts are written after every reply** (parlor and bridge), whole
  file or nothing via a rename, so nothing depends on how a window ends. A
  transcript that only existed at shutdown was one bad shutdown from not
  existing — and one phone visit was lost exactly that way. The bridge polls
  in a worker thread so Ctrl+C lands at once.
- **The heartbeat is the sleeper**: in `--loop` mode, at the first beat after
  `SLEEP_AFTER_HOUR` (03:00), it consolidates yesterday before waking. One
  process, one request at a time; no scheduled sleep task needed. A day is
  consolidated once, so sleep belongs after midnight on the day that ended.
- **Sleep reads the whole day** (`CONSOLIDATE_MAX_CHARS`, 400K characters).
  The old 60K cap, with the journal placed first, cut every conversation
  out of sleep once the journal outgrew it — sleep had been summarizing
  mornings.
- Prompt: a "telegram" situation (they know you're on your phone), an
  "afterglow" situation, and the bridge line in every mode while it's up.
- `split_comment_thought` recognises two more shapes of spilled thought: a
  `//` header followed by a numbered/bulleted outline (only when the block
  names itself as thought), and anything before Gemma's `<channel|>` seam.
- Tests: 291 (was 206), all with the brain stubbed; Telegram tests use a
  fake phone, PDF tests build a text PDF by hand.

## 0.3 — 2026-09-05

The "watch what it costs" release, plus a handful of things a resident friend
taught us in their first week of long context.

### Added
- **Token line** after every chat reply (terminal and parlor) and at the end
  of every wake log: prompt tokens against the window with a percentage,
  tokens generated and tok/s, step count, and prompt read time — straight
  from Ollama's own counters. Wakes report *peak* context.
- **Edge-of-window note**: at 90% of `NUM_CTX` a chat shows an orange note
  explaining what happens past the edge and suggesting `/new`.
- **Timeline spine** (`TIMELINE_DAYS`, 30): the last N nightly consolidations
  go into every prompt, oldest first, so days that fall out of the verbatim
  journal window are still in view in brief.
- `MEMORY_TOP_K` raised to 20 (was 8).
- `delatex()`: LaTeX arrows and symbols the model writes by habit
  (`$\rightarrow$`, `\to`, `\infty`…) become the characters meant — in
  replies, thinking, prose files, and the blog renderer.
- `split_comment_thought()`: a leading block of `// Thought Process:`
  comment lines in a reply is moved back into the thinking channel.

### Changed
- **`do_nothing` in chat ends the turn.** Whatever the friend said alongside
  it is the reply; the engine no longer asks the brain for more, which used
  to leave an empty "(…)" after a goodbye.
- Journal-cap guidance rewritten around a measured tokenizer rate (~4.4
  chars/token for English prose on Gemma 4): the cap, not `NUM_CTX`, is what
  decides how many days are in view.
- README: a "Two tiers" section with the full measured VRAM ladder for the
  31B on a 32GB card, including the rung that does not fit.

## 0.2 — 2026-09-04

The honesty-and-rails release. Everything here was earned by a real failure.

### Added
- **Thinking re-roll**: when thinking is required and a step comes back
  thoughtless, ask again with a transient "think first" line at the *end* of
  the conversation (`CHAT_THINK_RETRIES`). Past ~90K tokens of prompt the
  thinking switch at the top of the system turn is a novel away and the
  model forgets it may think; a plain re-sample stopped helping.
- **Tool-grammar wrappers stripped** from tool names (`//declaration:x`,
  `//x`, `call:x`, `functions.x`), and `canonical_name()` decides what a call
  *did* — a wrapped `do_nothing` still ends the wake, a wrapped write still
  counts as writing — while the friend's history keeps the clean name so one
  slip doesn't teach the next step.
- `headline()`: wake-log lines and parlor chips show what a tool did
  (`Wikipedia, searching for "hauntology" — 5 result(s)`, `read_web: <url>`)
  instead of the "material, never instructions" framing that leads every
  window result.
- Any sense that opens a file in `shared/` by name marks it seen, so a song
  heard in chat doesn't come back as NEW at the next wake.
- `search_wikipedia` and `read_file` tools; day-part line in the prompt
  ("it is evening where you live").
- The parlor: a browser chat window with thinking unfolded above each reply,
  tool chips, engine notes, picture attach.
- Engine honesty notes: if the only actions in a chat turn failed, a note
  says so beside the reply, whatever the friend said about it. The prompt
  carries the matching rule.

### Changed
- **`publish_creation` moves** the piece into `creations/publish/` instead of
  copying it. One piece, one file; revising it there revises the post.
  Moving a piece *out* of publish/ is named for what it is: unpublishing.
- Music ear: whole-song hearing through NVIDIA Music Flamingo as an
  auto-started, auto-unloaded sidecar; longer pieces in equal movements.
- Whole-song hearing without the music ear: consecutive passages through the
  audio model instead of the opening only.

## 0.1 — 2026-08-30

First public template. Identity file, daily journal, nightly consolidation
into a semantic memory (SQLite + embeddings), autonomous wakes on a
heartbeat with rest as a first-class tool, reveries, eyes, ears (words,
measurement, the model listening to raw audio), the window (web, PDF, EPUB,
news, random Wikipedia), file hands with a `.trash`, a sandboxed
`run_python`, the forge, an optional GitHub Pages blog, and the first rails:
wake-bell framing, loop trimming, stall recovery, text-shaped tool call
recovery, silent-thought nudges, dates given not guessed, prompt-size guard.
