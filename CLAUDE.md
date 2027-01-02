# Working with Dean on CLIPPER

## Merging pull requests

Default: **create the PR and stop there.** Dean merges it himself on GitHub.
Do not merge PRs automatically unless he explicitly says so for that specific
PR. This applies across sessions unless he states otherwise in the moment.

Exception (29 Nov 2026): in the Dropvolve channel-manager session (the one
running the Mon/Thu planning and daily checks), Dean said "from now on you
can merge, but still create PR requests in this chat". There: open a PR for
code changes, check it, merge it yourself, then confirm the Railway deploy.
Channel-plan pushes (`clipper/ball_plan.json`, report tweaks) still go
straight to `main`.

## Watching PRs

When asked to watch/babysit a PR (or by default after opening one), subscribe
to PR activity and drive it to green per the standing PR rules — but never
merge it yourself; merging stays Dean's call per the rule above.

- **No hourly "still no change" check-in loops.** Dean told a session to stop
  them. This repo has no CI checks, so a scheduled poll on an open PR finds
  nothing to do; rely on the PR-activity subscription instead, and re-check
  the PR only when an event arrives or he asks.
- Don't commit a new change onto a branch that already backs an open PR —
  it silently joins that PR. Cut a fresh branch from `origin/main`.

## Branches

- Everything uses **flat** paths: `clipper/*.py`, `webapp/main.py`.
- Ship each change on its own branch cut from `origin/main`
  (`git checkout -b claude/<topic> origin/main`), push, open a PR. When a
  change depends on a PR that hasn't merged yet, branch from that PR's
  branch instead and say "merge #N first" in the PR body.
- The old session branch `claude/clipper-github-setup-pyyn2i` on GitHub
  still holds a stale nested-path (`clipper/clipper/*.py`) history whose
  content is all in `main` already. Don't build on it or try to push it:
  it has diverged, and the force-push needed is blocked in auto mode.

## The app is Ball Evolution only (29 Nov 2026)

Dean: "remove all other functionalities ... we're just going to focus on
this video generation", and keep the history. So the live app is only
/ball-evolution (Dropvolve: making, the autopilot, YouTube + Instagram
posting, learning/report, playlists, compilations). Everything else -- the
Shorts clip pipeline (Home, jobs, Analytics, Hook Line, Rankings), the
long-form documentaries, Caught On Code, Rocket League, Voices / the voice
clone (Dean archived that too) -- was removed from `main` and is kept,
working as it was, on the branch **`archive/full-app-2026-11-29`**. To
bring a feature back, copy its modules and routes from that branch. The
sections below about those features describe the archived code.

- `webapp/main.py` was cut with an AST pass that kept the ball routes, the
  YouTube / Instagram auth routes, `/ig-media`, `/autopilot/tick`,
  `/healthz` and every top-level name they reach (~16k -> ~4.2k lines).
  `/` redirects to /ball-evolution. Old data on the Railway volume
  (`_longform`, `_rl`, job folders, `_youtube_oauth_token.json` of the
  main / code / rl accounts) is left alone, just unused.
- The song box's drop finder and duration moved to `clipper/ball_songs.py`
  (from rocket_league / longform, same code); its "Add my Rocket League
  songs" button went with Rocket League.
- Dropped packages: yt-dlp, yt-dlp-ejs, chat-downloader, faster-whisper,
  pocket-tts, torch (CPU) and Deno from the Docker image -- a much smaller
  image and less memory. `clipper/assets/models` (thumbnail face models)
  went too.

## What the app is now

- Dean cut the app back to the core clip pipeline (Sept 2026) to build on
  from there. The Spanish channel (`/espanol`), Weekly Recap and Game
  Recap pages were removed, including their code, and the recap-only
  helpers in `clipper/trending.py`. Pages left: Home (`/`), Analytics,
  Hook Line; since added: Rankings (`/rankings`) and Voices (`/voices`).
- `CHANNEL_PROFILES` in `webapp/main.py` holds just `main`. The profile
  plumbing (per-channel Twitch logins env var, brand name, mascot accent,
  YouTube token file, `output_language`) was kept on purpose so a new
  channel can be added later as another entry.
- Old Spanish or recap jobs may still sit on the Railway volume. They
  show in the jobs list so they can be downloaded or deleted. Uploading
  a clip from a removed profile, and regenerating a recap job, both
  return 409, so a Spanish clip can never go to the main channel.
- Dean likes how clips are picked and rendered. Changes to shared
  pipeline code must keep that byte-for-byte unless he asks otherwise.
  For the clip-picking prompts in `clipper/select_moments.py` this was
  checked by capturing old vs new prompts and comparing byte for byte.
- The "learns from YouTube stats" notes (`_load_strategy_notes` /
  `_load_performance_notes`) come from the main channel's account. Dean
  especially values this feature — don't break it.
- **Ranking Shorts (Oct 2026):** Dean liked the "Ranking <streamer>'s Funny
  Moments" format (a 1-5 list on screen, filled in out of order, #1 last)
  and asked for it after views declined. Researched before building: the
  format keeps viewers to the end and gets comments, but a list with
  labels only is the "clips edited together with little or no narrative"
  YouTube's reused-content rules and the 1 Oct 2026 change name. So each
  moment ends with a short spoken line (Dean, or a voice from `/voices`)
  placing it: that's the commentary. `/rankings` (in the top nav):
  pick 3-5 finished clips whose downloaded source is still in
  `<job>/_source/` → `clipper/ranking.py` `plan()` (Claude: rank, 3-9 s
  cut, 2-4 word label, emoji from the bundled Fluent set, the narrator's
  line; `normalize_plan` keeps it inside each clip) → edit / reorder /
  record or AI-voice each line (same misread check) → `render()`: one
  segment per moment in the reveal order (shuffled, #1 last), the
  narrator's line over a freeze of the moment's last frame, the label pops
  in as he says it, captions in the Shorts' ASS style; wide streams sit
  under the list, vertical ones fill the screen with the list over them.
  Fits in 58 s by trimming moments from their start. The video lands on
  Home as its own done job (`job["ranking_id"]`, clip `ranking`/`promo`,
  `synthetic_voice` when a friend's voice read a line); a re-render
  replaces it until posted. Projects: `BASE_DIR/_rankings/<id>/`. Posted
  rankings are kept out of `clip_performance.build_stats` (the picker's
  learning) and shown on their own (`data["rankings"]`,
  `GET /api/rankings-compare`: views + stayed-to-watch vs the normal
  Shorts' middle). Chat-reaction numbers were pitched but not built: chat
  replay fetching fails often in production logs.
- **Learning upgrade (Oct 2026):** Dean saw Shorts views declining and
  asked the picker to learn more from past videos. `clip_performance`
  now also gets `youtube_analytics.get_video_engagement` (engagedViews,
  likes, comments, shares per video; falls back without engagedViews):
  "stayed to watch" = engagedViews / views, the API's nearest thing to
  Studio's "viewed vs swiped away" (since March 2025 a Shorts view counts
  every start or replay). `build_learning` adds the last 2 weeks vs the 2
  before, the 6 best and 6 worst Shorts of the last 60 days (with moment
  type, hook text, length, Claude's own score) and per-streamer momentum
  (streamer = first `TRENDING_TWITCH_LOGINS` name in the title or source
  title; recent = last 3 weeks). All of it goes into the performance notes
  the picker and the AI overview read (`render_prompt_text`), and into a
  "What the clip picker learns from" block on Analytics. The picker
  prompt's own wording is unchanged.
- **Short clips (Oct 2026):** Dean noticed shorter clips win. Checked on
  the last 47 Shorts (vidIQ): <= 20 s median ~3.8k views, 6 of 7 over 2k;
  21-60 s median ~1.3-1.5k. Clip length now defaults to 10-20 s
  (`JobRequest` / `RegenerateRequest` / Generate more / the Home boxes);
  the picker prompt only changes in those two numbers.
- **Your take at the end (Oct 2026, standard):** after the 1 Oct change Dean
  wanted his own commentary on every clip without showing his face. Each
  clip ends with Pixel -- a retro-TV mascot in the channel's colours
  (yellow case, black screen with the viewfinder corners, white pixel face,
  red mouth; chosen from 4 sandbox designs) -- popping in small at the
  bottom left over the clip's held last frame and saying one short line in
  Dean's cloned voice, 1-4 words of it in a bubble. The clip itself is
  rendered exactly as before; `clipper/mascot_take.py` appends the tail
  (`apply`: clip + tail re-encoded into the same file, the take-free clip
  kept as `<job>/_takes/<clip>.notake.mp4` so takes never stack and
  `remove` restores it; voice in `_takes/<clip>.wav`). Claude suggests the
  line (`suggest`: `say` <= 10 words, his opinion or a question to viewers,
  never a description of the clip; `text` <= 4 words; a separate prompt,
  the picker's prompts are untouched; no stock fallback line -- the same
  line on every clip is the template YouTube doesn't count).
  `JobRequest.mascot_take` (default on, Home checkbox "📺 Your take at the
  end"); `_queue_takes` runs after a job's / Generate more's new clips are
  done, one at a time under `_voice_busy`, and after a facecam / card-style
  re-render (`redo=True`: same words and voice put back, nothing new
  generated). `clip["take"]` = {status queued/working/done/error/off/
  removed, say, text, tail, base_duration}; `clip["duration"]` includes the
  tail. Home clip cards: ✏️ Change take (his own words), 🔄 New suggestion,
  🗑 Remove take; nothing changes once posted. Without a voice sample the
  take is skipped ("off"). Mascot sizes: 380 px box, bottom at y 1650.
- YouTube announced on 1 Oct 2026 that the Shorts feed will cut reach for
  channels that mainly re-upload others' clips without significant changes
  (voice-over describing the clip, minor edits and templates don't count;
  own commentary, analysis, storytelling do; permission doesn't help).
  This is the biggest outside risk to the clip channel; Dean was told.

## Long-form: "The Story Of" streamer documentaries

- History: an aviation-incident format (NTSB reports, maps, charts) was
  built, rendered once and judged "quite bad" by Dean, then replaced. The
  research said why: channels in that niche win on 3D recreations and real
  ATC audio, and on a narrator's voice/take, not on generated visuals.
- Now: a bi-weekly documentary series on the **main Caught On Stream
  channel** (same audience as the Shorts, so Shorts can link to it), a
  different streamer each episode, SunnyV2-style ("The Story of X").
- `/long-form` (Home link "Go to long-form videos"), its own page. Code:
  `clipper/documentary.py` (research + story), `clipper/longform.py`
  (projects, scene-by-scene recording, the misread check),
  `clipper/longform_video.py` (render), `/api/longform/*` routes and
  `LONGFORM_HTML` in `webapp/main.py`. Projects: `BASE_DIR/_longform/<id>/`
  (`project.json`, `dossier.json`, `clips/<Cnn>/`, `takes/`, `render/`,
  `final.mp4`); the schedule is `BASE_DIR/_longform/_series.json`.
- Flow: schedule slot (every 14 days) → research (Twitch profile, the
  streamer's most-viewed clips all-time + per year, Wikipedia, pasted
  article links, Dean's notes; clips downloaded with yt-dlp and transcribed
  with word timings) → Claude writes scenes of three kinds: `narrate`
  (Dean reads it, over a clip), `moment` (a clip cut that plays at full
  volume with subtitles), `title` (chapter card → YouTube chapter) →
  editable story → record narrated scenes only (same misread check) →
  render → title/description with chapters + credits → upload to Caught On
  Stream as a regular (not Short) video, private by default → 2
  **cliffhanger** promo Shorts start automatically on upload
  (`clipper/longform_promo.py`, Dean asked for clips that leave viewers
  wanting the full video): cut from the episode's own structure -- the
  cold open + the question it raises, and a narrated setup + 1.4 s of the
  clip it leads to (Claude picks the strongest turning point and writes
  the hook/title) -- vertical, question on top, "What happened next? Full
  story on the channel" end card, under 60 s. They land on Home as a
  finished job whose clips have `"promo": True`, which keeps them out of
  the clip registry so they don't skew the Shorts' "learns from YouTube
  stats" data. The job has `job["promo_for"] = {url, title}`: the Home upload
  window adds "Full story: <url>" to their descriptions, and a posted one
  links to its YouTube Studio edit page to set "Related video". YouTube's
  API can't set a Short's Related video, so that one click stays manual.
- Script rules that matter: facts only from the research, quotes only from
  clip transcripts, no accusations/private-life speculation, no hype words.
  Commentary over clips is what keeps it on the right side of fair use and
  YouTube's July 2025 "inauthentic content" rule — Dean's own narration is
  the point, never AI voice.
- **Keyword visuals (Sept 2026):** Dean said the voice-over was fine but
  the visuals were the problem: one dimmed clip looping under a 20-40 s
  scene. Now `clipper/longform_beats.py` cuts each narrated scene into
  beats that change on the words he says (every ~3-6 s), timed by
  Whisper word timings of his take (cached as `takes/<file>.words.json`)
  aligned to the script. Cue types: words, emoji, stat, stock, photo,
  clip, post, headline, timeline; between cues his clips play with slow
  zooms and quick cuts; word-by-word captions throughout; animated
  chapter cards. `documentary.plan_visuals` (Claude) picks the cues right
  after the story is written; `normalize_cues` drops anything untrue: the
  phrase must be in the narration, a stat's number and a timeline's years
  must be in the research. Story editor shows them as removable chips.
- Free-only visual sources (Dean: "free, not free to an extent"):
  bundled Fluent Emoji 3D (MIT, 326 picked, `clipper/assets/emoji`),
  bundled fonts Inter/Anton/Source Serif 4 (OFL, `clipper/assets/fonts`,
  opened by path, never registered with fontconfig so Shorts captions are
  unchanged), Pexels + Pixabay (free keys `PEXELS_API_KEY`,
  `PIXABAY_API_KEY`; without them stock video is skipped), Openverse
  limited to CC0/public domain (no key), X posts via the public embed
  endpoint `cdn.syndication.twimg.com` (no key). Credits go in the
  YouTube description automatically. All of these hosts are blocked in
  the sandbox: test with mocks and the scikit-video sample clips
  (`pip download scikit-video`, `skvideo/datasets/data/*.mp4`).
- **Lessons (Sept 2026):** `clipper/longform_lessons.py` keeps editing
  lessons in `BASE_DIR/_longform/_lessons.json`, seeded from YouTube's
  editing review of the first episode (StableRonaldo): long opening
  laughter, a moment opening on a static desktop, a loud clip cut
  straight into serious news, an 11 s still end card. They go into the
  story and visuals prompts (`prompt_block`); Dean pastes new reviews or
  notes on /long-form and Claude merges them (max 15, removable). Clip
  transcripts given to Claude mark "(silence Ns)", and
  `documentary.tighten_moments` trims dead air off Claude's moment picks
  (≤0.8 s before the first word, ≤1.5 s after the last, cold open ≤ ~10 s)
  when a story is written -- never Dean's own edits. Dean rated that
  first rendered episode "really good".
- **Thumbnails (Sept 2026):** `clipper/longform_thumbnail.py` makes 3
  options on the Render & post step: `face` (face big on the right, hook
  left), `full` (face big in the middle, hook along the bottom) and `split`
  (then vs now: oldest vs newest face frame, two years). Dean found the
  first version "not that good": it shrank frames to 720p before looking
  for faces, so it picked small faces with the chat overlay and a
  gameplay HUD with no face at all. Now frames are grabbed at the clip's
  own resolution (max 1920 wide), and only frames with a real face are
  used (OpenCV Haar, then checked by MediaPipe BlazeFace: score >= 1.4,
  which rejects game characters and emotes). The crop is tight on the
  face (zoom capped at 2.5x), which also cuts out the chat and timers.
  The person is cut out with MediaPipe selfie segmentation over a blurred,
  darkened background, with a white outline. Both models are tiny
  `.tflite` files (Apache 2.0) bundled in `clipper/assets/models`, copied
  from the mediapipe wheel and run with `cv2.dnn.readNetFromTFLite`, so
  there are no new packages. GitHub's copies are Git LFS, which the
  sandbox can't fetch. Test faces: `skimage/data/astronaut.png` from the
  scikit-image wheel. Claude writes 1-3 word hooks (max 22 characters, no
  in-jokes or clip quotes). A number in a hook must appear in the research
  or the story, or the hook is dropped. Dean can edit the text and redraw,
  pick one, or download it. The chosen one is set with `thumbnails.set`
  right after the upload (`youtube_upload.set_thumbnail`). A failure never
  fails the upload: it lands in `project["thumbnail_status"]`, and "Set on
  YouTube" retries. Custom thumbnails need a phone-verified channel;
  YouTube answers 403 without it.
- **Analytics (Oct 2026):** the Analytics page has a "Long-form episodes"
  panel (`GET /api/longform-analytics`, cached 10 min like the Shorts
  panel; `clipper/longform_analytics.py` builds it from
  `youtube_analytics.get_video_stats / get_retention_curve /
  get_video_daily / get_video_traffic`). For each uploaded episode it
  shows views, watch time, average view, the share still watching at
  0:30, subscribers, the thumbnail click rate (when YouTube reports it),
  and retention vs similar videos. The retention line carries numbered
  chapter markers taken from `render.starts`, and the biggest drops after
  0:30 are named with the scene playing then. It also shows views per
  day, traffic sources and how the episode's cliffhanger Shorts did. The
  upload now stores `uploaded_at`, which sets the start of the reporting
  window. Charts are hand-made SVG (no chart library), drawn at their real
  width so the labels stay readable on a phone.
- Rendering is Pillow frames piped into ffmpeg, about 2x real time on
  CPU (a 12-minute episode renders in ~25 min). Scenes are cached by a
  hash of their inputs, so a change to the final mix only (music, music
  volume) re-renders in a minute or two.
- Background music: levelled with loudnorm, then set to
  `longform_video.MUSIC_LEVELS` (quiet -37 / normal -34 / loud -31 LUFS,
  ducked under voice and clips). Dean found the first flat 0.16 gain "a
  bit too loud"; the page has Quieter/Normal/Louder buttons
  (`project["music_level"]`) and "🎵 Update music only"
  (`POST .../render?music_only=true`), which reuses every finished scene
  and refuses with the changed scene numbers (`changed_scenes`) rather
  than turning into a long render. Dean didn't want a music change to
  re-render the whole video.
- **Sound sliders (Oct 2026):** Dean asked to adjust his voice and the
  music loudness. Narrated takes used to go in raw (whatever the mic gave),
  so an AI-voice take and his own could differ a lot. Now the final mix
  levels each narrated scene's take to `VOICE_TARGET` (-16 LUFS, what the
  clip moments are loudnormed to) with a plain gain over that scene's time
  range (measured once with ebur128, cached as `takes/<file>.loudness.json`;
  capped so peaks stay under -1 dBFS). The page has two sliders: voice
  `project["voice_db"]` (-8..+8 dB from levelled) and music
  `project["music_db"]` (-9..+9 dB around the old "normal" -34 LUFS; the old
  `music_level` maps to -3/0/+3). `PUT .../mix`; "🔊 Update sound only"
  is the old music-only re-mix, so no scene renders again.
- **AI voice (Sept 2026):** Dean narrates with his own voice (never his
  face). `clipper/voice_clone.py` clones it with Kyutai Pocket TTS (100M
  params, CPU, ~0.6 GB RAM, CC-BY-4.0 weights) to patch lines he'd rather
  not re-read. It is NOT meant to replace his reading of whole episodes;
  the page nudges him when over a third of the scenes use it. One sample
  (him reading `SAMPLE_TEXT`) lives in `BASE_DIR/_longform/_voice/`; the
  "🤖 Use my AI voice" button on a narrated scene makes a take with
  `"voice": "ai"`, checked by the same misread check. Oct 2026: Dean asked
  for "🤖 Let my AI voice read everything" (Record step, both series):
  `POST/DELETE .../clone-all` runs every narrated scene without a usable
  take through `_clone_take` in a background thread (one at a time under
  `_voice_busy`), keeps scenes he recorded, retries a flagged take once,
  and reports progress/flagged/failed in `project["ai_all"]` (scene
  numbers; the page shows them as narration numbers). Stop finishes the
  current scene. The cloning weights
  are gated on Hugging Face (free, auto-approved), so Railway needs
  `HF_TOKEN` from an account that accepted the terms at
  huggingface.co/kyutai/pocket-tts. Chatterbox was rejected: ~7.5 GB RAM
  on CPU, and the box has 8 GB that already peaks near full. The
  Dockerfile installs CPU-only torch first. From PyPI it would pull GBs of
  CUDA. Adding pocket-tts changed no existing package version (checked
  with `pip install --dry-run --report`). YouTube doesn't require the
  altered-content label for cloning your own voice for voiceover. The
  model can't be downloaded in the sandbox (HF blocked), so test with a
  fake `pocket_tts` module. Dean: it sounds right but "butchered numbers",
  so `voice_clone.spoken_text` spells numbers out before TTS ("2019" ->
  "twenty nineteen", "4.3M" -> "four point three million", "March 14" ->
  "March fourteenth"); the script and captions keep digits. The Railway
  variable was once saved as " HF_TOKEN" with a leading space: if the page
  says it isn't switched on, check the name (Railway MCP `list-variables`
  shows names only).
- **Friends' voices (Oct 2026):** Dean's friend has a voice he wanted
  for narration, agreed to it, and lives far away. `/voices` (linked from
  long-form's "Your AI voice" box) lists Dean's own voice plus other
  people's, each in `BASE_DIR/_longform/_voices/<8 hex>/` (`sample.wav`,
  `sample.json`, `voice.json` with name + consent). Adding one needs the
  "they agreed" box ticked. The sample is an uploaded voice note (any
  format ffmpeg reads; silence at the start is cut and the first 45 s
  kept; it only has to be clear talking, >= 15 words) or recorded by the
  friend on a private link `/voice-sample/<token>`: public on purpose (no
  app password), the token is the key, works 7 days, only sets that one
  voice's sample, and needs their own "I'm OK with it" tick (stored as
  `consent.self_confirmed_at`). A long-form episode picks its AI voice
  (`project["ai_voice"]`, "me" by default; `PUT .../ai-voice`); takes read
  by someone else's voice carry `voice_id`. Any upload using another
  person's cloned voice sets YouTube's `status.containsSyntheticMedia`
  (`youtube_upload.upload_video(synthetic_media=True)`; the long-form
  upload, its promo Shorts via `clip["synthetic_voice"]`). Dean's own voice
  doesn't need the label, and other uploads send exactly what they did.
- Quiz format: prototyped (higher-or-lower on clip views, who-said-it,
  guess-the-year) and shelved once Dean said he'll use his voice. The
  documentary is the one long-form format for now.
- Old aviation projects on the volume show as "old aviation test" and can
  only be deleted. pypdf/cryptography and the map/chart/Pexels code were
  removed with that format.
- The Docker image isn't changed for fonts on purpose: ffmpeg's
  dependencies already bring DejaVu, and adding fonts could change the
  clip captions' font fallback. `longform_video.font()` falls back to
  `fc-match`, then Pillow's built-in font.
- Twitch, Wikipedia and ntsb-style external hosts are blocked from the
  Claude Code sandbox; test with mocks. A standalone ffmpeg for local
  render tests: `pip install imageio-ffmpeg` and point `CLIPPER_FFMPEG` at
  `imageio_ffmpeg.get_ffmpeg_exe()`.

## Caught On Code: tech explainers (Oct 2026)

- A second long-form series and YouTube channel: the tech behind gaming,
  streaming and the internet (netcode, anti-cheat, matchmaking, stream
  latency, AI voice cloning...). Dean narrates, no face. The niche came
  from research: 3Blue1Brown, Kurzgesagt, Branch Education, Real
  Engineering and The B1M already own the big science topics, but
  gaming-tech questions players search for have no channel that owns them.
  It's the same audience as Caught On Stream.
- Page `/caught-on-code` (linked from Home). The page is the same
  template as `/long-form` (`_LONGFORM_TEMPLATE`, built per series by
  `_longform_page`). JS branches on `SERIES` / `EXP`, and elements marked
  `doc-only` / `exp-only` are hidden by CSS. Projects are in the same
  long-form store with `kind: "explainer"`
  (`/api/longform/projects?series=`). Recording, the misread check,
  render, music, thumbnails, upload and analytics routes are shared; they
  branch with `_is_explainer`.
- `clipper/explainer.py`:
  - Research: Wikipedia top articles, pasted links, notes.
  - The script prompt: narrate scenes, each with 1-4 `visuals`, plus 2-3
    "pause and guess" quiz scenes. Dean found the first episodes had too
    few scenes (one diagram held 20-40 s), so scenes are now 20-60 words
    and the diagram changes about every 8-10 s (the prompt asks for
    ~words/40 scenes and ~words/22 diagrams).
  - `normalize_scenes` / `normalize_visual`: a number on screen must be in
    the research, or be simple maths (`"math": "1000 / 128"`) on numbers
    that are, plus unit constants (60, 1000...). Unsourced race timings
    get an "EXAMPLE TIMINGS" tag. Thumbnail hooks get the same number
    check.
  - `quiz_suggestions`: YouTube Studio in-video quizzes are added by
    hand; there's no API.
  - Publish text and diagram-based thumbnails (layouts left / center /
    bottom).
- `clipper/explainer_visuals.py`:
  - Templates: flow, network, race, bars, bignum, grid, layers, neural,
    compare, quiz, words, arena.
  - `arena` (Oct 2026, Dean wanted more than diagrams and liked a sample):
    a top-down game simulation, slowed down (`_nice_slow`) and always
    tagged "SIMPLIFIED · SLOWED DOWN N×". Modes: `peek` (peeker's
    advantage; `delay_ms` head start, timeline), `ticks` (server
    snapshots every 1000/rate ms; 1-2 `tick_rates`), `rewind` (lag
    compensation: you shoot his lagging image, he's behind a wall on his
    screen, server rewinds `delay_ms`, hit). `normalize_visual` checks
    `delay_ms` / `tick_rates` against the research (unsourced: "EXAMPLE
    NUMBERS" tag) and drops a `note` with an unsourced number. Line of
    sight is computed (`_blocked`), so the moment he becomes visible or
    hidden is real geometry, not hand-timed.
  - Pillow drawn at 2x and reduced, about 1.8x real time on CPU.
  - Each element appears on its `at` phrase, matched against the take's
    word timings (`longform_beats.script_timings`). Captions and
    watermark are the documentaries'.
  - `longform_video.render_scene` dispatches on `scene["visuals"]`.
    `_scene_key` only adds `visuals` when present, so documentary
    scene caches are unchanged (checked).
- **Streamer clips (Oct 2026):** `clipper/clip_search.py` finds real
  Twitch moments of what an episode explains, to play as `moment` scenes
  (credited `twitch.tv/<name>` on screen and under "Clips" in the
  description). Twitch can't search clips by keyword, so: Claude names the
  games + title words, `game_clips` reads each game's top English clips
  (all time + six 2-month windows), `shortlist` keeps matching titles,
  Claude picks up to 8, `documentary.build_library` downloads and
  transcribes them, and `check` (Claude, on the transcripts) sets
  `fits` / `what`; `use` starts as `fits`. Pasted Twitch clip links are
  always `use`d. It runs on its own after an episode's first research
  (needs `TWITCH_CLIENT_ID`), or from "🔎 Find clips" (`POST
  .../clip-search`); Dean ticks clips (`PUT .../library/{id}`), and only
  ticked ones reach the script prompt (`explainer._clips_block`; with no
  clips the prompt is byte-identical to before). Explainer chapter cards
  stay plain (`_scene_plan`), and topics that never happen on stream (DLSS)
  just find nothing.
  - First real run: Dean found the picks "unrelated". Now (a) Claude's
    title words must be situation-specific, not generic ("server", "lag",
    "100"), (b) pick and check both drop anything unsure -- an empty list
    is fine, (c) YouTube is searched too (`youtube_search`: Claude writes
    3-4 queries, `videoDuration=short`, kept if <= 4 min; other channels'
    explainers/news/reactions are skipped in the pick prompt) with the
    episode's channel OAuth token (~400 of the 10,000 daily units), and
    YouTube links can be pasted (<= 15 min). Credit reads
    "YouTube · <channel>". YouTube clips carry more Content ID risk than
    Twitch clips; Dean was told. Clips can be removed (`DELETE
    .../library/{id}`, refused if the script uses it).
- Its own YouTube account, `EXTRA_YOUTUBE_ACCOUNTS["code"]` (token file
  `_youtube_oauth_token_code.json`). It's deliberately not in
  `CHANNEL_PROFILES`, which would add it to Home's channel switcher and
  the Shorts pipeline. Connect with `/auth/youtube/login?profile=code`;
  the callback returns to `/caught-on-code`. Upload, thumbnail and
  analytics pick the account per episode (`_longform_account`). There
  are no cliffhanger Shorts for explainers (no clip moments); the route
  returns 409.
- Manim was used for the first pilot clip (sandbox only: needs Pango dev
  libs and a venv). The app uses the Pillow templates instead, so there's
  no new dependency or Docker change.

## The Deniboy: Dean's own Rocket League channel (Oct 2026)

- Dean plays Rocket League (SA Grand Champ, channel "The Deniboy") and has a
  backlog of his own clips to post as one Short a day. Home has "🚗 Go to my
  Rocket League channel" → `/rocket-league` (`RL_HTML`), code in
  `clipper/rocket_league.py`, routes `/api/rl/*`, data in `BASE_DIR/_rl/`
  (`clips/<id>/` with `source.*`, `clip.json`, `short.mp4`; `music/` +
  `music.json`; `settings.json`). Nothing shared with the clip pipeline.
- Its own YouTube account `EXTRA_YOUTUBE_ACCOUNTS["rl"]` (token
  `_youtube_oauth_token_rl.json`; connect with
  `/auth/youtube/login?profile=rl`, the callback returns to the page).
- Flow: upload many clips (streamed to disk, ≤ 2 GB each) → `find_goal`
  (loudest burst in the game audio: explosion + horn) sets the goal second
  and a ≤ 59 s window around it → Dean types the text (also the YouTube
  title) → `render`: full screen (middle of the frame; default) or whole
  frame over a blur, the text on top, his name at the bottom, a white flash
  + quick zoom on the goal, the song's drop (`find_drop`: biggest jump in
  bass energy, editable per song) lined up with the goal, game sound
  loudnormed under the music (quiet/medium/loud) → "📅 Schedule" uploads
  it private with `publishAt` on the next free day at his time (SA time,
  default 17:00; `youtube_upload.upload_video(publish_at=...)`), so YouTube
  posts it even while the Railway app sleeps. Max 4 uploads a day
  (`RL_UPLOADS_PER_DAY`): the 10,000-unit quota is shared with Caught On
  Stream. After upload the source is deleted; the Short is deleted 3 days
  after it goes public (`RL_KEEP_DAYS`) -- the volume is near the 5 GB cap.
- Music is his own uploads ("Auto" rotates the least-used song). Free
  tracks (NCS, free phonk) keep a Short earning; the song's credit is
  added to the description. A label's song gets a Content ID claim: under
  60 s the Short stays up but the label takes its ad money. Dean was told.
- Trimming is done on the original (Dean asked): a timeline under the
  video (kept part, goal in orange, playhead; tap to seek) with Start here /
  End here / Goal here / Play the cut; a made Short can be flipped back to
  the original. The Music box links to NCS, Pixabay free phonk and the
  YouTube Audio Library. Uploads warn before leaving the page and "Connect"
  opens in a new tab: on the first real try, tapping Connect mid-upload cut
  the upload off (ClientDisconnect, now a quiet 400). The sandbox Chromium
  can't play H.264, so browser tests of the player need a WebM clip.
- His branding (pfp from his Steam avatar or a "D" logo, banner with an
  original GC badge, not Psyonix's rank icon) was made in the sandbox, not
  in the app.

## Ball Evolution: physics Shorts (Oct 2026)

- Dean asked for a "satisfying" format: a ball falls slowly through a small
  opening, multiplies when it hits certain points, and keeps going until
  the jar is full, with a sound on every hit. Researched first: a real
  niche (marble/ball simulation channels), but the "millions of views"
  claims come mostly from people selling templates, and YouTube's July
  2026 "generic or repetitive content" wording won't monetize
  template-looking videos with little variation, so each one must differ.
  It doesn't fit Caught On Stream's audience; a separate channel if posted.
- He then asked for Cow Evolution-style merging (same things combine into
  the next, bigger one), with audio, keeping the first design. Both
  prototypes were rendered in the sandbox; he said "I like it, it's good".
- `clipper/ball_evolution.py` (CLI: `python -m clipper.ball_evolution
  out.mp4 [--seed N]`): bees drip from a hole, gold pegs send a copy back
  out of the hole, and in the jar matching animals merge: bee > mouse >
  frog > chicken > cat > dog > panda > lion > unicorn (bundled Fluent
  Emoji, not Cow Evolution's art). A ladder at the top reveals each animal;
  it ends on "EVOLVED!" at the unicorn. All audio is generated in numpy
  (see "Noise audio" below), so nothing can be claimed.
- Physics is pymunk (added to requirements; `pip --dry-run --report`
  showed no other package version change, only cffi/pycparser added).
  Fixes from the prototype: a wider neck plus "the hole waits while 90
  are still falling" stopped bees piling up over the pegs; frogs and up
  pull toward their nearest match in the jar (force applied every
  substep: pymunk clears forces after each step), which stopped runs
  stalling with two lions apart. Runs still vary, so `pick_seed`
  simulates seeds without drawing (~1 s each, in parallel) and keeps one
  with the unicorn at 40-62 s and no wait over 16 s between reveals
  (about 1 in 5 seeds). A 55 s video renders in ~3 min on 4 CPUs.
- **Variety (Oct 2026):** Dean will post almost daily on a new channel and
  asked how to make each video unique, plus sound for the balls. Every
  video is now a *recipe* (`make_recipe` / `pick_recipe`): theme (8
  evolution chains from the bundled emoji: animals, sports, food, space,
  money, laughs, vehicles, weather -- each with its own colours, hooks and
  starter item), course (`pegs`, `triangle`, `spinners` = rotating
  kinematic bars, `ramps` = short steep deflectors over pegs, `bumpers`),
  jar (`box`, `bowl`, `flask`), ending text, and music key/scale/tempo.
  `--history file.json` keeps the theme off the last 3 videos and never
  repeats a theme+course+jar combo. Ball sound: every peg hit makes a
  sound, walls/ramps/spinners/bumpers knock, a first landing in the jar
  thuds. Rate-limited per peg (0.1 s) and per sound type in the mix.
- **Noise audio (Oct 2026):** Dean found the musical audio (marimba notes
  per peg, chimes, fanfare, a four-chord music loop) "horrible" and asked
  for "more white noise". Now every sound is band-limited noise
  (`_noise`/`_burst`, FFT-shaped, numpy only): marble-like taps per peg
  (a bit brighter to the right, 3 takes each), knocks, a soft puff per
  merge that deepens with size (+ a low thump from the 4th item up), a
  whoosh landing on a thump for each reveal, a long whoosh + deep boom for
  the last item, all over a quiet noise bed (rain / air / hush, picked per
  video). No music, no melodies. The recipe's key/scale only seed the bed
  choice and a small per-video pitch shift now. Don't bring tonal music
  back without asking him. Then he asked for an option to drop the noise
  bed and keep only the balls' sounds: the page's "Background sound"
  setting (`settings["bed"]`: auto / rain / air / hush / off, default
  auto) goes into each recipe as `recipe["bed"]`; "off" makes the bed
  silent.
- **More variety (Oct 2026):** Dean will run the channel fully automated
  (2 videos a day) and asked for "at least 50 different" themes plus
  different ball sounds. `clipper/ball_themes.py` holds 57 chains
  (8-9 emoji each, own hooks + counter word), built from the Fluent Emoji
  3D set: 265 more emoji were copied in from the same npm package
  (`@lobehub/fluent-emoji-3d`, MIT, ~6 KB each; `code_for` finds a file
  with or without fe0f). Themes without `bg` get one from their last
  item's colour (`_auto_bg`). Each recipe also picks `skin` (bubble /
  glass / plain / neon), `backdrop` (gradient / glow / stars / grid /
  dots) and `sound` (marble / glass / wood / plastic / rubber / water /
  metal / pop: short percussive hits from `_pack_hit`, no melody).
  `pick_recipe` scores candidates: theme not in the last ~20, new
  theme+course+jar combo, and course/skin/backdrop/sound different from
  the previous video. 30 picks in a row gave 30 different themes.
- **Circle formats (Oct 2026):** Dean asked for two more video types,
  rotated by day with the evolve one. `clipper/ball_circles.py`
  (`recipe["format"]`: `escape` / `touch`; `ball_evolution._parts`
  dispatches simulation + painter, so picking, rendering and audio are
  shared). `escape`: a spinning ring (2.5-3.2 rad/s) with a gap (0.75-0.9
  rad), gravity 700, elastic balls; each ball that gets out spawns two in
  the middle; full = 0.42 x (ring/ball radius)^2 = 145 balls; at full the
  ring stops with its gap at the top and the count holds. `touch`: closed
  ring, zero gravity, speeds held at 280-650 px/s with a tiny random turn
  each step (without it two balls can loop forever and never meet); two
  touching balls spawn one between them, then rest 1.2 s; full = 173.
  Theme chain = milestones on a log scale up to full (new balls come out
  as the next item; ladder + "NEW:" banner). Tuning lessons: escape was
  ~65 s with a slow spin / small gap; now 35-45 s; touch 26-38 s.
  `good_end` for both is 25-60 s.
- **Neon ring look (Oct 2026):** the first ring video on black beat the
  rest, and Dean found the backgrounds not eye-catching. Researched (the
  2023 "will the ball escape" Shorts: bright balls on dark, glow and trails
  are the genre's tools; no real study compares backgrounds), then 8
  mockups; he picked trails + rainbow ring and four backgrounds. Ring
  recipes now draw `backdrop` from `be.RING_BACKDROPS` (black / space /
  synthwave / blurred; black weighted 3, space 2, synthwave 2, blurred 1
  in `_RING_BACKDROP_DRAW`, then `pick_recipe` avoids repeating the last
  one, so black is ~40%). With one of them `CirclePainter` adds light
  trails (full-res layer from just above the ring down, faded x0.82 a
  frame, lines from the last position so fast balls streak), a rainbow ring
  with glow (drawn once; the gap is cut out per frame with a pieslice mask,
  so the colours stay put while the gap turns) and a glow on each ball
  sprite. Synthwave is the "calm" version Dean preferred over a busy one:
  dark sky, faint grid below the count (`SYNTH_HORIZON` 1640), its lines
  scroll toward the viewer. ~31 ms a frame vs ~19 before (per-frame
  rotation, blur and big alpha arcs were 80-90 ms and were dropped). Older
  ring recipes (backdrop gradient/glow/...) draw byte for byte as before
  (checked), and evolve videos are unchanged.
- **Gates, wheel, Halloween (Oct 2026):** Dean asked for multiplier and
  spinning-wheel versions of Evolve, and Halloween themes. Two more
  courses in `COURSES`: `gates` (three rows of sensor segments,
  collision_type 4, labelled ×2 / +1 / +2 and shuffled per seed; a tier-0
  item passing one spawns that many copies just under it, each gate once
  per item, copies inherit `hit`; no gold pegs: the hole drips one item
  every `GATE_DRIP` 1.1 s instead; counter reads "made"; a "×2" label pops
  where items pass, at most one per gate per 0.35 s, faded in `Sim.step`)
  and `wheel` (one kinematic body: three bars through a solid 70 px hub =
  six spokes, slick spokes; with four bars and grippy spokes items rode
  the pockets by the hub forever and runs stalled; gold pegs above and in
  columns beside it). Both reach the end in the good window on about half
  of seeds, which `pick_seed` handles. Halloween pack in `ball_themes`
  (haunted, witch, graveyard, monsters, trick_or_treat, plus the old
  spooky; 14 more emoji copied in from the same Fluent package);
  `ball_themes.SEASONS` (October = Halloween, December = winter) gives
  those themes +3 in `pick_recipe`, about 40% of picks in October. Long
  hooks now shrink to fit the width.
- **Gumball (Oct 2026):** Dean found the box course + narrow neck + jar
  "weird and difficult to follow" and picked the gumball from five drawn
  shapes (tube, gumball, hourglass, round flask, vase). `JARS` is now just
  `gumball` (old box/bowl/flask in `OLD_JARS` still render old recipes
  exactly as before): one outline, a 260 px neck from the hole down into a
  globe (`GUMBALL` cx 540, cy 1100, r 520). `_build`'s `Y()` maps every
  course's 400..1030 band into 665..1085 and `inside()` keeps pegs,
  spinners, bumpers, ramps, gates (as wide as the globe at that height) and
  the wheel inside it. Lessons: pegs right under the neck made wedges
  (band moved down); squeezed staggered rows got closer than an item and
  formed a mesh (gumball pegs keep >= 2r+40 apart); spinners flicked items
  out of the open neck, and a lid made items roll off its outside, so an
  item flung back up the neck simply vanishes "into the hole"; fewer pegs
  fit, so more are gold (x1.3, max 0.62); gates' drip starts at 1.5 s and
  speeds up (a steady drip left a long wait for the last item). `Sim.geo`
  (`_geo`) holds the merge / landed / pull / wait-count lines and the
  counter position per machine. 30-80% of seeds per course are good.
- Course tuning lessons: long full-width ramps were too slow (~16 s to
  roll down three); balls rest forever in any gap narrower than a ball
  (peg-wall pockets, peg pairs, ramp ends at a wall), so `peg()` skips
  pegs within a ball's width of a wall. 8-item chains finish faster, so
  `good_end` is 28-52 s for them, 38-62 s for 9. Most seeds that fail do
  so on a long wait before the last reveal (`MAX_UNLOCK_GAP` = 18 s).
- Dean suggested famous actors or streamers as the evolving items. Told
  him: actors no (photo copyright + right of publicity + impersonation
  rules); streamers only with their permission (their pfps/emotes are
  their art). Emoji themes instead.
- **Page (Oct 2026):** `/ball-evolution` (`BALLS_HTML`, Home link "🫧 Go
  to Ball Evolution"), routes `/api/balls/*`, store
  `clipper/ball_channel.py` in `BASE_DIR/_balls/` (`videos/<id>/video.json`
  + `video.mp4`, `settings.json`). Its own YouTube account
  `EXTRA_YOUTUBE_ACCOUNTS["balls"]` (token `_youtube_oauth_token_balls.json`,
  connect with `/auth/youtube/login?profile=balls`). "Make" queues 1/3/7
  videos (theme/course/jar or Auto); one background thread makes them in
  turn by running `python -m clipper.ball_evolution --recipe <json>
  --progress` as a subprocess (keeps the 3-5 min render off the web
  server's GIL; PROGRESS/RESULT lines drive the page's progress bar), and
  `pick_seed` uses "spawn" workers (max 4) because forking a threaded
  server can deadlock. The history for `pick_recipe` is the recipes in
  every video.json, kept after the mp4 is gone. A make interrupted by a
  restart is queued again from scratch on the next page load; Cancel kills
  the subprocess. Upload/schedule mirrors Rocket League (`publishAt` on
  the next free posting slot, `_balls_next_free_slot`), max 2
  uploads/day here (`BALLS_UPLOADS_PER_DAY`; the 10,000-unit quota is
  shared by every channel), category Entertainment (`upload_video
  (category_id="24")`; every other upload still sends Gaming), mp4 deleted
  3 days after it's public. Title = the hook + the first item's emoji;
  description never names the last item (no spoiler). "Name on the
  videos" (watermark) is drawn bottom-right on videos made after it's set.
  Uploads are `selfDeclaredMadeForKids: False` like every upload here;
  Dean was told to decide whether this channel is "made for kids".
- First real upload (Oct 2026) failed with "connection expired" while the
  page said connected: `upload_video` turned every 401 into that message.
  Now `_unauthorized_message` reads YouTube's reason (`youtubeSignupRequired`
  = the Google account has no channel, e.g. the channel is a brand account
  and the personal account got picked). The YouTube login now uses
  `prompt=consent select_account` (always shows the account picker), the
  callback stores the connected channel (`token["channel"]`, `{"none":
  true}` without one), and /ball-evolution shows its name with Reconnect /
  Disconnect links.
- **Autopilot (Oct 2026):** Dean wants the channel fully automated: 2
  videos a day at 08:00 and 15:00 SA time, YouTube + Instagram, the kind
  rotating by day (`BALLS_FORMAT_ROTATION` evolve -> escape -> touch,
  `date.toordinal() % 3`, both slots that day). Settings `autopilot`,
  `slots` (1-4 HH:MM), `auto_instagram`, `ahead_days` (2).
  `_balls_autopilot_tick` (non-blocking lock): (1) plans one video per
  coming slot within `ahead_days` (`options = {format, slot, auto}`; a
  slot is taken by a plan or an upload's publish time, `_slot_key`
  "YYYY-MM-DDTHH:MM" SA time); (2) uploads ready ones with
  `publishAt` = their slot (now, if the slot passed < 3 h ago); (3) posts
  to Instagram the videos that went public in the last 12 h. It runs
  after every make, every 10 min while the app is awake, on saving the
  settings, and from the public `GET /autopilot/tick?key=$AUTOPILOT_KEY`
  (404 without the variable), which a Railway cron service calls to wake
  the sleeping app (a few minutes after each slot, so the Instagram post
  follows). `_balls_work` keeps the app awake (`_keepalive_loop`) while
  it renders. Upload count "today" is YouTube's quota day (midnight
  Pacific = 09:00/10:00 SA), not the last 24 h: the two slots fall in
  different Pacific days, so a rolling window would sometimes block the
  second upload. Hitting the 2/day cap is normal (`quota_wait`), not an
  error. Deleting an uploaded video only hides it (`hidden`), so its slot
  stays taken and the autopilot doesn't post a second one there. "🚀 Post
  now to YouTube + Instagram" (`POST .../post-both`) shows when Instagram
  is connected.
  First real morning (9 Oct): the 08:00 video missed its slot. A manual
  post the day before used one of the 2 uploads of that YouTube day, and
  the 08:00 upload has to happen before 08:00, still in that same day
  (it resets 09:00/10:00 SA). Fixes: the waker also runs at 09:05 and
  10:05 SA (cron `5 6,7,8,13 * * *` UTC) so a missed slot posts late
  within the 3 h window, and `BALLS_UPLOADS_PER_DAY` is 3 (4 since 12 Oct,
  Dean's call after a Remake day used them up; the API budget is ~6
  uploads/day across all channels, so it's tight on busy days) so the backlog
  can catch up (with 2 it would stay a day behind for good).
  9 Oct: the first ring video (escape, 1.1k views in a day) beat the
  evolve one (~250), and Dean asked for more ring videos: the kind now
  rotates per slot, not per day, through `BALLS_FORMAT_CYCLE` (escape,
  touch, escape, evolve, touch, escape, touch, evolve: 3 in 4 rings),
  `_balls_format_for(dt)`; a manual Make defaults to the next slot's kind.
  (Since Break in: a 10-slot cycle, 8 in 10 rings, Evolve every 5th.)
  Restarts (a deploy, Railway waking the app) used to leave the autopilot
  idle until the page was opened: now a startup thread restarts the loop
  when autopilot is on, and every tick runs `_balls_resume` (requeues a
  video a restart cut off mid-make, starts the worker for queued ones).
  "♻️ Remake upcoming videos with the newest look" (Posting section,
  `POST /api/balls/remake-upcoming`; Dean asked after a design fix left
  the next days' videos in the old look): every video that isn't public
  yet and was already made (or is being made: its process is killed) is
  queued again from scratch -- new recipe, title, description, same slot;
  not-yet-made ones are left alone. Ones already scheduled on YouTube
  can't be swapped: the OAuth scopes allow upload but not delete (adding
  delete would mean a broader scope + reconnecting), so they're listed
  with Studio links; after Dean deletes one there, pressing again sees it
  gone (`videos.list` with his token, 1 unit), hides the record with
  `youtube.removed` (still counts toward the day's uploads, no longer
  holds its slot or gets an Instagram post) and plans a new video for
  that time. This includes videos hidden with the app's own 🗑 (first real
  use: Dean hid Saturday's two that way, the button skipped hidden ones,
  and Saturday stayed blocked); a hidden one still on YouTube is listed as
  "removed from this list, still on YouTube" because it will still post.
  12 Oct: the 08:00 video missed its slot again. The logs showed no
  upload attempt after yesterday's three Remakes (13:19, 14:12, 17:55
  UTC): the same five videos were made three times and none went up, so
  YouTube's day (09:00 SA 11 Oct to 09:00 SA 12 Oct) had already used its
  `BALLS_UPLOADS_PER_DAY` (videos deleted in Studio still count: YouTube
  charged for them), and an 08:00 video must be uploaded before 08:00,
  inside that same day. It goes up late via the 09:05 waker. The tick
  used to be silent about this; it now logs every upload ("[autopilot]
  uploaded ...") and a wait for a slot under 12 h away ("... waits"),
  so the next miss can be read straight from the logs. Same day:
  `_balls_resume` (run on every /api/balls poll) requeued a video that
  had just finished between reading the list and writing it, so videos
  were made twice; it now re-checks inside `_balls.update`, and
  `_balls_making` covers the minute of picking the pictures before the
  render process starts.
  Then Dean asked for the autopilot to post directly, like Instagram, so
  changes and Remakes stop costing uploads: the tick no longer uploads
  ahead with `publishAt`; a ready video is uploaded public once its slot
  has come (up to 3 h late), so it costs one upload only when it posts and
  Remake can swap anything not yet posted. It relies on the Railway waker
  (`ball-autopilot-waker`, cron `5 6,7,8,13 * * *` UTC = 08:05, 09:05,
  10:05, 15:05 SA; 18:05 added 1 Nov for call-outs): posts go out ~5 min after 08:00 / 15:00. Changing the
  slot times on the page needs that cron changed too. The manual
  "📅 Schedule" button still schedules ahead with `publishAt`.

- **Break in (Oct 2026):** Dean's idea, from two sandbox prototypes. The
  first (ring on top, corridor packed with tiles, doubling on each return,
  box below) broke through "way too quick"; he asked for it upside down
  with a plain corridor. `clipper/ball_breakin.py` (`format: "breakin"`,
  dispatched by `_parts`): one ball in a rainbow ring at the bottom (no
  gravity, steady 520 px/s, tiny random turns, balls pass through each
  other), a 92 px gap at the top into a plain corridor, a room of 11x11
  tiles on top. Every broken tile spawns a ball there. With 1-hit tiles the
  room went in ~1 s, so hits needed rise from 1 at the entrance row to 6
  at the far row (numbers on the tiles): the room clears ~10-15 s after
  the first ball gets in. The ladder runs on ball count (log scale); the
  last item appears when the room is cleared. `good_end` 18-42 s, which
  with `MAX_UNLOCK_GAP` keeps the wait to get in at ~6-18 s (about 1 in 4
  seeds pass). Its own hooks ("Can one cookie clear the room?",
  `BREAKIN_HOOKS`), endings (`CLEARED!`...) and description, drawn from a
  separate rng, so the other formats' recipes are unchanged (checked on
  800 recipes). Neon look like the rings, backgrounds black / space /
  blurred (`_BREAKIN_BACKDROP_DRAW`; the synthwave grid would sit behind
  the ring). (Since 11 Oct: 420 bricks, see "Rotation + Break in".)

- **Merge to final form + picture packs (Oct 2026):** Dean sent a
  music.bouncingball reel (308K likes): cut-out meme pictures drop down a
  chute into a rainbow ring, two of the same merge into the next, ending on
  a final form; every bounce plays a note. He asked for meme / "cursed"
  pictures instead of emoji ("the emoji doesn't grab attention") and a song
  from the bounces. `clipper/ball_merge.py` (`format: "merge"`): capped
  chute (items flew back out without the cap), gravity 900, bounce 0.92,
  drops every 0.3 s, bigger tiers join the drops once revealed (a 9-step
  chain needs 256 of the smallest otherwise), tier >= 3 drift to their
  match. Every ring hit plays the next note of a public-domain tune
  (`TUNES`: Mountain King, Ode to Joy, Fur Elise, Turkish March, Twinkle;
  Jingle Bells in December) on a numpy piano, max ~7 notes/s
  (`NOTE_GAP`); `be.mix_audio` adds `sim.music_track(n)` when a sim has
  one (others unchanged), no noise bed. Dean once hated random marimba
  notes; this is a recognisable tune, which he asked for.
  `clipper/ball_packs.py`: packs of 6-9 pictures in order (last = final
  form), `BASE_DIR/_balls/packs/<id>/` (pack.json + 01.png..). Uploaded
  on the page (shrunk to 512 px in the browser, sent as base64 JSON), or
  automatic: Claude plans an 8-step normal -> cursed chain of GIPHY
  *sticker* searches (stickers are already cut out), the app searches
  (`GIPHY_API_KEY`, free; rating pg), then ONE Claude vision call sees all
  candidates (up to 6 per step) and picks one per step, rejecting nudity,
  gore, real people, offensive text; any empty step fails the whole pack.
  Real people / celebrity faces are excluded on purpose (likeness), and
  Dean was told meme pictures carry copyright risk; he chose to go ahead.
  A merge make (`_balls_pick_pack`) uses the chosen pack, else the oldest
  unused upload, else a new GIPHY pack, else the theme's emoji; the pack id
  is saved in the video's options so a retry/remake keeps the pictures.
  Plain photos are drawn in a circle with a white rim, stickers as
  cut-outs (`is_cutout`: >30% see-through edge). The sandbox can't reach
  GIPHY, Reddit, Imgur, Wikimedia etc. (all blocked); tested with a fake
  `requests` and a fake `_claude_json`. `BALLS_FORMAT_CYCLE` is 12 slots:
  merge x3, escape x3, touch x2, breakin x2, evolve x2.
  First real runs (11 Oct): the drop pace is per chain length
  (`ball_merge.PACE`, 6-9 pictures all ~26-44 s; one pace for all made a
  7-picture pack finish in ~15 s and every seed failed); GIPHY packs log
  each step, try 3 searches and every image version, leave out a step with
  nothing usable (>= 6 kept, final form required), and check pictures step
  by step when the one big check fails. The model behind `CLIPPER_MODEL`
  thinks before answering: a 400-token limit returned only a thinking
  block, so the pack calls allow 4000-8000 tokens.
  **Claude's last look (Oct 2026, Dean asked "have Claude look at the
  ending, that it looks good"):** after a merge video renders,
  `clipper/ball_review.py` sends 4 frames (start, 40%, 70%, the ending
  1.2 s after the final form) + the pictures' names to Claude: does the
  ending work, does anything look broken, are the pictures fine to post.
  The prompt says the ending text over the pile is normal (it always is).
  `_balls_redo`: a "looks" no gets one new run with the same pictures; a
  "pictures" no on a GIPHY pack flags it (`pack["flagged"]`) and swaps in
  a new pack, then the theme's emoji; Dean's own uploaded packs are never
  swapped. At most 2 remakes, then it goes out with the note on its card
  (`video["review"]`, past no's in `reviews`). A failed check (no key, API
  error) lets the video through. Flag and logo packs add a note on what their
  pictures look like (`ball_review._style_note`): on 31 Oct Claude called
  Japan's countryball "a generic red smiley" and remade a good video.
- **Pictures in every kind + starter packs (Oct 2026):** Dean found the
  emoji "too generic" and made 4 GIPHY packs; every kind now uses a picture
  pack. `be.recipe_chain` / `be.load_pack_images` / `be.apply_pack` (hook:
  the pack's own, Break in's "Can one {first} clear the room?", else
  `PACK_HOOKS`); `be.Painter` draws pack pictures for all kinds (merge's
  own copy is gone; no-pack videos draw byte for byte as before, checked).
  `_balls_pick_pack` for every make: chosen > oldest unused pack (uploads
  first, then GIPHY / starter; `next_unused`) > new GIPHY pack > the pack
  used longest ago (`least_used`) > emoji. Claude's last look now checks
  every video with a pack (`ball_review.KINDS`).
- **Starter + cursed packs (Oct 2026):** Dean asked for 10 cursed / chad /
  sigma / country templates "from a source you're allowed to use or made
  yourself". All 10 ship in `clipper/assets/packs/` and are seeded into the
  store as source "starter" (`ball_starters.seed_bundled`): 3 countryball
  flag packs (flag-icons SVGs, MIT, rendered with cairosvg in the sandbox
  only, crown on the final one) and 7 packs from `clipper/ball_cursed.py`:
  one Fluent emoji face (21 `BASES`, eye positions measured) through our
  own edits: plain > Chubby/Long > Cool (🕶) > Buff (💪 x2) > Sigma (B&W,
  🕶, 👔) > Cursed (👄, extra 👁, swirl) > Deep Fried (saturated, JPEG
  crunch, red laser eyes) > God (👑, 🪽, gold glow). When every pack is
  used the app makes a new cursed pack itself, so GIPHY is no longer used
  (stickers belong to their makers; `ball_packs.auto_pack` is kept but
  nothing calls it now). Dean asked about scraping Google Images for
  chad-cat style photos; told him why not (others' copyright, real
  people's faces, Google's terms/CAPTCHA, reused-content demonetization)
  and he chose free real photos + our edits: `clipper/ball_photos.py`
  searches Openverse (CC0 / public domain only) for one of 20 animal
  faces, Claude picks a photo with one animal facing the camera (no
  people, text, watermarks) and gives the face box + eyes as fractions,
  `cut_face` cuts a circle centred on the eyes, and `ball_cursed.make`
  runs `PHOTO_STEPS` on it (adds "Chad": a smooth widen + stretch from the
  eyes down). Source "photo", credit "Photo by X, CC0 via Openverse" in
  the description. Order when nothing is unused: photo pack (needs the
  Claude key) > emoji cursed pack (`ball_cursed.new_pack`). "📷 Make a
  photo pack now" (`POST /api/balls/packs/auto`). Openverse is blocked in
  the sandbox: tested with a fake `requests`, a fake Claude and
  skimage's `chelsea.png` cat.
- **Rotation + Break in (11 Oct):** Dean's numbers: the gap ring and Break
  in do best, the peg/gumball Evolve ~200 views. `BALLS_FORMAT_CYCLE` (12
  slots): escape x4, breakin x4, merge x2, touch x2; Evolve only by hand.
  An autopilot video (`options.auto` + `slot`) takes its kind from the
  rotation at make time, not from its plan: the first Remake after this
  change still made Evolve videos for slots planned while Evolve was in
  the cycle, and Dean ("the maze path in the circle is too confusing")
  doesn't want them.
  **Four more kinds (11 Oct):** Dean sent music.bouncingball's grid and
  asked for all four, rotating (`clipper/ball_arenas.py`, `be._parts` ->
  `ball_arenas.PARTS`; neon dark look; a tune from the bounces via
  `music_track` like Merge; own hooks/endings `be.ARENA_HOOKS` /
  `ARENA_ENDINGS`, skin "plain"): `center` Hold the center (every pack
  picture bounces around a black hole that grows; falling in = out,
  crossed out in the ladder; last one wins; `simulate` now returns `ok`
  and `is_good` needs it: the seed must make the pack's final picture win,
  ~1 in 8, and the first one must fall in by 8 s (`C_FIRST_OUT`: no dead
  start), so `pick_seed` tries 240 seeds for center/spikes; a pack whose
  title is a question, "Which country is the best?", is the hook),
  `spikes` Spikes will grow (one ball, steady speed, no gravity, in an
  octagon; a solid spike grows where it hits a wall once it has moved off;
  only a near head-on hit on a tip pops it -- with gravity, whole-spike
  pops or spikes grown under the ball it popped after 2-5 spikes; next
  picture every ~28 bounces / pictures; seeds where it survives to the final form),
  `shrink` The ball grows, the circle shrinks (own physics, ~68 bounces,
  ~25 s), `jaws` 4 seconds to escape (a turning ring of 3 arcs; each ball
  has 4 s or pops, an escape makes two; rotating teeth were tried and swept
  every resting ball). Rotation (16 slots): escape x3, breakin x3, center
  x2, merge x2, spikes x2, shrink x2, jaws x1, touch x1. Tuned with the
  countryball pack: good seeds per 12 center ~2, spikes ~3, shrink 11,
  jaws 5.
  **Four more (11 Oct)**, from reels Dean sent with big numbers, same
  module: `spiral` "Will the ball multiply?" (809K likes: balls break an
  Archimedean spiral wall, pieces take 2 hits in the middle up to 18 on the
  outer turn, every broken piece makes a ball, counter "x28"; pictures
  follow the share of wall gone -- by ball count they all came in the last
  second), `rays` (570K: rounds of rainbow rays fall into a parabola and
  bounce through the focus, 1..150 rays, the round's picture at the focus;
  analytic paths, no physics, every seed works; our own tune, the reel used
  Interstellar's), `box` "+3 after each escape" (360K: a box with a hole in
  the floor, each ball out adds 3, counter to 2,500, max 520 simulated at
  once, the rest wait), `zen` "Reminds me of something" (106K: a spiked ring;
  a ball that touches the spikes turns grey and stays; each picture gets
  `Z_TRIES` 14 / pictures tries; the jaw only opens when the final picture
  drops in -- open from the start or on a timer, earlier balls got out
  first). `trail` "With every bounce, the ball evolves" (one ball in a
  ring under gravity, every bounce stamps a coloured circle on a layer that
  stays and the ball grows a little; the picture changes every ~N bounces;
  ends when its radius is 46% of the ring's). Rotation (22 slots,
  `BALLS_FORMAT_CYCLE`): escape x3, spiral, trail, center, breakin, rays,
  box, zen x2 each, merge, spikes, shrink, jaws, touch x1.
  **Bounce sounds (11 Oct):** merge and every arena kind pick
  `recipe["bounce_sound"]` (own rng `bounce-sound-<seed>`, so the other
  recipe fields are unchanged): `tune` 2 : `meow` 1 : `phonk` 1.
  `clipper/ball_sounds.py`, numpy only: Dean asked for "a cursed meow,
  heavily deep, deeper the more it bounces" (a synthesised meow, slowed a
  bit more each bounce up to 3.5x) and "the song people post mog videos
  to" -- those are labels' phonk tracks that Content ID would claim on
  every video, so it's an original 808 cowbell riff + 808 bass in the same
  style; Dean was told. The card chip shows "🐱 cursed meow" / "🥁 phonk".
  **Songs for the bounces (11 Oct):** Dean found the piano tunes "just
  standard piano" and asked for non-copyright songs. /ball-evolution has a
  "🎵 Songs for the bounces" box (store `BASE_DIR/_balls/music/` +
  `music.json`, routes `/api/balls/music*`, same pattern as Rocket League's
  music; "🚗 Add my Rocket League songs" copies those with their credits).
  A video whose recipe drew `bounce_sound` "tune" plays a song instead
  when there are any (`_balls_pick_song` in `_balls_make`: least-used,
  `recipe["song"] = {path, start, name, credit}`). 12 Oct: Dean wants his
  (phonk) songs on every one, in rotation, so any `bounce_sound` (tune,
  meow, phonk riff) becomes a song when songs exist; the others are only
  the fallback without songs. The Make box has a "Song" menu (Dean wanted
  to test one song): Auto (rotation), any one song, or "No song"; it goes
  in the video's `options["song"]` (so a retry keeps it) and is greyed
  out for kinds without bounce music (evolve, escape, touch, breakin).
  14 Oct: a song video did very well and Dean asked for music on every
  video, so those four get songs too (`_balls_pick_song` no longer needs
  a `bounce_sound`; the menu is enabled for every kind). `be.mix_audio`:
  a sim without `music_track` whose recipe has a song plays it gated by
  its ball hits (tick / knock / thud events, `ball_sounds.song_track`),
  over the ball sounds at half level and with no noise bed. Recipes
  without a song mix exactly as before. `ball_sounds.song_track`: each bounce lets the song
  play on for `SONG_OPEN` 0.42 s (it only moves while the ball bounces,
  like the reels), starting at its drop (`rocket_league.find_drop`,
  editable). The credit goes under "Music:" in the description. Links on
  the page: YouTube Audio Library (never claimed), NCS (credit), Pixabay
  (keep the license certificate). Labels' songs aren't offered: claimed.
  **Rainbow trails (12 Oct):** Dean asked for the balls to leave a
  colourful trail. Every kind but Evolve now gets `recipe["trail"] =
  "rainbow"` (`make_recipe`), and the trail loops in the arena, merge,
  circle and Break in painters draw through `be.draw_trail` /
  `trail_segments`: the colour moves through the rainbow with distance
  (a full rainbow every ~320 px, each ball starting at its own hue), in
  ~7 px steps so it blends instead of striping (3 steps max when > 40
  balls), with a round joint at each bounce; arena trails last longer
  (`RAINBOW_TRAIL_FADE` 0.92, was 0.82; Box keeps 0.6). Recipes without
  the field (every video made before) draw byte for byte as before
  (checked on 240 frames of 7 kinds). Then (same day) Dean asked for
  the shrinking-circle trail to stay for the whole video:
  `ShrinkPainter.KEEP_TRAIL` (no fade at all; paint outside the shrunk
  ring stays too), and on the zen spike ring "just a normal line" that
  goes once the ball stops: `ZenPainter` draws a 7 px line that never
  fades while the ball moves, and when it turns grey that line fades out
  (x0.8 a frame) while the next ball starts a new one. Spikes will grow
  keeps the normal fading trail. Then Dean asked for the circle to stop
  shrinking: `shrink` ("🔴 Ball grows every bounce") keeps the ring at
  `G_R0` (`G_RING_STEP` 0) and the ball grows 6 px a bounce (was 2.3 with
  the ring -4), so it fills the ring in about the same ~70 bounces (good
  seeds 12/12 for 6, 8 and 9 pictures, 25-35 s); new hooks ("The ball
  grows with every bounce"...) and description.
  Break in has 420 bricks (44x22, was 132 at 80x40), up to 8 hits deep,
  `MAX_BALLS` 600: the room clears ~11-25 s after the ball gets in, ~5 in
  12 seeds pass `pick_seed`, ~5 min to make a 34 s video.

- **Duel, race, known pictures, cursed merges (19 Oct):** Dean sent reels
  (a "Bouncing Ball Duel" with 1M likes, "First to 300 wins" with 149K) and
  his weakest Shorts (emoji packs from before songs were on every kind).
  `clipper/ball_duel.py` (`NO_PACK` kinds: no picture pack, the balls are
  the contestants; `be._parts` dispatches; own draws in `duel_recipe` /
  `race_recipe`, so other kinds' recipes are unchanged): `duel` -- two balls
  with faces ("Cherry Red VS Ocean Blue", `COLOURS`), 10 hearts, weapons
  appear in grey rings; Dean wanted mostly guns that fire once: pistol,
  shotgun (7 pellets, max 2 hearts), minigun (1.2 s burst, max 3), rocket
  launcher (homing, 3 hearts close / 2 at the edge), drawn in `_gun` (the
  emoji set only has a water pistol); a knife (2 hits) and a shield (blocks
  2, hurts on contact) now and then. Faces react, balls crack, the loser
  shatters, "X WINS!". `sim.ok` = a comeback (winner 2+ hearts behind at
  some point), winner on <= 3 hearts, both had 2+ weapons; `sim.max_gap`
  (longest stretch without a hit) replaces the unlock gap in `simulate`;
  ~1 seed in 7, `pick_seed` tries 480. `race` -- four plain colour balls
  (Dean: not phone brands there, and the first try was too fast to
  follow: 360 -> 640 px/s now); every wall hit ties a line, running into
  another's lines steals them (a stolen line rests 1.5 s); first to 40
  (`RACE_TARGET`) wins; ok = 3+ lead changes and second place within 30%.
  Both play Dean's song straight through (not gated by bounces) under
  their own numpy sounds (`_sfx_mix`), bed off. Rotation (25 slots) adds
  duel x2, race x1. **New kinds first:** `BALLS_DEBUT` (duel 3, race 2,
  merge 2 videos made since `BALLS_DEBUT_SINCE`) -- an autopilot video
  takes the debut kind furthest from its count before the rotation; after
  a deploy, "♻️ Remake upcoming" turns the queued videos into them. The
  plan list shows the kind a made video actually is.
  **Known pictures:** Dean wants merges (and every kind) with things people
  know, not emoji. 5 logo packs (`logos_phones/apps/cars/gaming/sports`,
  Simple Icons, CC0 data; logos are trademarks -- Dean's call after being
  told the risk; the credit line says not made or endorsed by them) and 2
  more flag packs (Africa, Asia). `_balls_pick_pack`: chosen > unused
  upload > `next_known` (unused logo/flag pack, else the one used longest
  ago) > the old order (cursed/photo packs only if no known pack exists).
  **Cursed merge noises:** `clipper/ball_cursed_sounds.py` (numpy voices:
  chirp-down meow, dying meow, kitten moan, demon meow, moan, reversed wail,
  deep laugh, out-of-tune choir, demon growl; small merges short and spaced
  >= 0.3 s, big ones deep and long). New merge recipes carry
  `merge_sound: "cursed"`; `mix_audio` then drops the merge puffs and lays
  `merge_track` over the music. Older recipes sound as before.

- **16-ball tournament (25 Oct):** a viewer commented "Pls make a tournament
  16 balls" under a duel, and Dean asked for it. `format: "tourney"` in
  `clipper/ball_duel.py` (`TourneySim` / `TourneyPainter`, `NO_PACK`): a
  bracket on top (16 colour dots, losers crossed out, winners' lines in their
  colour, 🏆 then the champion with a crown), all fights of a round at once
  below it (8 arenas, then 4, then 2, then the final full width with names),
  each ball's hearts in a column beside its arena. Every fight is a `DuelSim`
  in the duel's own coordinates; the painter only draws it smaller
  (`DuelPainter.place`; plain mode draws the duel byte for byte as before,
  checked on two whole duels, sim + frames + audio). Hearts by round 2/2/3/5
  (`T_HEARTS`). Tuning lessons: rounds ran 20-40 s because balls kept
  swapping weapons before firing (now `keep`: a gun-holder walks past drops),
  circling balls outran the aim (fires near enough after 1.2 s), and shots
  kept missing; so `T_SUDDEN` 6/7/8 s: sudden death = one heart each + a
  rocket each, and the ring closes in (`DuelSim.ring`, red on screen,
  "SUDDEN DEATH") until nothing misses; rounds now ~9-15 s, the whole video
  ~45-55 s (`good_end` 36-58), ~40% of seeds have a close final (comeback or
  winner on <= 2 hearts). 16 colours: `COLOURS` + `EXTRA_COLOURS`, every
  first fight one of each. Early rounds drop wall/bump/pickup sounds (eight
  fights at once was a wall of noise). In the rotation once (26 slots) and
  `BALLS_DEBUT` 1, so the next autopilot video is a tournament.
  ~2 min to make a 51 s video.
- **Numbers + more fights (25 Oct):** Dean asked to "pull analytics for the
  balls and see what does well". vidIQ's public numbers for the 30 Shorts
  (8-23 Oct; Dropvolve isn't connected to vidIQ, so no retention/swipe
  data -- Dean was told to connect it): almost all sit at 1-2k views (the
  test audience), the Royal Purple VS Cherry Red duel went to 12k and still
  climbing, 3.5 likes per 100 views; the other duel 2.2; everything else
  ~1; the growing ball 3k; cursed packs weakest. Dean said yes to more
  fights + varied duels:
  - `BALLS_FORMAT_CYCLE` 18 slots, a third fights: duel x4, tourney x2,
    shrink x2, escape x2, then one each of center, zen, spiral, race, merge,
    jaws, box, spikes. Rays, break in, trail, touch out of the autopilot.
  - Duel looks (`duel_recipe`, own rng `duel-look-<seed>`, so the colour
    duel's draws are unchanged): 45% **flags** (`COUNTRIES`, 45 plain
    flag-icons discs in `clipper/assets/flags`, the duel's own face drawn
    on them; 70% a football-style `RIVALRIES` pair; countries in an armed
    conflict with each other left out on purpose; a too-close second colour
    takes `ALT_COLOURS`; "Flags: flag-icons (MIT)" in the description),
    25% **2v2** (`TeamDuelSim` / `TeamDuelPainter`: a warm and a cool pair,
    team-coloured rings, 6 hearts each, aim at the nearest enemy, no
    friendly fire, a team is out when both are; ok = a 3+ heart comeback
    and the winners on <= 5 hearts, ~1 seed in 10), 30% the old colours.
    The tournament is half flags ("16 countries, 1 winner"). The duel's
    team-ready hooks (`_hp_row`, `_ko`, `_movers`, `_pairs`, `_collide`,
    `_bullet_hit`, `_boom_targets`) keep the 1v1 duel byte for byte as
    before (checked on two whole duels from their saved recipes).
- **Battle royale (26 Oct):** Dean asked for "16 balls, one circle,
  1v1v1". `format: "royale"` (`RoyaleSim` / `RoyalePainter` in
  `ball_duel.py`, `NO_PACK`, half 16 countries / half 16 colours): every
  ball for itself (each its own team in the 2v2 machinery: aims at the
  nearest ball, bullets hit whoever they reach, rockets hurt everyone near),
  4 hearts each (pips above each ball), up to 6 drops at once. It runs in
  a bigger ring (`R_START` 800 in the duel's units) drawn scaled into the
  duel's ring, so 16 balls have room; from `R_ZONE_AT` 8 s the ring closes
  in like a battle-royale zone (red, 14/s down to 250), and once it is
  smaller than the duel ring guns fire without waiting to aim. HUD: the
  hook, all 16 in two rows (crossed out when out), "N LEFT". ok = winner
  on <= 2 hearts and the first knockout by 6 s; `max_gap` is the longest
  wait between knockouts; `good_end` 24-45 (median ~29 s, ~1 seed in 3).
  Early tests with 3 hearts ended in ~24 s. Rotation 20 slots: royale x2
  added; `BALLS_DEBUT` royale 1 (the next autopilot video). White winners
  (England, Snow White) get a dark text outline (`_stroke`). ~1.75 min to
  make a 35 s video.
- **Finish the job (26 Oct):** Dean: some videos stop at the final picture
  with the job half done (ring not full, box not full, spikes not
  covering the walls). New recipes of `be.FILL_KINDS` carry
  `recipe["fill"]`; the final picture still comes when it did
  (`ArenaSim.final()`), then the video goes on until it's visibly done:
  escape keeps adding balls to `FILL_SHARE` 0.74 of the ring's area (it
  fills to the top; at 145 gravity left the top half empty), spiral until
  every wall piece is gone (a ball per piece), box until `B_FULL` 1150
  balls are in it (full to the top; the live cap rises after the final),
  spikes grow by themselves every `S_AUTO` 0.12 s in free spots (not on
  the ball, which can't pop after the final form) until the walls are
  covered, trail until the ball's radius is `T_FILL_END` 0.9 of the ring.
  Adds ~1-8 s. Recipes without the field (every older video) simulate
  exactly as before (checked on 12 recipes of 6 kinds). Shrink, touch,
  zen, merge, center, jaws, break in already ended on a finished job.
- **Learns from its numbers (29 Oct):** Dean: views aren't climbing, "it
  sees which video gets a lot of views ... and then it decides which videos
  to make". `clipper/ball_learn.py`: once a day (`_balls_autopilot_tick`,
  when `learn.json` is over 20 h old; or "🧠 Learn now", `POST
  /api/balls/learn`) it reads the channel's own YouTube Analytics per video
  (views, engagedViews = kept watching, likes, shares, average % watched;
  report sorted by views, retried without engagedViews on a 400), matches
  them to each video's recipe (fights split by look: `duel:flags`...),
  counts only videos at least 48 h old, and Claude sets the mix
  (`weights` per kind, `looks` per fight, 2-4 plain `notes`). Guardrails
  in code (`clamp` / `_spread`): every `BALLS_FORMAT_CYCLE` kind >= 2%,
  none over 34%, each fight look >= 10%, Evolve never. No key or no answer:
  the same table by a formula (`formula_mix`). `_balls_format_for` then
  draws each slot's kind from the mix (`_balls_learned_kind`: seeded by
  slot + learn time, never the kind the slot before got), `_balls_make`
  forces the fight's look (`duel_recipe(recipe, force=...)` etc.; with no
  `force` the recipes are byte for byte as before, checked on 1,200), and
  `BALLS_DEBUT` still goes first. Setting `learn` (default on); off = the
  fixed cycle. Page: "🧠 Learning from your numbers" (notes, per-kind
  table, share of the next videos). Store: `BASE_DIR/_balls/learn.json`.
  Dean was told it shifts the mix toward kinds that keep viewers, but
  can't promise a breakout: most Shorts sit at the 1-2k test audience.
  31 Oct: a run at 05:07 UTC got no rows from YouTube (its endDate was
  still tomorrow on Pacific time) and reset every kind to an even 7%.
  `fetch_stats` now ends yesterday (UTC), and a run that matches 0
  videos while the last one had some raises instead of saving (the mix
  stays; it retries in 3 h).
- **The daily report, for Claude Code (29 Oct):** Dean: "let it pull a
  report ... so that you can read it. Then you can edit it as you see
  fit." Each learning run also writes `BASE_DIR/_balls/report.json` and
  prints it to the app's logs as `[balls-report] {json}` lines, all with
  the same `run` time: `summary` (channel middle, Claude's notes), `mix`,
  one `kind` line per kind, one `video` line per posted video (kind/look,
  title, hook, pictures, sound, length, views, stayed %, avg % watched,
  likes, comments, shares, age) and `curve` lines (share still watching
  at 5%, 10% ... 100%) for the 3 best and 3 worst videos over 48 h old,
  then `end`. **To read it:** Railway `get-logs` (project/service above)
  with `filter: "balls-report"`, `limit: 500`, and keep the latest `run`.
  Use it to change the videos themselves (pacing, hooks, endings, sounds),
  not just the mix; tell Dean what the numbers showed. Dean can download
  it from the page (`GET /api/balls/report`).
- **First report's fixes (29 Oct):** the watch curves showed viewers
  leaving the moment the result shows (best duel: 80% still watching at
  90%, 26% at the end), so `END_HOLD` is 1.8 s in every kind (was 3.2-4;
  every end animation is done within ~1 s) and `render` fades the last
  `END_FADE` 0.35 s of audio so the loop back isn't a cut-off sound. The
  flag royale lost half its viewers 5-10 s in, before any knockout: now
  `R_HEARTS` 3, `R_SPAWN` 420, zone from 3 s at 16/s, first knockout by
  `R_FIRST_KO` 3 s (median 3.2 s, was 6.2), ~22 s long, `good_end`
  18-38 (12 of 40 seeds pass). Claude's mix is limited to the
  `BALLS_FORMAT_CYCLE` kinds (the first run brought back rays/touch/break
  in/trail). The report's `pictures` for fights names the contestants.
- **Survivor, new weapons, clean look (29 Oct):** Dean: "change the
  visuals a bit... new weapons or new battle royale or whatever", after the
  research. (1) `format: "survivor"` (`clipper/ball_survivor.py`, NO_PACK,
  `be._parts` dispatches; label "🌍 Countries, 1 ring, 1 survivor"): 24
  flag balls (`S_N`) bounce at a steady speed in a ring whose gap turns
  (`S_SPIN`) and widens as they go (`S_GAP0` x (N/left)^`S_GAP_GROW`); a
  ball that finds the gap falls out and is crossed out in the grid on top
  ("N LEFT", "X IS OUT"), the last one wins ("X SURVIVES!"). Red caps mark
  the gap's ends. ok = first out by 2.5 s, no wait over 4.5 s; `good_end`
  20-36, ~1 seed in 2, ~23 s long. Description opens "Comment your country
  before you watch 👇" (the reel it's from asked that). In the cycle x2
  (22 slots) and `BALLS_DEBUT` 2. (2) `recipe["arsenal"] = 2` (every new
  duel / 2v2 / tournament / royale) adds `WEAPONS2`: laser (aims with a
  red sight line `LASER_CHARGE` 0.5 s, then a beam to the ring's edge, 2
  hearts to everyone on it), saw (spinning blade, 3 hits), freeze gun (1
  heart + frozen `FREEZE_S` 1.5 s: can't move or use its weapon), bomb (put
  down near the enemy, `BOMB_FUSE` 1.4 s, the blast zone pulses red; uses
  `_boom`). Weapons drop every 1.5-2.5 s with it (was 2-3.2): duels median
  ~34 s (was ~36). Recipes without `arsenal` simulate exactly as before
  (hash-checked on 12 duels/tournaments). (3) `recipe["style"] = "clean"`
  (new duels and 2v2s only; royale/tournament keep their own HUDs): the
  arena drawn 1.08x and higher (`C_CY` 1050, via `place`), fighting-game
  health bars (a segment per heart, the ones just lost turn red and drain),
  a VS badge, the hook under them, colour trails, a white flash on the
  knockout, and 2v2 rings in the team's own colours (they used to follow
  the team's place, so a blue team could have orange rings).
- **Idea board: weapons + arenas (29 Oct):** Dean was shown a board of 9
  arena and 16 weapon mockups (sandbox only). He dropped lava ring, the
  cage, black hole and comic; kept the rest and all the weapons.
  (1) `WEAPONS2` gained katana (dash, 2 hearts), hammer (shockwave), boomerang
  (curves back, can hit twice), axe (thrown, 2), bow (draws, arrow goes
  through everyone, 2), lightning (chains to 3 enemies), flamethrower (cone,
  `FLAME_S`, max 3 hearts), magnet (pulls in, contact = 1), banana (peel
  trap: 1 + spin-out, reuses `frozen` + `spin`), glove (fling; a wall right
  after = 1 more, `_wall_slam`), pan (bats bullets back, bonks on contact),
  tornado / black hole / Moai boulder (`self.things`, `_things`), wand
  (`small` for `SMALL_S`: +1 per hit, drawn 0.65x), potion (heal 2 / fast /
  giant). New duels pick `recipe["weapons"]` (4 `CLASSICS` + 6 `NEWER`,
  own rng `weapons-<seed>`); tournaments and royales draw from all of
  `WEAPONS2`. Status timers live in `_status`, speeds in `_spd` (always
  `D_SPEED` for older fights). Pictures: Fluent Emoji 3D as white-outlined
  stickers (`_sticker`, `EMOJI_ARMS`, `HELD_ANGLE` turns each to aim; 7 more
  emoji copied in from `@lobehub/fluent-emoji-3d`); sounds are numpy
  (`_sound`: slash, slam, twang, thunder, fire, magnet, slip, punch, bonk,
  wind, hole, rumble, sparkle, gulp). Duels median ~32 s, every weapon
  gets used (80-seed run).
  (2) `recipe["arena"]` for new duels / 2v2s (`ARENAS`, own rng): neon (the
  clean look), notebook (lined paper, pen-drawn ring, ink outlines, pencil
  trails, Permanent Marker titles), chalk (chalkboard, chalk ring, Gochi Hand
  titles), ice (rounded rink, skate-mark trails) and boxing (square ring,
  ropes, crowd). Ice and boxing have box walls (`ARENA_SHAPES`, `_box_wall`
  / `_box_bounce` / `_outside`; spawns, bullets, rockets and the laser use
  them). Fonts: `PermanentMarker-Regular.woff` (Apache 2.0) and
  `GochiHand-Regular.woff` (OFL) from @fontsource, opened by path like the
  others.
  (3) Falling floor (`recipe["floor"]`, half of new royales, own rng
  `floor-<seed>`, `FLOOR_HOOKS`): hex tiles (`F_TILE`) crack `F_CRACK` s
  before they drop, outside first from `F_START` at `F_SPEED`, the middle
  `F_KEEP` stays; a ball over a hole falls (shrinks away) and is out; balls
  turn back from a hole `F_DODGE` of the time. ~17 s, ~6 falls, `good_end`
  15-34 (1 seed in 3). Recipes without these fields simulate and draw
  exactly as before (hash + pixel checks on duels, tournaments, royales).
- **Ball League (31 Oct):** Dean asked for live numbers + research + one
  good idea to grow the channel (one video in a few takes off, the rest sit
  at the 1-2k test audience). Numbers: the colour duels were the only
  breakout (Purple VS Red 14.6k, 68% kept watching); colour tournament 136,
  flag royale 877. Research (subagents; vidIQ ran out of credits, YouTube /
  Social Blade blocked in the sandbox): growing ball-sim channels post daily
  without gaps and own one promise; the biggest ball-fight channel
  (Earclacks' Weapon Balls, ~209K) grew on a fixed cast with records and
  leagues; YouTube pushes a Short past the test audience on "chose to
  watch" (70-90% in the winners). So every colour 1v1 duel is now a league
  fight (`clipper/ball_league.py`): the champion (left, 👑, "CHAMPION 5-1")
  VS a challenger (record or "NEW"), a pill "REMATCH · FIGHT #7", league
  hooks ("Can anyone stop X? 3 wins in a row"), and under "X WINS!" "NEW
  CHAMPION!" / "KEEPS THE BELT · N IN A ROW". Title "<hook> ⚔️ Ball League
  #N"; the description asks "Who should fight the champion next? Comment a
  colour 👇". Nothing is stored apart from the videos: each league video's
  recipe has `league` (no, names, records, tag, streak, champ, and after
  render `winner` / `winner_hp` via `render`'s info), and the standings
  before a fight are the league videos posted or slotted earlier
  (`_balls_league_history`, `_balls_when`: YouTube time > slot > made),
  minus ones removed from YouTube or hidden before posting. Matchmaking
  (`next_match`): fight #1 is the Purple VS Red rematch; Dean's pick
  (`settings["league_next"]`, used once, the page's "Next challenger"
  menu) > a rematch after a close fight (winner on <= 2 hearts; never a
  rematch of a rematch) > a colour that hasn't fought (seeded by the
  fight number, so the page's "Next fight" matches) > the best record;
  nobody from the last two fights, no two of a colour (Lime / Mint Green).
  Roster: the 8 duel colours + Mint Green, Deep Maroon, Navy Blue, Choco
  Brown, Shiny Gold (Coal Black, Snow White, Steel Grey left out: they
  vanish on the dark arenas / the notebook's paper). `settings["league"]`
  (default on; off = duels as before) and `league_slot` (was "15:00", now
  "" -- see Comment fights): that slot is always a league fight (`_balls_league_slot`, before the
  learned mix and BALLS_DEBUT; the learned chain treats it as a duel so
  the next slot isn't one too). Flag and 2v2 duels only happen with the
  league off. Page: "🏆 Ball League" (standings, next fight, last 5).
  Duels without `league` draw byte for byte as before (checked).
  Not built, told Dean: a first comment and playlists need a reconnect with
  the `youtube.force-ssl` scope; pinning a comment has no API.
- **Brand league (1 Nov):** Dean saw "Royal Purple VS Cherry Red" again on
  the 08:00 video and said nobody relates to colours, "even I don't watch
  the video" -- use the brand icons. `clipper/ball_league.py` is now a
  brand league: the cast is the bundled logo packs (`roster()` /
  `BY_NAME`: 40 brands in `CATEGORIES` phones / cars / apps / gaming /
  sports, Simple Icons, `CREDIT` line in the description). The category
  rotates fight by fight (`next_cat`), each has its own champion and first
  matchup (`FIRST`: Apple VS Samsung, BMW VS Audi, TikTok VS Instagram,
  PlayStation VS Steam, Nike VS Adidas), then Dean's pick (used when its
  category comes up) > rematch after a close fight > a brand that hasn't
  fought > best record, all within the category. The ball is the brand's
  badge (`disc`: the badge colour + the logo from the middle, which drops
  the crown the packs' final picture wears; the crowned five are cut
  tighter), drawn by `ball_duel._pic` for players whose 5th field is
  "brand:<pack>/<file>" (full-size disc, no face); near-black badges
  (Apple, Nike, TikTok...) get a light colour for their health bar and
  name. Pill "PHONES · FIRST FIGHT", title "<hook> 📱", recipe `look`
  "brands" (report: `duel:brands`), `league["cat"]`. The old colour-league
  fights (no `cat`) are ignored, so brand fight #1 starts the count. Page:
  "Make every 1v1 duel a brand fight", next fight shows the category.
- **Comment fights (31 Oct):** Dean asked for numbers + research + one idea
  to grow the channel (one video in a few takes off). The colour duel was
  the only breakout (Purple VS Red 14.6k); a "Ball League" of colours was
  built (PR #142) but Dean said nobody relates to "Royal Purple"; #142 was
  merged anyway, and since #143 the league only covers the colour 1v1s the
  08:00 mix draws (its `league_slot` defaults to "" and never takes the
  comment fight's slot: `_balls_league_slot` checks `_balls_crowd_slot`). Pitched three relatable ideas (viewers' names as the balls,
  "which one are you" groups, everyday debates); he picked the first, asked
  for "better images", the 15:00 video always a comment fight, the 08:00
  one still changing, and no need to check on it. Research: Marble Drop
  Daily runs the same idea with marbles on Shorts (no growth numbers found);
  YouTube's fake-engagement policy bans content whose *only* purpose is
  rewarding comments, so: no prizes, never "like/subscribe to enter",
  "remove me" takes a person out. `clipper/ball_crowd.py` (`format:
  "crowd"`, NO_PACK; label "💬 Comment fight"): `fetch` reads top-level
  comments (commentThreads.list, the channel's own token -- its
  `youtube.readonly` scope already covers it, 1 unit per video) on the
  channel's videos from the last `LOOKBACK_DAYS` 21, never its own;
  `update_people` keeps one entry per channel (newest comment);
  `moderate` (Claude, batches of 40, once per comment) sets `name_ok`,
  `quote` (<= 48 chars of their own words, family-friendly, or null) and
  `opt_out`; the word list `_BAD` / `_OPT_OUT` also has a say, and is all
  there is without a key (no quotes then). `cast`: 3+ people waiting
  (`ROYALE_MIN`) -> a 16-ball royale (champion, the waiting ones oldest
  first, then people who were in before, then "Bot N" balls); fewer -> a
  1v1 duel, champion VS the next one, each with their comment as a card
  (character, name, line) for the first `CARD_S` 4 s. Every person gets a
  fixed character (`CHARACTERS`, 55 bundled Fluent 3D emoji, by channel id)
  and colour. A bot never wins while real people are in it (`_real_wins`
  makes that seed not ok). The royale shows everyone's character + name in
  the top grid (crown on the champ), names under the balls, "@x IS OUT";
  the end says "@x WINS!", "Keeps / Takes / Wins the crown. Defends it next
  fight." and a "Comment to get in the next one" button. Names keep their
  case (`Handle`, `DuelPainter.UPPER_NAMES`). The sims are RoyaleSim /
  DuelSim (draws from `royale_recipe` / `duel_recipe` with colours, then
  `apply`); a ball with `pic` (5th player field) draws the character
  instead of the face -- duels/royales without it draw byte for byte as
  before (checked). After render, `info["crowd"]["winner"]` (cast index).
  App: `settings["crowd"]` (on), `crowd_slot` "15:00", `crowd_blocked`.
  `_balls_format_for` gives the crowd slot "crowd" (before the learned mix
  and BALLS_DEBUT; the learned chain skips it), the planner only plans it
  `BALLS_CROWD_AHEAD_H` 8 h ahead (made at the 08:05 waker, so the newest
  comments get in), and `_balls_next_free_slot` keeps it free. At make:
  `_balls_crowd_cast` -> `_balls_crowd_refresh` (skipped if read < 20 min
  ago) -> `cast` with who's been in (`_balls_crowd_used`) and the champion
  (`_balls_crowd_champ`: winner of the latest earlier comment fight,
  `_balls_when` order), both from the videos' recipes; the store is only
  `BASE_DIR/_balls/crowd.json` (people + checks). Page "💬 Comment fights":
  on/off, last read, the crown, who's waiting (with "Take out"), who's left
  out (and "Let back in"), "Read the comments now"
  (`POST /api/balls/crowd/refresh`, `POST /api/balls/crowd/block`). The
  report names the commenters (`ball_learn._pictures`).
  Same day, Dean asked that it says so on the video, not only at the end
  (most viewers swipe first): a red "💬 Comment to be in the next fight"
  banner for the first `INVITE_S` 4 s (`_invite`; royale over the "every
  name here..." line, 1v1 at the very top), the end button moved up out
  of the bottom ~20% Shorts covers with the title / buttons (royale D_CY+440,
  1v1 end_y+220), the description says "here on YouTube" (Instagram gets
  the same caption, and its comments aren't read), and every other video's
  description gets `INVITE_LINE` before its hashtags when comment fights
  are on (`ball_crowd.invite`, in `_balls_make`).
- **Art looks (31 Oct):** Dean asked for new designs / 2D art on the 08:00
  videos, rotating, after research. Research: no study says one art style
  wins for ball videos (sources are mostly tool sellers); what holds is a
  bold, high-contrast first frame and YouTube's July 2026 rule against
  channels whose videos look like one template. A board of 8 mockups (neon,
  notebook, chalk, pixel, paper cut-out, blueprint, sticker pop, arcade);
  Dean said "do it" to the suggested set. `clipper/ball_looks.py`:
  `ARTS` neon / pixel / sticker / notebook / arcade, `recipe["art"]`,
  applied over each finished frame in `be.render` (`Look.apply`), so every
  kind gets it without its painter changing; recipes without `art` (and
  "neon") render exactly as before. pixel = 1/4 size, 5 levels per
  channel, NEAREST back up; arcade = brightness to green phosphor + glow +
  scanlines + vignette; sticker / notebook swap the painter's `bg` (the
  backdrop it draws on) for yellow stripes / lined paper and outline
  everything drawn on it (pixels > `FG_DIFF` 40 from `bg`, worked out at
  half size; cv2 dilate) in thick black / thin ink. Turning white to ink
  on the paper made white pictures black, so it's outlines only. Kinds:
  `KINDS` (every non-fight kind but Evolve; fights keep their arenas, 15:00
  is the comment fight); Hold the center skips sticker / notebook (its
  black hole is the backdrop's black). `_balls_make` picks one
  (`ball_looks.pick`: never the last made video's look,
  `_balls_last_art`) and sets `backdrop` "black" for pixel / sticker /
  notebook (a space nebula pixelates into blobs). ~40 ms a frame extra.
  Claude's last look is told the look is on purpose (`ball_review._ART_NOTES`),
  the report has an `art` field per video so the numbers can show which
  look keeps viewers, and cards show "🎨 <look>".
- **Empty league (1 Nov):** the first comment fights were "Bot 1 VS Bot 2"
  (`[crowd] read 0 comments on 35 videos`: nobody had commented yet). A
  swap to a normal video was tried and dropped: Dean wants the 15:00 one
  always a comment fight that says "comment to join the league". So the
  comment fights are "the league" on screen: `INVITE` / `CTA` read
  "Comment to join the league"; while bots hold spots the banner stays up
  for the whole fight (`_invite(keep=...)`, `_has_bots`), not just 4 s; a
  cast with no real person gets `EMPTY_HOOKS` ("The league is empty.
  Comment to join!") and the description says bots are holding the spots;
  a bot winner's line is "Comment to take its spot!". `ball_crowd.fetch`
  logs comment reads YouTube refused (403/404), so an access problem can't
  hide as "0 comments". It did right away: all 35 reads came back 403 --
  the channel token's `youtube.readonly` doesn't cover commentThreads.list
  (it wants `youtube.force-ssl`). So `fetch` reads with the public key
  `YOUTUBE_API_KEY` (no account permission needed for public comments),
  logs YouTube's reason per refused read ("403 commentsDisabled"...), and
  a refresh where every read was refused shows an error on the page
  instead of looking like "nobody commented". The same morning the 08:00 video was colour league
  fight #1 (Purple VS Red): the colour league (#142) is on for the duels
  the 08:00 mix draws; Dean can turn it off in the "🏆 Ball League" box.
- **Call-outs (1 Nov):** after "me vs levi" appeared under a comment fight,
  Dean asked: Claude reads the comments 5 h after the 15:00 fight (20:00
  SA, `BALLS_CALLOUT_AFTER_H`); a "me vs X" there gets that 1v1 made and
  posted right away; none -> nothing extra, 15:00 stays king of the hill.
  `ball_crowd.moderate` returns `challenge` (the name as written or
  "CHAMPION"; `challenge_in` regex without a key), kept on the person
  (`p["challenge"]`) until fought, so a later "lol" doesn't wipe it.
  `match_name` maps "levi" to "@Levi-k4z8j" (whole handle, handle minus its
  random tail, first part, or a 4+ letter prefix; several: latest
  commenter). `callouts` (oldest first; done = comment ids in made/planned
  call-out videos, or the pair fought since) and `callout_cast` (champion on
  the left when in it, then it's for the crown). App: `_balls_callout_due`
  in the tick (20:00-22:00, once per evening via `crowd.json`
  `callout_check`) -> `_balls_callout_check` (force-read, one video a night
  with `options.callout` and slot "<day>T20:00", posted by the normal post
  step). A call-out without the champion never moves the crown
  (`_balls_crowd_champ` skips it); its ending says "Wins the call-out!".
  Comment reads now include the replies YouTube sends with each thread (up
  to 5), since call-outs are often replies. Setting `crowd_callouts`
  (default on; page toggle + waiting list in "💬 Comment fights"). The
  Railway waker now also runs at 18:05 UTC: cron `5 6,7,8,13,18 * * *`.
  Fixed on the way: the duel's black-hole weapon crashed the render on the
  frame its life ran out (negative radius); `grow` is clamped at 0.
- **Anime cut + anime fighters (6 Nov):** the comment fights were Dropvolve's
  growth (subscribers up, Dean: "doing a lot better than" Caught On Stream),
  but the watch-through fell (1v1s 57% -> 48% stayed, the royale 21%). Dean
  wanted them cinematic, "anime style ... the final kill shot zooms in, a
  small cutscene". Researched (animation blogs, Sakurai's hit-stop column,
  fighting-game cut-ins: impact frames, hit-stop, speed lines, cut-ins, a
  held still on the finish, restraint), made a sandbox sample; he loved the
  VS intro, slow-mo and kill-cam. `clipper/ball_anime.py`: `render` (via
  `be.render` when `recipe["cut"] == "anime"`) runs the fight once to know
  the K.O. time and the first "last heart", then directs it: 0.9 s VS intro
  (diagonal panels in their colours, their fighters + comment lines, VS
  slam), hit-stop (4 frames + shake on 2+ heart hits), a red heartbeat
  vignette + "LAST HEART!", a kill-cam from `SLOW_LEAD` 0.75 s before the
  K.O. (frames held x3 "on threes", zoom to 1.85x on the two, speed lines,
  the winner's cut-in band), impact frames (`_impact`: inverted black/white
  silhouettes; the duel's own white K.O. flash is taken back out by
  `_unflash`), a 0.55 s freeze with a "K.O." stamp, the shatter at half
  speed while it zooms out; ~3.6 s longer. Sound (`mix`): the fight's sfx
  moved to their new times (pitched down in the slow-mo) + our numpy taiko
  beat (busier on the last heart), a heartbeat, a riser into 0.12 s of
  silence, a boom + "shing" on the K.O., three drum hits on the win -- no
  anime audio. Dean picked option A of three for the pictures: `face` draws
  an original anime fighter per channel id (hair / eyes / mouth / headband /
  marks; "fighter:<id>" in `ball_duel._pic`); `_balls_make` sets members'
  `avatar` and `cut` for crowd 1v1s when `crowd_anime` (default on; page
  toggle). The page shows the fighters (`GET /api/balls/crowd/avatar/{id}.png`).
  Fights without `cut` / with emoji characters draw byte for byte as before
  (hash-checked: two duels with audio + a royale). A 38 s video makes in
  ~3 min in the sandbox.
- **Anime arenas (6 Nov):** Dean saw six mockups behind a real fight ("I
  like all the anime arenas"); `clipper/ball_anime_arenas.py`: rooftop at
  dusk, dojo, cherry blossom night, bamboo forest, volcano, manga panel.
  `_balls_make` gives every anime-cut 1v1 `recipe["anime_arena"]`
  (`pick`: never the last made fight's, `_balls_last_anime_arena`) and
  forces `arena` "neon" (the ring's physics; ice/boxing would be boxes).
  `ball_anime.frames` swaps the painter's `bg` for `background(name)` (the
  arena + the clean duel's floor and ring, drawn once) and each frame for
  `animate` (petals falling, embers rising, light motes in bamboo / dust in
  the dojo; deterministic by seed + time). The white names sit on a deep
  shade at the top of every arena (dojo / manga panel needed more than the
  mockups). Impact frames on an arena find the shapes by difference from
  the background as the painter left it (`_painted_bg`: its K.O. flash and
  screen shake applied to the arena too; without that, skyline windows and
  manga dots showed up in the silhouettes). Card chip "⛩️ <arena>", and the
  report's `art` field carries the arena so the numbers can compare them.
- **Anime weapons + special move (7 Nov):** Dean picked eight from an idea
  board ("add the weapons"; he passed on redrawing the arenas as sketches).
  `ball_duel.ANIME_WEAPONS`: shuriken (3 stars in a fan, max 2 hearts),
  slashwave (energy slash, flies through, 2), clones (2 shadow copies of the
  ball chase the enemy, 1 each on touch, gone after 4 s), meteor (a target
  follows the enemy a step behind, lands at `METEOR_FALL` 1.1 s: 3 close / 1
  near), kunai (chain: hooks for 1, yanks them in, a kick for 1 more, "YOINK!"),
  dragon (homing fire dragon, 2), spikes (a line of earth spikes along the
  aim, 2 + thrown). Special move (`recipe["special"]`): the first ball down
  to one heart stops, powers up `SPECIAL_CHARGE` 0.7 s (aura) and fires a
  beam (`SPECIAL_DMG` 3); once a fight. `anime_arsenal(recipe)` (own rng
  `anime-weapons-<seed>`): `arsenal` 3, 3 classics + 4 newer + 4 anime
  weapons, special on; `_balls_make` calls it for every anime-cut comment
  fight. `ball_anime` shows a "SPECIAL MOVE!" cut-in band while it powers up
  (frames held x2, its sound slowed to match), and uses that band instead of
  the plain winner band when the special is the finisher. Numbers on 120
  seeds: good seeds 26 (was ~4 in 80 without), special in ~3 of 4 fights and
  the finisher in ~1 of 4, median fight 28.7 s. Older recipes (arsenal 2 or
  none) simulate and draw byte for byte as before (hash-checked: 4 duels with
  audio, 2 comment fights, a tournament). The meteor zone draws on its own
  layer: `ImageDraw` on the painter's RGBA frame replaces pixels instead of
  blending, so a see-through fill there comes out solid.
- **Special bar (7 Nov):** Dean asked for "a bar at the top that shows how
  far the player is from being able to use the special move, like an ult
  bar". New anime fights get `recipe["special"] = "meter"`: each fighter's
  bar (`DuelPainter.ult`, under the health bar, gold, glides up, flashes
  "SPECIAL!" while powering up, "SPECIAL USED" after) fills a point per
  heart they lose (`SPECIAL_DEALT` 0: dealing damage doesn't charge it, so
  it stays a comeback move); at `SPECIAL_FULL` 6 the special fires, once per
  fighter, for `SPECIAL_METER_DMG` 2. Tuned on 120 seeds: with both fighters
  getting a 3-heart special, fights fell to a ~20 s median and 12 good
  seeds; this setting gives 21 good, ~27 s median, a special in nearly every
  fight and the finisher in ~1 of 5. `special: True` (the videos made
  earlier on 7 Nov) keeps the first-to-the-last-heart rule and 3 hearts
  (hash-checked, as are older duels / comment fights / tournaments).
- **Three comment fights a day (6 Nov):** "it's getting a lot of traction of
  people wanting battles": Dean asked for the morning, afternoon and evening
  videos to all be 1v1s against people who want one. `crowd_slots`
  (default 08:00 / 15:00 / 20:00; replaces the single `crowd_slot`, which
  only still sets the old evening call-out check) are posting times too
  (`_balls_slot_times` adds them). Each is made **just in time**: the tick's
  step 1a plans a crowd slot from `BALLS_CROWD_SOON_MIN` 25 min before to
  `BALLS_CROWD_LATE_H` 2 h after it, so the waker (08:05 / 15:05 / 20:05)
  makes it with the comments up to then and the post step puts it up a few
  minutes later. `_balls_taken_slots` now keeps a posted video's own slot
  (an at-once post's `publish_at_ts` is its upload minute), else step 1a
  would make a second fight for it. Casting (`_balls_crowd_cast`): the
  oldest call-out waiting, else champion VS the next person; `wants`
  (Claude's new `wants_fight`, or the `_WANTS` word list: "put me in",
  "1v1 me", "me vs"...) puts those who asked first, in `waiting` and
  `returning`. Always 1v1s: the 16-ball royale was first limited to more
  than 10 people waiting, then (7 Nov) taken out of the comment fights
  ("just too confusing"; it kept 21% vs ~50% for 1v1s) -- `_balls_crowd_cast`
  calls `cast(royale=False)`; the `crowd_royale` setting and page toggle
  are gone. `ball_crowd`'s royale code stays (old videos, manual Makes). The separate 20:00 call-out check stands
  down when its time is a fight (`_balls_callout_time`). Page: three
  24-hour time menus (type=time showed "03:00" for 15:00 on a phone) and
  the royale toggle. 3 uploads a YouTube day (15:00, 20:00, next 08:00),
  under `BALLS_UPLOADS_PER_DAY` 4.
- **Only posted / scheduled fights hold people (6 Nov):** right after the
  three-fights deploy Dean pressed Remake upcoming, which also re-made his
  hand-made comment fights from 31 Oct / 1 Nov (no slot, never posted); the
  first became a royale of 13 new commenters, who then counted as "been in
  a fight" and would have been skipped at 20:00. `_balls_crowd_videos` (used
  for who's been in, the crown, done call-outs) now only counts fights on
  YouTube or with a slot that can still post (`_balls_slot_live`: ahead,
  or under 3 h late) -- that royale had a slot from days before, which
  another video had posted in.
- **Names in other scripts + passed slots (7 Nov):** after a Remake, a
  comment fight showed "@КемеровскийМаппер" as boxes: the bundled fonts are
  Latin-only subsets (~230 glyphs). `ball_crowd.screen_name` spells
  Cyrillic / Greek in Latin letters on screen ("@KemerovskiyMapper"), drops
  what the fonts can't draw (CJK, emoji), and falls back to
  "@player-<last 4 of channel id>" when too little is left; `drawable`
  compares a glyph's mask with the missing-glyph box in every bundled font.
  `apply` puts the screen names in `players` and the hook, and keeps the
  names as written in `recipe["title_hook"]` (only set when they differ), which
  `publish_text` uses for the YouTube title. `shown_quote` leaves a comment
  line off the screen when its words are in such a script, and strips emoji.
  Latin-name fights are unchanged (hash-checked). The same Remake left old
  hand-made fights with slots from October: their cards said "the autopilot
  uploads it for Wed 21 Oct"; now they say the posting time has passed
  (`slotGone`, same 3 h window as `_balls_slot_live`), and Remake leaves
  such videos alone (`remake["past"]`, shown as "🕰 N left as they are"):
  remaking them only cost renders, since they never post by themselves.
  The people in such a missed fight were already back in the queue (only
  posted / live-slot fights hold people), but a missed call-out video still
  marked its "me vs X" as done; `_balls_callouts_done` now skips videos whose
  time passed without posting, so that call-out gets made again. Dean also
  asked to restore the people from the 16-ball royales: `_balls_crowd_used`
  no longer counts royale fights, so those commenters are waiting for a 1v1
  again (the crown still follows the last fight's winner).
- **Page tabs (7 Nov):** Dean had to scroll too far on /ball-evolution. The
  sections now sit under a sticky row of five tabs (`.ptabs`, `showTab`):
  🎞 Videos (Make + Your videos, moved up next to Make), 💬 Fights (comment
  fights + Ball League), 📅 Posting, 🖼 Packs (picture packs + songs), 🧠
  Stats (learning). Each `.section` carries `data-tab`; the tab is kept in
  the address (`#fights`, `hashchange`) and in localStorage. The long
  explanations sit in "ℹ️ How it works" `details.more`, and the subtitle is
  one line. Only layout and the tab script changed; every id the page's
  script uses is the same.
- **Drop videos + one comment fight a day (7 Nov):** Dean: the comment
  fights do well but shouldn't be everything; "Every escape adds 3 balls"
  (box, sticker look) "really did well", ~80% retention. The 7 Nov report
  agreed: that video 76.8% average watched, box in arcade 68.7%, box plain
  63.5%, channel middle 69.3% (zen "Only one makes it out" 80.2%, 14.8k
  views). Now: `crowd_slots` ["15:00"] (one comment fight a day) and
  `slots` ["08:00", "20:00"] are drop videos: `settings["drop"]` (default
  on) makes every non-fight autopilot slot take `_balls_drop_kind`, the next
  of `BALLS_DROP_CYCLE` (box, escape, box, zen, box, escape, zen: box 3 in 7,
  an odd length so the morning isn't always box), skipping the learned mix
  and BALLS_DEBUT, in `BALLS_DROP_ART` "sticker" (`_balls_make`). Jaws was
  tried in the sticker look and its trails became a tangle, so it's out.
  `_balls_drop_plan_once` put the new times on the live settings once
  (`drop_plan_7nov`); later changes on the page stick. The evening call-out
  check stands down when its time is a posting slot (20:00 is a drop video):
  the 15:00 fight takes the oldest call-out first. Learning still runs and
  writes the report; the Stats tab says the mix is only shown for now.
  Same evening Dean asked for "a second look that is similar":
  `ball_looks` "comic" (Comic dots) is the sticker treatment (thick black
  outlines, `OUTLINED`) on a sky-blue background of lighter halftone dots
  (picked over pink stripes and mint checks from a 3-way mockup); the drop
  videos take turns between `BALLS_DROP_ARTS` sticker and comic (the one
  `_balls_last_art` didn't have). Center skips it like sticker; Claude's
  last look is told it's on purpose. The sticker look draws exactly as
  before (checked).
- **Box shapes (9 Nov):** Dean asked for "other designs like the box, same
  art style, a bit different". `recipe["shape"]` for `box`
  (`ball_arenas.B_SHAPES`): square (the old box; no shape = square, byte for
  byte as before, hash-checked), circle, hexagon, funnel, heart, pegs (the
  square with staggered peg rows) and diamond. Each is a polyline from one
  side of the hole round to the other (`box_outline`) inside the square's
  footprint, so the header and counter stay put. A ball is out when its
  centre leaves the shape (a half-size polygon mask), and the live cap and
  `B_FULL` scale with the shape's area. The heart and diamond drain through
  their tip, so their hole is `B_SMALL_HOLE` 100 (with 140 the heart was
  over in ~18 s); runs end ~25-48 s. A spinning box was tried and dropped:
  one ball rode the turning walls and hardly ever fell out.
  `_balls_pick_shape`: box videos take the shape used longest ago (old ones
  count as square). Cards show the shape chip.
- **Fight arsenal 4 (10 Nov):** every anime-cut comment fight now gets `ball_duel.anime_arsenal2` (arsenal 4): 3
  classics + 3 newer + 2 anime + 4 of `ANIME2_WEAPONS` (flash step,
  talismans, sword rain, frost nova, thunder, gravity) and a special of each
  fighter's own (`recipe["specials"]` from `SPECIALS`: beam, rush "Thousand
  Cuts", orb, dragons, domain; named on the cut-in via `SPECIAL_LABELS`).
  Effects follow wind-up -> bright peak -> fade, and show the danger zone
  first. New anime arenas: shrine, snowpeak, neonrain, moon. Older fights
  hash-identical. 60 seeds: every new weapon and special used, median
  27 s, 24 good seeds. `_balls_make` calls `anime_arsenal2` (was
  `anime_arsenal`). A "3D look" was pitched (pre-rendered 3D sprites from
  Dean's 3D-Model repo, and/or fake-3D in Pillow: tilted ring, shadows,
  floor reflection, glow, ~+1-1.5 min a fight); Dean paused it for now.
- **Four a day (7 Nov):** Dean asked for 4 videos a day, 2 fights + 2
  drops: comment fights at 12:00 and 20:00 (`crowd_slots`), drop videos at
  08:00 and 15:00 (`slots`), put on the live settings once by
  `_balls_drop_plan_once` (flag `four_a_day_7nov`; page changes stick). The
  Railway waker runs at 08:05, 09:05, 10:05, 12:05, 15:05 and 20:05 SA
  (cron `5 6,7,8,10,13,18 * * *` UTC). 12:00, 15:00, 20:00 and the next
  08:00 fall in one YouTube quota day (it resets 10:00 SA in PST), so the
  four uploads use exactly `BALLS_UPLOADS_PER_DAY` 4: a manual "Post now"
  on top would push a slot to the next quota day. The call-out check stands
  down (20:00 is a fight, which takes the oldest call-out first).
- **Meme sounds (9 Nov):** the yellow sticker box ("How fast does it fill
  up?", 16.6k views, 109% average watched, brought subs) works on the fill
  plus the cursed meow going deeper. Dean asked for more sounds like it.
  `ball_sounds.MEMES`: demon meow (growl + an octave below + cave echo, to
  6x slower), deep quack, "huh?", "bruh", goat bleat, bonk, boing -- all
  synthesised in numpy (formant voices like the meow, no recordings, nothing
  to claim). `meme_track` makes each one slower and deeper by the VIDEO's
  progress (time / last hit, so the deepest lands when it's full; the old
  meow bottoms out after ~60 bounces), with wider gaps as they lengthen.
  Formants drop less than the pitch on the deepest ones and every one is
  low-passed as it slows, so it stays audible on a phone speaker (checked:
  >= ~30% of the energy above 250 Hz at the deepest). `_balls_sound` gives
  `BALLS_MEME_KINDS` (the meow kinds + Escape, via `be.mix_audio` on the
  ball hits) `_balls_pick_meme`: the sound used longest ago, the cursed meow
  included. Make's song menu has "sfx:<kind>" choices to test one. Old
  recipes (meow / knock / phonk / none) sound exactly as before.
- **Colour cast back in the league (10 Nov, from the research):** the
  colour duels were still the best fights (Royal Purple VS Cherry Red
  15.4k, median 6.2k, 85% watched), and the fastest-growing ball channels
  grow on a fixed cast of named characters (SEEDPIT's Seed and Kevin:
  14 subs in Aug, 155k by 10 Nov). Dean had moved the league to brands on
  1 Nov ("nobody relates to colours"), so both now run side by side as a
  test: with `settings["league_colours"]` (default on; page toggle in the
  Ball League box) every other league fight is category "colours"
  (`ball_league.COLOUR_CAST`, the 8 duel colours with their faces, own
  champion and records, `next_cat(colours=True)`), first fight the Royal
  Purple VS Cherry Red rematch as "part 2". A pair that fought before is a
  rivalry with a number (`RIVAL_HOOKS`, `league["part"]`, pill "COLOURS ·
  PART 3"). The report's `duel:colours` / `duel:brands` compares them.
  With the toggle off the brand league runs exactly as before.
- **Loop ending + intro test (10 Nov, from the research):** the duel and
  zen hits lost 25-40% of viewers in the last 5-10% (they swipe once the
  result shows); the box, whose end runs back into its start, kept 106%.
  New recipes of `BALLS_LOOP_KINDS` (duel, zen, shrink, escape, spikes,
  center, jaws, spiral) and comment 1v1s carry `recipe["loop"]`:
  `be.loop_phase` blends the last `LOOP_FADE` 0.45 s (of the usual 1.8 s
  after the result, `LOOP_HOLD`; shorter cut into the league's "KEEPS THE
  BELT" line) into the video's own first frame, so the Shorts replay
  carries on. Unproven: it's a test, read it in the report's `variant`. Comment fights' stayed
  % fell to 33-39% with the anime cut, so anime fights alternate
  `recipe["intro"]` "none" (straight into the fight; `ball_anime.frames`
  skips the VS card and its sounds) / "vs" (`_balls_last_anime_intro`).
  The report's video lines carry `variant` ("anime, no intro", "loop
  end"...) to compare them. Recipes without the fields render as before.
- **Research plan (10 Nov):** Dean asked for strong research on the
  channel (3 agents: its own numbers, YouTube's Shorts rules, the big
  ball-sim channels) and then "build all this". The numbers (report run 10
  Nov, Studio 28 days to 9 Nov): the middle video sits at 1.4-2k every
  week; growth is a few hits, all drop videos or colour duels of 33-45 s
  with 62%+ stayed or 75%+ average watched; comment fights 0 of 11 broke
  out and their stayed fell fight by fight (57 -> 33%, lowest on the anime
  cut); 16-ball fights 23-36% stayed; duel / zen hits lose 25-40% of
  viewers in the last 5-10% (they leave once the result shows), the box
  loops (106%). So: `_balls_drop_plan_once` (flag `research_plan_10nov`)
  puts one comment fight (12:00) and three drop videos (08:00, 15:00,
  20:00) on the live settings; `BALLS_DROP_CYCLE` is box 3, duel 3, zen 2,
  shrink 1, escape 1 in 10 (duels are league fights in their own arenas:
  drop art looks only go on `ball_looks.KINDS`); titles rotate
  (`be.MORE_HOOKS` / `fresh_hook`: not a hook the kind's last 6 videos
  used); `ball_learn.MIN_AGE_H` is 120 (the report's 48 h views read 1,025
  for the 25.7k box). YouTube Analytics runs ~2 days behind, so judge any
  change on day 5+.
- **Weekly compilation + playlists (10 Nov, from the research):** Shorts
  pay ~$0.02-0.30 per 1,000 views and the Shorts route into the Partner
  Program needs 10M views in 90 days (20M for new applicants from 1 Feb
  2027); the other route is 4,000 long-form watch hours, which the big
  ball channels earn with compilations. `clipper/ball_compilation.py`:
  every Sunday from 20:01 SA (the 20:05 wake-up posts the 20:00 video,
  then the same tick, step 4) the week's posted videos still on disk are
  joined with ffmpeg's concat demuxer, no re-encode (same 1080x1920 H.264
  + AAC; one veryfast re-encode only if that fails), newest first up to
  14 min (unverified channels can't upload over 15), and uploaded public as
  a regular video (`is_short=False`, category 24) with a chapter per video.
  One extra upload a week on top of `BALLS_UPLOADS_PER_DAY`. Store
  `BASE_DIR/_balls/compilations.json`; `BALLS_KEEP_DAYS` is 8 (was 3) so
  the week's mp4s are still there; `settings["compilation"]` (default on),
  "📼 Make one from the last 7 days now" (`POST /api/balls/compilation`).
  Playlists (`clipper/ball_playlists.py`): every upload goes into its
  series' playlist (box / Ball League / comment fights / spike rings / the
  rest / weekly), made on first use, ids in `settings["playlists"]`;
  needs the `youtube.force-ssl` scope, which the balls login now asks for
  (`youtube_oauth.build_authorize_url(extra_scopes)`, only for that
  profile): until Dean reconnects, `can_use` is false and nothing changes.
  50 units per call. A failure never fails the upload.
  11 Nov: after Dean reconnected, both uploads' adds came back 409 (the
  add ran seconds after the upload, while YouTube was still processing)
  and the playlists stayed empty; the ids of the playlists made just
  before were lost too. Now nothing is added at upload: the tick's step
  3b (`_balls_playlist_sync`, a thread) files posted videos and
  compilations at least `BALLS_PLAYLIST_AFTER` 15 min old, oldest first,
  up to `BALLS_PLAYLIST_PER_DAY` 20 a day (so the older videos go in over
  a few days), a failure waits an hour, after `BALLS_PLAYLIST_TRIES` 3 it's
  left out (`youtube.playlist` / `playlist_fails` / `playlist_tried`). A
  series reuses the channel's playlist with its title (`ball_playlists.find`,
  1 unit) before making one, and ids are saved even when the add fails.
  Errors log YouTube's reason on one line.
- **First compilation's claims (15 Nov):** the first weekly compilation
  (13:29, 10-15 Nov) got two Content ID claims from AbsoluteSound ("Epic
  Phonk Music", "Hard Phonk - Phonk Music": songs from Dean's song box on
  a growing-ball video): "no impact", but "potential earning limitation".
  The Shorts playing those songs are likely claimed too. Not monetized yet,
  so nothing is lost now. Dean: leave it until the channel is monetized,
  THEN leave song videos (`recipe["bounce_sound"] == "song"`) out of
  `_balls_compile_items` and swap those songs for YouTube Audio Library /
  NCS ones. Bring it up when monetization comes.
- **Brand packs on drop videos (11 Nov):** an evaluation of the 11 Nov
  report found every drop-video hit (boxes 23.7k / 16.2k, spike ring 14.9k)
  had a brand pack (apps / phones / gaming) and the deepening meow, while
  the same kinds with flag or cursed packs stayed at 1-1.7k (~8 videos: a
  strong lead, not proof). Autopilot drop videos (`BALLS_DROP_CYCLE` kinds,
  duels have no pack) now take `ball_packs.next_brand()` (the 5 `logos_`
  packs, unused first, then used longest ago) before the usual order,
  except `BALLS_OTHER_PACK_SHARE` 0.2 (seeded by video id) that keep the
  old order, so the channel doesn't turn into one template and the
  comparison stays readable. A pack picked in Make, then Dean's own unused
  uploads, still come first.
- **Back to the hit recipe (12 Nov):** Dean felt the new videos did worse.
  Two agents (live vidIQ numbers + a code review with test renders) found
  it was too early to judge the views (n=5, all under 26 h), but that the
  9-11 Nov rotations kept the hits' recipe off the channel, plus a bug:
  (1) `BoxSim._on_wall` stopped recording bounces at 4,000 hits; curved /
  pegged shapes reach that seconds before "full", so the meow went silent
  before the climax (circle 7 s, heart 14 s). Shaped boxes now record one
  hit per `B_HIT_GAP` 0.02 s, to the end; the square is unchanged. (2)
  `_balls_pick_shape` gave every new shape a turn before the square (all
  box hits were square): now the square `BALLS_SQUARE_SHARE` 0.75 (seeded
  by video id), the other shapes take turns in the rest. (3) The meme
  rotation gave the cursed meow 1 video in 8 (every box / zen hit had it):
  now meow `BALLS_MEOW_SHARE` 0.75, the other memes in turn the rest;
  Escape is out of `BALLS_MEME_KINDS` (back to its ball sounds). (4)
  `BALLS_BEST_HOOKS`: the hits' titles ("How fast does it fill up?",
  "Every escape adds 3 balls", "Only one makes it out") 2 in 3
  (`BALLS_BEST_HOOK_SHARE`), `fresh_hook` the rest. (5) Brand packs: the
  29.4k box and the 12.1k zen had flag packs, so `BALLS_OTHER_PACK_SHARE`
  is 0.5 (the 11 Nov "brands win" read was wrong). (6) Colour-league fights
  are forced onto the neon arena (the hits were neon; the first one drew
  the notebook and got 4 likes on 1k views).
- **Plan for 100k views (16 Nov):** Dean asked for a plan to get a video
  past 100k. The hits (boxes 20-30k) win on rewatches (103-109% average
  watched) but only ~52% stay past the first second (100k Shorts in the
  niche keep 70-90%); their first frames showed one small ball in an empty
  box, and the first ball got out after a median ~6 s (up to 15 s; the
  escape ring's ~5 s). (1) Hot start (`recipe["hot_start"]`, on
  `BALLS_HOT_SHARE` 0.75 of autopilot drop videos of `BALLS_HOT_KINDS` box /
  zen / shrink / escape, seeded by video id): `be.render` simulates from 0
  (painter too, so trails build up) but writes nothing before
  `be.hot_start_at` = `HOT_LEAD` 0.6 s before the first new ball (at least
  `HOT_MIN` 0.6 s; the video keeps >= `HOT_KEEP` 20 s), trims the audio to
  match, and lays the hook big (`hook_card`: Inter Black, white, thick black
  outline, upper arena) over the first `HOT_CARD` 1.2 s, fading in 0.35 s.
  `info["hot_start_at"]`; report variant "hot start". Recipes without it
  render byte for byte as before (checked). (2) Comment fights every other
  day (`crowd_other_day`, default on, Fights tab toggle; `_balls_crowd_day`:
  even day ordinals): on the other days the 12:00 slot is a drop video.
  `BALLS_DROP_CYCLE`: escape's place went to zen (box 3, duel 3, zen 3,
  shrink 1). Next steps pitched, not built: sequels of a video past 10k,
  and a "pick one before it ends" line for comments.
- **Feed stopped + more variety (16 Nov):** from ~12:00 SA on 16 Nov
  Studio's Realtime went flat for every video, old hits included (new ones
  1-2 views in hours, public, no notices). Likely YouTube judging the
  channel as one template: a week of near-identical boxes / rings under the
  same few titles ("How fast does it fill up?" x4, partly from
  `BALLS_BEST_HOOKS`). Dean paused the autopilot and asked for: (1) titles
  that never repeat: box / zen / shrink / escape / spikes take
  `be.unique_hook` (the kind's hooks + `TITLE_TEMPLATES`, some naming the
  pack's pictures via `PACK_NOUNS`, "How fast do phone brands fill the
  box?"), never one of the channel's last `BALLS_TITLE_MEMORY` 40 titles;
  `BALLS_BEST_HOOKS` is no longer used. (2) 3 a day
  (`_balls_drop_plan_once` flag `three_a_day_16nov`): drop videos 08:00
  and 20:00, 15:00 a comment fight every other day and a drop video on the
  rest. (3) `BALLS_DROP_CYCLE` box 2 in 10, never two in a row, spikes
  back in (checked in the comic look).
- **Ring fill + sorting race (17 Nov):** two kinds from reels Dean sent,
  both `NO_PACK`, 2 in 12 each of `BALLS_DROP_CYCLE` (escape made room).
  `clipper/ball_ringfill.py` (`format: "ringfill"`, "Will it fill the
  whole circle?", 230K-like reel): a hollow circle bounces in a big one
  (`F_R0` 505) and grows each bounce (+15% of the space left, eased in over
  ~0.15 s so it swells, `F_EASE`); when it fills the space it locks in as a
  ring (`F_BAND` 16% of that radius) with a flash, and a new small one starts
  in the middle, faster each round, until a circle under `F_LAST` 52 px is
  the last: it fills the centre itself (Dean: the first sample's last round
  filled by itself). Dean's notes: the growing circle, not a band per
  bounce; bigger, smoother; no music -- `music_track` is sound effects only
  (tap per bounce, deeper as it grows; thump + whoosh per lock). 4
  palettes, hooks in `TITLE_TEMPLATES["ringfill"]` (never repeat). ~27 s.
  `clipper/ball_sortrace.py` (`format: "sortrace"`, "Who unscrambles it
  first?"): 128x128 pixels of a picture scrambled the same way twice, two
  algorithms put them back side by side; every comparison and every move is
  one step at the same rate for both (fair), only close pairs race (`PAIRS`
  quick/merge, heap/comb; who wins changes by seed), `ok` = finish gap
  0.15-2.5 s. Pictures (`picture_for`, store `BASE_DIR/_balls/pictures/`):
  public-domain paintings + animal photos from Openverse (CC0/PDM only, a
  painting's title words must match), the one used longest ago, credited
  in the description; bundled CC0 cat / coffee (`clipper/assets/pictures`)
  when nothing downloads. Dean liked the cat picture in the sample. Sound:
  a tone per frame per side pitched by the pixel moved + a sweep at the
  finish (ours, numpy). Openverse is blocked in the sandbox: tested with a
  fake `requests`. Its titles skip the channel's recent ones (`name_hook(avoid=)`).
  `_balls_drop_kind` now counts drop slots one by one from
  `BALLS_DROP_EPOCH` (1 Nov), so the cycle runs in order across days with 2
  or 3 drop videos (the old ordinal x len put a kind back to back).
- **One-week check + restart (18 Nov):** the 10 Nov changes worked: median
  views per video 1.8k (3-10 Nov) -> 6.4k (11-15 Nov), 3k+ hits 6 -> 12 of
  fewer videos, subscribers ~100 -> ~300. Loop end: 74% vs 68% average
  watched (n=7). Colour fights beat brand fights, but "round 2" rematches
  flopped (1.2k, 9 views vs 11k for a new pair). So: (1) no rematches in the
  league -- `next_match` gives the champion someone it hasn't fought
  (`unmet`), the REMATCH tag isn't picked any more; (2) anime comment fights
  always `intro` "none" (45% stayed vs 37% with the VS card); (3) the
  newest drop kinds go out first after a restart: `BALLS_DROP_DEBUT`
  (ringfill 1, sortrace 1 since `BALLS_DROP_DEBUT_SINCE`, 18 Nov) via
  `_balls_debut_kind(videos, debut, since)` -- Dean said they "came in only
  later". On 18 Nov the 08:00 video didn't post: "Connect the Ball
  Evolution YouTube channel first" -- the balls token, last connected 11
  Nov for the playlist scope, stopped working 7 days later, the lifetime of
  refresh tokens for a Google OAuth app in "Testing". Dean reconnected and
  posted it by hand; told him to publish the OAuth app (Google Cloud
  console -> OAuth consent screen -> Publish app) so it stops expiring.
- **Question formats + auto remake (20 Nov):** research (our 85 videos:
  hits cap at ~31k, box P(>=10k) 58%, zen 83%, comment fights 0 of 23
  over 3k; niche 1M+ videos all pose one question with a moment of truth:
  "Will they all hit the same point?" 21M, "+3 balls after each escape
  until my computer can't handle it" 15.5M on Instagram, "Pick one, no
  switching" races 15.7M with 15k comments). Dean: "start getting the
  right videos uploaded". (1) **Crash box** (`recipe["crash"]`,
  ball_arenas `BoxSim` / `BoxPainter.crash_frame`): the square box fills
  like `fill`, an FPS meter drops as it fills (`BoxSim.lag`: count on its
  way to `B_TARGET` + how full) and the picture stutters (only every k-th
  frame is new), then at full it freezes, glitches `B_CRASH_GLITCH` 0.7 s
  and shows a generic "ball_sim.exe -- Not responding" box + "CRASHED AT N
  BALLS" for the rest of `B_CRASH_HOLD` 2.6 s; sound stops at the freeze,
  then a buzz + error beep (`crash_track`, numpy, via `be.mix_audio`).
  Titles `TITLE_TEMPLATES["boxcrash"]`. `_balls_box_crash`: the first
  `BALLS_CRASH_FIRST` 2 box videos since `BALLS_CRASH_SINCE` are crash
  boxes, then `BALLS_CRASH_SHARE` 0.5. Boxes without it are byte for byte
  as before (hash-checked frames + events + audio). ~5 min to make a 38 s
  video. (2) Comment fights once a week: `crowd_every` (1 / 2 / 7 days;
  7 = Sundays, ordinal % 7), wins over `crowd_other_day`; plan-once flag
  `question_plan_20nov`; page select "How often". (3) **Auto remake:**
  `BALLS_LOOK_VERSION` in `webapp/main.py`; the tick's `_balls_auto_remake`
  runs the Remake-upcoming path (`_balls_remake_upcoming`) once when the
  saved `look_version` differs, logs "[autopilot] new look (...)". Dean
  (20 Nov): "I don't have to go press a button because I forget". **Bump
  `BALLS_LOOK_VERSION` in every PR that changes what the ball videos are or
  look like** (new kind, rotation, look); leave it for small fixes, since
  every bump re-makes all made upcoming videos (Railway CPU).
  (4) **Territory war** (`clipper/ball_territory.py`, `format:
  "territory"`, NO_PACK, "Which country owns the map?"): 2-4 flag teams on
  a tile grid; each team's ball flips enemy tiles it hits (digs 3 tiles
  before bouncing, up to 14 by the deadline -- plain Pong-wars barely
  moved), "+1" balls and "BOOM!" bombs from ~3 s, a team under 4% is out,
  the most tiles at the deadline (26-32 s) wins and floods the map; live
  share bar + "NEW LEADER". ok = enough lead changes, a late or comeback
  winner, `max_gap` <= 12 s (~1 seed in 4). ~1 min to make a 30 s video.
  (5) **Maze race** (`clipper/ball_mazerace.py`, `format: "mazerace"`,
  NO_PACK, "Pick one before it starts"): 4-5 flag balls race through a
  per-seed 7x9 neon maze to a trophy in the middle at a steady speed,
  each taking a wrong branch at half the junctions; live standings, "X
  TAKES THE LEAD!", "X WINS!". ok = 3+ lead changes and the halftime
  leader loses (~1 in 9; `pick_seed` tries 96). ~1 min a video. Both built
  by subagents from Dean's go-ahead, with no art looks / hot start / loop.
  Rotation `BALLS_DROP_CYCLE` (20 slots): box 4, zen 3, territory 3, maze
  race 3, ringfill 2, duel 2, shrink, spikes, sortrace 1.
  `BALLS_DROP_DEBUT` box (a crash box) / mazerace / territory 1 each since
  20 Nov, so the remake after the deploy makes those first.
  **Maze AIs (20 Nov):** Dean wanted the maze race sold as a trained ML
  model "even though it isn't"; told him that would mislead viewers and
  made it true instead. `ball_mazerace.ai_recipe` (own rng, called for
  every maze race in `_balls_make`): each racer is a tabular Q-learning
  agent (`train`: cell = state, next cell = action, -1 a move, +50 at the
  trophy, alpha 0.5, gamma 0.9, epsilon 0.3) trained on that seed's maze
  for its own number of runs (`AI_RUNS` 10/20/40/80/160, shown as "AI · N
  runs" under each flag); at a junction it takes its best-rated move
  (`_ai_junction`, ties = a guess) and follows a wrong one up to 3 cells.
  Junction accuracy ~39% at 10 runs to ~89% at 160; on 80 races the
  most-trained won 27, then 21 / 18 / 11 / 3. Races are shorter (15-21 s),
  so `good_end` is 14-34 for `ai` recipes and `pick_seed` tries 160 (~1
  seed in 13 is `ok`). `AI_HOOKS`, honest description ("small AI
  (Q-learning) that practised this exact maze..."). Training takes
  milliseconds. Recipes without `ai` race as before.
  First live crash box: Claude's last look said "the final picture is
  covered by the crash dialog" and remade it. `ball_review` now adds
  `_CRASH_NOTE` for crash recipes and takes its last frame 0.3 s before
  the crash instead of 1.2 s after.
- **Comment fights off (22 Nov):** Dean: "remove the comment battles".
  `_balls_drop_plan_once` (flag `no_crowd_22nov`) sets `crowd` and
  `crowd_callouts` off on the live settings and adds the fight times to
  `slots`, so 08:00 / 15:00 / 20:00 are all drop videos; the invite line
  under descriptions goes with `crowd`. The code stays (Fights tab can
  turn it back on).
- **Satisfying sounds (23 Nov):** Dean found likes dropping and asked to
  "lose the meow" for satisfying sounds; of 8 numpy samples he kept all but
  the water drop. `ball_sounds.SATISFY` (crunch, marble, bubble, thock,
  wood, ice, sand = crunch + a growing pour bed), `satisfy_hit` /
  `satisfy_track` (one hit per bounce, `SATISFY_GAP` 0.012 s, each softer
  as hits pile up; 24 takes per video), reached through `track()` like the
  memes. `_balls_pick_meme` now rotates only these (the one used longest
  ago) on the former meow kinds; the meow and meme voices stay in Make's
  sound menu. `BALLS_LOOK_VERSION` bumped.
- **Satisfying pivot (23 Nov):** Dean: likes dropping, "pivot more to
  satisfying videos"; the 23 Nov report backed it (box median 16.3k, ring
  fill 14.9k, zen 10.6k, every other kind 1.1-3.6k). (1) **Overflow bowl**
  (`clipper/ball_overflow.py`, `format: "overflow"`, NO_PACK, built by a
  subagent from Instagram reel screenshots Dean sent -- theballrace's "Will
  It Overflow? every hit splits a ball", 1.5M likes): a round bowl open at
  the top, a V floor of two plates, a ruler-marked paddle swinging from the
  hub; every paddle hit splits a ball (throttled later: <= 1.9·live^0.6
  splits/s, `VMAX` 720 px/s so piles don't squirt out), ~1.5-2k balls, ends
  "OVERFLOW!" when `SPILL_N` balls leave over the rim with the bowl full;
  22-32 s, 24/24 seeds ok, ~1 min to make; its own crunch + sand-pour
  `music_track`; titles `TITLE_TEMPLATES["overflow"]`. (2) **Burst box**
  (`recipe["burst"]`, every non-crash box from now): at full `BoxSim._burst`
  removes the walls, kicks every ball outward, the walls fly off as pieces
  (`shards`, drawn by `BoxPainter`), a white flash, ending "IT BURST!" /
  "IT BROKE!" / "TOO FULL!"; `B_BURST_HOLD` 2.6 s; Claude's last look gets
  `_BURST_NOTE`. (3) No level-up sound: `recipe["quiet_unlock"]` (every new
  make) skips the "unlock" chime and "fanfare" in `be.mix_audio`. (4)
  `BALLS_DROP_CYCLE` 20 slots: box 5, overflow 4, zen 3, ring fill 3,
  shrink 2, spikes, territory, maze race 1; duels and sorting race out;
  `BALLS_DROP_DEBUT` box 1 since 23 Nov. Rebuilt per Dean's notes (still circle, balls keep
  bouncing at a steady speed with no gravity, a ball only splits when
  squished between the paddle and a plate; the rim's tiles shatter at the
  end) and approved 23 Nov ("it looks good"). Five looks
  (`ball_overflow.STYLES`, `recipe["style"]` from its own rng
  `overflow-style-<seed>`): candy (yellow, black outlines), neon, ocean,
  paper, slate (the first design; a recipe without `style` draws byte for
  byte as before). `BALLS_DROP_CYCLE` 20 slots: box 5, overflow 4, ring
  fill 4, zen 4, shrink / spikes / maze race 1 (territory out);
  `BALLS_DROP_DEBUT` overflow 1. Old boxes and every
  recipe without the new fields are byte for byte as before (hash-checked).
- **Squish machines (23 Nov):** Dean liked the overflow bowl and picked
  three more from a board of six drawings (press, gears, syringe;
  rolling pin, pac-man jaws and hourglass were the other three).
  `clipper/ball_squish.py` (`format` "press" / "gears" / "syringe",
  NO_PACK; `SquishSim` / `SquishPainter` subclass the overflow bowl's sim
  and painter, so the ball splat, the crunch sound and the five `STYLES`
  looks are shared; `recipe["style"]` from rng `squish-style-<seed>`).
  Same rule: steady bouncing, no gravity, a ball caught where the machine
  pinches pops out as two on the other side; full (`FILL` 0.40 of the
  box) = the walls break into pieces and the balls burst out. `press`: a
  ruler-marked plate (62% of the box's width, so balls slip round its
  ends) on a rod, down and up every 2.4 s, squishes against the floor
  and the top. `syringe`: the same in a tall tube with a plunger from
  below and a cap (2.0 s). `gears`: two gears with only a `NIP` 22 px gap
  between them; a ball reaching the gap comes out the other side as two,
  balls near a gear are turned toward the gap (`GEAR_PULL`). 22-37 s
  (`good_end` 18-40), ~1 min to make. `BALLS_DROP_CYCLE` 20: box 4,
  overflow 3, ring fill 3, zen 3, press / gears / syringe 2, shrink 1;
  `BALLS_DROP_DEBUT` one of each new kind. Dean let Claude merge this one
  PR himself. 24 Nov: every squish make failed ("no good run ... in seeds"):
  `pick_seed` rejects a run whose `max_gap` is over `MAX_UNLOCK_GAP` 18 s,
  and the milestone ladder (10/100/1,000 balls) had 16-21 s between 100
  and 1,000; slower recipes (speed 0.92, ball 9 px) also didn't fill by
  40 s. The first test used `--exact`, which skips picking -- test new
  kinds through `pick_seed`. Now `SquishSim._milestones` sets `max_gap` to
  the longest wait without a squish (~1 s), `FILL` 0.40, `START_N` 20,
  press plate 68% / 2.2 s, syringe 70% / 2.0 s, `GEAR_PULL` 0.11, and
  `good_end` 15-40: slowest and fastest settings fill in 18-28 s on every
  seed (a seed barely changes the time). Next idea, design only so far: a multi-layer machine whose
  layers each turn the balls into the next item until the bottom fills.
- **More ring fill (27 Nov):** ring fill went 3 for 3 on hits ("Will it
  fill the whole circle?" 68.6k in 48 h, "Fill it, then start again" 34k+,
  15.9k); squish machines, comment fights, sorting race, brand duels sat
  at ~1.1k. Dean: more of it, "but don't go full" -- vary it instead.
  `BALLS_DROP_CYCLE` 20: ring fill 5, box 3, zen 3, overflow 2, press 2,
  shrink 2, gears / syringe / spikes 1. Next: ring fill variants (shapes,
  reverse, crash ending) so they don't read as one template.
- **Planning run 30 Nov (square ring fill, hot start off):** the first
  planning run read the 29 Nov report: hot-start videos (n=5) median 1.9k,
  none over 4k, vs 10.2k for the same kinds without it (n=18, 9 over 10k),
  so `BALLS_HOT_SHARE` is 0 (old recipes keep their field). Ring fill gets
  variety for a daily series: 3 more `PALETTES` (rainbow, mono, neon) and
  `recipe["shape"] = "square"` (`RingFillSim._move_square`: an
  axis-aligned square in a square space, a wall hit flips that axis; the
  painter draws rectangles; "Square N"; `SQUARE_HOOKS`). ~24 s, every seed
  fills. Circle recipes are byte-identical (hash-checked on 3). The
  fallback `BALLS_DROP_CYCLE` drops the squish machines (median 1.2k) and
  `BALLS_DROP_DEBUT` is empty.
- **Square series + no gaps (6 Dec):** "Can one square fill them all?" (5 Dec,
  square ring fill) did 32k in 24 h, 94.8% average watched, 316 likes; the
  top comment said it never filled "because there are spaces in between each
  squares". `recipe["gap"]` (px between locked rings, default `F_GAP` 4)
  lets a plan slot make a gapless one (`"gap": 0`, fills the square solid);
  a hook too wide for the frame now shrinks to fit (fitting hooks draw as
  before). Old recipes are unchanged.
- **The corner + a decision maker (6 Dec):** Dean: "a strong model as the
  decision maker ... based on all past information ... don't need to ask me".
  Planning / moonshot / daily runs ask the advisor tool before changing the
  mix and log each call in `clipper/decisions.md`. First call: the square
  ring fill made viewers think of the old bouncing screensaver logo, so
  `recipe["corner"]` (ring fill, `CornerSim` / `CornerPainter`): a plain
  rectangle bounces in straight lines in the square box, changes colour and
  leaves a see-through stamp on every wall, grows a little, and ends when it
  hits a corner exactly (both walls within `C_TOL`, after `C_MIN_T` 16 s);
  then it floods the box ("CORNER!"). Near misses (`C_NEAR`) pop "SO CLOSE!"
  with a swoosh; `ok` needs 2+ of them first (~6% of seeds, `pick_seed` tries
  240, ~25 s to make). Never named or a logo: viewers fill in the memory.
- **Big first frame (9 Dec, moonshot):** ring fill holds 80-95% watched but
  only ~50% stay past the first second, and the first frame is a dot in an
  empty circle. `recipe["start_r"]` makes the first circle start that big
  (px radius; later rounds start at `F_START` as before), so the opening
  frame is a large ring already bouncing. Without the field nothing changes.
- **No "breathing" (9 Dec):** viewers commented that a sound "breathes"
  (a Russian comment: "who is sighing there"). Dean: keep the taps, remove
  the rest. Ring fill's lock / end sound is now the thump only (the
  low-passed noise whoosh is gone), the corner's near-miss swoosh is gone,
  and autopilot videos get `recipe["bed"] = "off"` (no rain / air / hush
  noise bed). Don't add noise whooshes back.
- **Walls (16 Dec moonshot):** the 1M+ ball Shorts of Oct-Dec include "Every
  bounce turns its path into a wall" (2.1M, 14 s) and "The ball builds the wall
  from itself" (3.9M), both from ~3K-sub channels, and our ring fill hits hold
  80-95% watched but only ~48% stay past the first second. `recipe["walls"]`
  (ring fill, `WallsSim` / `WallsPainter`): a ball bounces in the square (or
  circle); on every bounce the path it just flew becomes a wall, extended edge
  to edge (`_ray`), so the box keeps getting cut; each part it's cut off from
  floods with that wall's colour (painter `_seal`, a 1/3-size flood fill), the
  camera eases in on its shrinking cell (`W_ZOOM_MAX` 3.5) and, once it's
  trapped (free space under `(W_TRAP*r)^2` while bouncing 6x in 0.8 s), the
  last cell floods, "TRAPPED!", and it zooms back out to the whole coloured box
  (the first frame's view, for the loop). ~10-13 s videos (`good_end` 8-20,
  `ok` = 12+ walls), ~17 s to make. Same taps and end thump as the ring fill
  (no new sound). The circle tends to end in a thin sliver: plan squares.
  First post (16 Dec) looked broken: every new wall was extended from the path's
  start, which sits on the last wall, so it shot through into the next cell (walls
  crossed on 200/200 seeds), and the cut-off parts were coloured while the new wall
  still ran through the ball, so its own cell sometimes filled. Now walls are
  extended from the path's middle, and a part is coloured only once the ball is clear
  of every wall (checked: 0 crossings / 200 seeds, ball never inside a fill / 40).
- **Guess the painting (18 Dec):** Dean asked for ideas that break the niche's
  rules instead of the average ones; first pick: walls where every cut-off part
  shows a piece of a public-domain painting (`recipe["reveal"] = "painting"` in a
  plan slot; `_balls_make` swaps it for `ball_sortrace.picture_for(...,
  pictures=PICTURES[:10])`, the one used longest ago, and sets the ending "IT'S
  <NAME>!"). `WallsPainter` shows the painting in big pixel blocks
  (`REVEAL_BLOCK` 150 px) that sharpen with time (sharp at the trap), then fades
  the walls off the whole painting; `REVEAL_HOLD` 2.8 s. Same taps, no new sound.
  Without a painting (download failed) it falls back to the cat ("Guess the
  picture..."). Next ideas from that list: "every ball is 10 million people"
  (population fill), "It got to 99.9%", spot the fake physics, power-wash bounce.
- **Christmas palette (21 Dec):** `ball_ringfill.XMAS` (red / green / gold /
  white) is palette 7 via `ALL_PALETTES`, reachable only from a plan slot
  (`"palette": 7`); `ringfill_recipe` still draws from the first 7, so random
  recipes and old ones are unchanged.
- **Rival walls (23 Dec moonshot):** the hits get views but 0-5 shares: nobody
  has anything to say about them. `recipe["walls"]` + `["rivals"]` (plan slots
  only, `clipper/ball_rivals.py`): two balls with faces share the box, each
  bounce makes a wall in that ball's colour, the first one trapped loses ("BLUE
  SURVIVES!"), the camera goes in on the loser and back out. `pair` 0-3 (red /
  blue, orange / purple, pink / green, Christmas red / green). `ok` = a close
  finish (the survivor's cell is small too), 7+ walls each, no overlap: ~1 seed
  in 8. Same taps and thump as walls. ~30 s to make. Report variant "walls, rivals".
- **Walls with an exit (24 Dec):** the top comment on "Can the ball escape its own
  walls?" (37k) was "How is it gonna escape if there's no exit". `recipe["walls"]` +
  `["exit"]` = `"out"` / `"trapped"` (plan slots only, `clipper/ball_exit.py`): the square
  walls box with a green-marked gap in its top edge. "out" = it leaves after 9+ walls and
  8 s, past a near miss (~1 seed in 250, `pick_seed` tries 2,000, ~10 s); "trapped" = it
  walls itself in, with the exit still reachable past 55% of the video. Same taps and end
  thump as walls (no new sound). ~30 s to make. Report variant "walls, exit".
- **Inside the ball (26 Dec):** `recipe["walls"]` + `["inside"]` (plan slots only,
  `clipper/ball_inside.py`, always the round box): the ball traps itself, the camera
  pulls back out of the finished coloured circle, and that circle is the ball in a new
  empty box: the last frame is the first frame (the ball even arrives moving). The ball
  shows the finished picture inside it from the start (the painter runs the sim ahead
  once). Ball radius 25; `ok` also needs no part over 42% of the picture (~1 seed in
  25, `pick_seed` tries 600). Taps + end thump as in walls, the pull-back is silent.
  11-17 s, ~30 s to make. Report variant "walls, inside".
- **Hanging by a string (28 Dec):** `format: "strings"` (`clipper/ball_strings.py`,
  NO_PACK, plan slots only), from "every bounce cuts a string" (700k-1.4M on tiny
  channels), but here the strings hold somebody: a sleeping ball on 18 strings, the small
  ball snaps the string of every coloured tile it hits, he wakes up, watches the last one,
  hangs in the air for a moment and lands on the small ball ("HAD IT COMING" / "WORTH
  IT?"). `ok` = the last string holds 2.2-6.5 s with 2+ misses and hangs from above (~1
  seed in 9, `pick_seed` tries 400). Bounces turn at most `AIM`, toward a tile that's
  left. The ring fill's tap and thump, no new sound; loop ending on. ~20 s, ~50 s to make.
- **Tiny against the giant (30 Dec):** `format: "giant"` (`clipper/ball_giant.py`, NO_PACK, plan
  slots only): a 1 kg ball bounces between the floor and a giant 100^n kg one until he turns
  around; the hit count is exactly pi's digits (31,415), and at the end the
  comma becomes a point ("3.1415", "wait..."). Never says "pi": that's the viewers' comment. The
  motion is the exact closed-form solution (checked against an event-by-event run for n = 1-4), so
  every seed is the same; only the turn is slowed down, tagged "SLOW MOTION". Ring fill's tap and
  thump, loop ending on. ~12 s, ~45 s to make. Keep `digits` 4: with 3 or 5 the last hit comes seconds too late.
- **Smiles (31 Dec):** `format: "smiles"` (`clipper/ball_smiles.py`, NO_PACK, plan slots only): one golden
  smiling ball in a room of 36 grey, sad ones. Everyone he bumps gets colour and a smile, and it costs him one
  of his: he fades and slows down until he's the only grey one, everything stops and they look at him, then the
  last one he helped comes back ("ONE CAME BACK"). He steers himself, the rest is bouncing. Ring fill's tap and
  thump, loop ending on. ~15 s, ~26 s to make, nearly every seed is `ok`.
- **He doesn't fit anywhere (2 Jan):** `format: "fit"` (`clipper/ball_fit.py`, NO_PACK, plan slots only): shapes pop
  into their holes on a board, a half-moon gets "nope" at six of them, gives up and walks out of the picture; the camera
  pulls back, the board is a giant face without a mouth, and he drops in ("HE WAS THE SMILE"). The mouth hole is on the
  board from the start, just below the first view. Choreographed (the seed only changes the order and where they float).
  Ring fill's tap and thump, loop ending on. ~13 s, ~26 s to make.
- **The beat (23 Dec):** from a "math functions you can hear" reel Dean sent (550K
  shares). `format: "beat"` (`clipper/ball_beat.py`, NO_PACK, plan slots only): five
  balls with annoyed faces join one bar apart, each hopping off-beat on its own pad
  (112 BPM, ballistic hops, so a longer wait is a higher hop); everything freezes in
  mid-air for a beat, they look up, the big ball falls through the frozen scene at
  13.4 s and every hop fits its beat; at the end they all fly off the top, so the
  loop starts empty again. 25.9 s, the same for every seed. **Dean approved this
  exact sound (23 Dec)**: existing tap + thump, no melody; changing `PARTS`, `BPM` or
  `music_track` needs his go again. ~50 s to make.
- **10M views push (18 Dec):** 1,026 subs. New applicants need 20M Shorts views
  in 90 days from 1 Feb 2027 (10M before), so the goal is 10M before 1 Feb
  (~195k/day vs ~45k). `BALLS_UPLOADS_PER_DAY` 5 (Ranked Earth paused frees the
  quota), `BALLS_PLAYLIST_PER_DAY` 8; plan 5 a day (08 / 12 / 15 / 18 / 20 SA).
- **No music; new sounds need Dean's OK (14 Dec):** after auditioning
  free tracks (all "a bit weird") Dean said leave the music: no songs, and
  no generated tunes (the `claude/melody-bounce` branch stays unmerged).
  Before ANY new or changed sound effect goes on a video (including from a
  scheduled run), send him just the audio (SendUserFile) and a phone
  notification ("Listen, I need your review on the audio"), then wait for
  his go / no go. Never ship a sound change without that go.
- **Pause (28 Nov):** Dean thought the channel was soft-locked again
  and asked to stop posting until Monday: `BALLS_PAUSE_UNTIL` (Mon 30 Nov
  00:00 SA) makes `_balls_autopilot_tick` only run the daily learning
  until then (no planning, making, uploads or Instagram). He also said
  this change and the Monday 02:00 analysis changes go straight to `main`
  without a PR (those two only).
- **Claude plans the channel (29 Nov):** Dean: instead of the autopilot
  posting a fixed rotation, Claude acts as the channel's social media
  manager -- pull the analytics, plan the next days (what, when, title),
  then read how they did and plan again; no PRs needed for this work
  (commit + push straight to `main`). `clipper/ball_plan.json`
  (`_balls_plan`, read on every tick, cached by mtime): `slots` of
  {"at": "YYYY-MM-DDTHH:MM" SA, "format", "hook"?, "recipe"? (extra
  recipe fields: shape, style, crash...), "why"?}. A day with planned
  slots posts exactly those (`_balls_slots_ahead`), a planned slot keeps
  its kind (no debut / rotation, `_balls_format_for` + `_balls_make`) and
  its hook / recipe fields; days without a plan fall back to the settings'
  times and `BALLS_DROP_CYCLE`, so the channel never goes dark if a
  planning run is missed. Any posting time works (Dean, 29 Nov: "it
  doesn't need to be the wake-up times"): each planning run sets the
  Railway waker's cron (`ball-autopilot-waker`, `BALLS_WAKER_SERVICE`,
  `update-service cronSchedule`, UTC = SA - 2 h) to 5 min after every
  planned time AND the fallback `slots` times, so the sleeping app wakes to
  post. Keep within `BALLS_UPLOADS_PER_DAY`
  4 per YouTube day (resets ~10:00 SA). Planning runs Mon + Thu 02:00 SA
  (a scheduled task in Claude's session): read the report (see "The daily
  report"), write the next ~4 days into the plan with a short `why` per
  slot and `notes` on what's being tested, push, check the deploy, tell
  Dean what the numbers showed and what's planned.
  Dean also allowed Claude to make a video itself (rendered in the
  sandbox) and post it: a plan slot with `"file": "clipper/planned/<name>.mp4"`,
  `"title"`, `"description"` (`format` optional, default "custom") becomes
  a ready video for that slot (`_balls_add_planned_file`, recipe
  `custom: True`, options `planned_file`); Remake skips it. Keep each file
  small (a 30 s Short is ~15-20 MB) and delete files of posted slots on
  the next planning run so the repo doesn't bloat.
- **Goal: 1,000 subscribers by 31 Dec 2026 (29 Nov):** Dean (Dropvolve
  had ~300 subs on 18 Nov): "take it more seriously ... we do well 1 or 2
  videos and then stop". Claude runs the channel closely: weekly plan +
  in-depth analysis (Mon), a mid-week replan (Thu), a light daily check
  that the day's videos posted; agents allowed in that session for
  research / building; if usage runs out, stop and pick up again when it
  resets. The report's audience line carries `channel_now` (total subs,
  views, videos via `get_own_channel`, which now also returns
  statistics) so progress to 1,000 is tracked run by run.
- **Side goal: one video to 1M views (29 Nov):** Dean: "a side agent
  ... whose goal is to get a video to 1 mil views, but main goal is
  subscribers". A weekly Wednesday 02:00 SA "moonshot" run researches
  what reaches 1M+ in the niche, picks one idea, builds it (PR, merged in
  this session) or renders it, and adds 1-2 slots to `ball_plan.json`
  marked "why": "moonshot: ...". At most one a day, never in place of a
  slot the subscriber plan needs; the Mon/Thu runs keep them and report
  the biggest video vs 1M.
- **ntfy alerts + plan pause (29 Nov):** Dean: use judgment, "if you see
  we soft locked then stop posting for a day", and "if the YouTube channel
  [is] broken or Insta, notify me on the ntfy app, but don't tell me
  anything else on that". `clipper/ball_alerts.py` posts to
  `NTFY_SERVER`/`NTFY_TOPIC` (Railway variable; nothing is sent without
  it), each problem at most once per 12 h (`_balls/alerts.json`). Only
  these fire: YouTube disconnected while a slot is due, an upload error, a
  slot that passed 1-6 h ago with nothing on YouTube, Instagram
  disconnected while a public video waits for it, a Reel that failed. Never
  use ntfy for reports or anything else. `ball_plan.json` takes
  `"pause_until": "YYYY-MM-DDTHH:MM"` (SA): the autopilot neither makes nor
  posts until then (learning still runs) -- set it with a direct push when
  the numbers look soft-locked (new videos stuck at a few views for hours,
  every video flat in Realtime).
- **The bot checks itself (11 Dec):** the 21:10 daily check used to be a
  wake-up of the long channel session, which re-read its whole history
  each evening (~1.3M tokens a check). `clipper/ball_selfcheck.py` now does
  the mechanical part in the app, from the tick: once a day after
  `BALLS_SELFCHECK_AT` (21:00 SA; a missed day runs at the next wake-up)
  it checks every slot of the day (plan, else the settings' times) as
  posted / waiting / paused / failed / no_video, Ranked Earth's YouTube +
  Reel, and from `report.json` the breakouts (6-72 h old, 3x the recent
  median views per hour, 5k+), flop runs (a kind's last 3 videos 48 h+
  old all under 25% of the median) and the soft-lock signal (newest 2
  videos 6-48 h old under 300 views AND yesterday's channel views under
  40% of the week's average). One `[selfcheck] {json}` log line +
  `_balls/selfcheck.json` (`GET/POST /api/balls/selfcheck`). Sunday 18:00
  SA: `[weekly-summary] {json}` (subs vs the 1,000 goal and the pace it
  needs, net subs and views vs the week before, best 3, worst 3, kind
  medians, biggest vs 1M) + `_balls/weekly.json` (`GET/POST
  /api/balls/weekly`). **To read it:** Railway get-logs, filter
  "selfcheck" or "weekly-summary", limit 5. The waker runs at 19:05 UTC
  (21:05 SA) for it since 11 Dec (cron `5 6,7,8,10,13,15,18,19 * * *`):
  **planning runs that rewrite the waker cron must keep 19 UTC** (without
  it the check still runs, at the next morning's wake-up). Only one new ntfy alert, within
  Dean's rule: a slot that never got a video. Breakouts, flops and the
  soft lock are reported, never applied; `BALLS_AUTO_PAUSE=1` (off by
  default) lets a suspected soft lock pause the autopilot 24 h itself
  (`_balls/auto_pause.json`, honoured with the plan's `pause_until`).
- **How the channel session works (29 Nov):** Dean: "be intentional about
  judgment" and use this chat for the checks. Every scheduled run (daily
  21:10 check, Mon/Thu 02:00 plan + report, Wed 02:00 moonshot, 1st/15th
  niche research) runs in the same session. Each run decides from the
  numbers and says why. If usage runs low mid-run, don't rush or skip: save
  what's done (push), then `send_later` a "resume <run>" message for when
  usage resets, and finish then.
- **Full control, growth first (1 Dec):** Dean: "you have full control with
  looking at what videos work ... and get other formats, download what's
  needed and all that. But remember growth." In the channel session Claude
  decides on its own which kinds to drop, change or add, builds new formats
  when the numbers call for it, and installs or downloads what that needs
  (free tools and freely licensed assets only; keep Railway CPU modest).
  No asking first; every decision is judged by subscriber growth (main) and
  views (side goal), and reported in the Mon/Thu reports.
- **New-niche research (29 Nov):** Dean wants in-depth research and idea
  brainstorming on new niches for other channels every two weeks. A
  scheduled run on the 1st and 15th at 10:07 SA does it (subagents allowed):
  it ranks 3-5 faceless, automatable niches, writes a pilot plan for the top
  1-2, publishes an artifact page and logs each edition in
  `clipper/niche_research.md`. It is research only: nothing gets built and
  no channel is started without Dean's go-ahead. Dropvolve stays the focus.
- **In-depth stats (29 Nov):** Dean wants a deep weekly analysis (when
  videos do well, who the audience is). The daily report now also has an
  `audience` line (`youtube_analytics.get_audience`, last 28 days to
  yesterday: age/gender, top countries, devices, traffic sources,
  subscribed vs not, Shorts vs other, views / net subs / likes per day;
  a refused part goes in `errors`) and retention curves for every video
  2-10 days old (`ball_learn.recent_curve_picks`) besides the best and
  worst. Posting time vs views comes from each video line's `posted`
  (the Analytics API has no hour-of-day). Monday's planning run writes
  the weekly deep dive for Dean.
- **Music only on the growing ball (21 Oct):** Dean: his songs only on
  `shrink` ("🔴 Ball grows every bounce"); every other kind plays just ball
  sounds and cursed sounds. `_balls_sound` in `_balls_make`: a song for
  `BALLS_SONG_KINDS` (or any kind when a Make picks one song by hand);
  otherwise `BALLS_NO_SONG_SOUND` sets the bounce sound -- the cursed meow
  (deeper every bounce) for the ring/arena kinds, ball taps
  (`ball_sounds.knock`, bounce_sound "knock") for Merge, whose merges make
  the cursed noises, and "none" for duel/race (their own hit/shot/steal
  sounds only). Escape, touch, break in and evolve have no bounce music:
  their ball sounds (+ the noise bed setting). The piano tune and phonk
  riff are no longer used by the autopilot.

## Ranked Earth: map Shorts channel (1 Dec 2026)

- From the 1 Dec niche research: Dean picked data maps ("Every country
  ranked by ...") and the name Ranked Earth (name, bios, banner and pfp were
  made in the sandbox). He first thought of a whole new app (Instagram for
  two accounts was broken before), then said: no separate Railway service.
  So it lives in this app, on the same service, kept apart from the balls:
  `clipper/earth_channel.py` (store `BASE_DIR/_earth/`, own lock + 10 min
  loop thread, also ticked from `/autopilot/tick`), `clipper/earth_topics.py`
  (33 topics = World Bank WDI indicators, some both directions: "most /
  fewest online"), `clipper/earth_map.py` (renderer, run as a subprocess,
  ~35 s CPU for a 32 s Short), page `/ranked-earth`, routes `/api/earth/*`.
- Own YouTube account `EXTRA_YOUTUBE_ACCOUNTS["earth"]` (token
  `_youtube_oauth_token_earth.json`; `/auth/youtube/login?profile=earth`,
  same redirect URI as the others). Upload refuses when its token's
  channel id equals another account's (Dean's wrong-channel worry).
- Data rules: ranked = the 193 UN member states (`UN_MEMBERS`; territories
  like Hong Kong / Bermuda left out) with over 500,000 people (`MIN_POP`:
  microstates topped per-person maps as dots), each country's latest
  non-empty value of the last 8 years, no older than 6 (`MAX_AGE_Y`); a
  topic needs 120+ countries or it's skipped for 3 days and logged. Every
  fetch logs `[earth] <topic>: <code>, N countries, years, top 5: ...` --
  read it to sanity-check numbers. Title = the question + 🌍; the
  description never names the #1 and credits World Bank + Natural Earth.
- Map: Natural Earth 1:50m (public domain), bundled stripped as
  `assets/earth/world50.json` (1.3 MB: 0.01° coords, islands < 0.02 sq°
  dropped); Crimea moved from Russia to Ukraine there (NE draws it as
  Russia). Dean found the first version "rough" (jumpy camera, blocky
  110m map): now drawn at 4x (`S`) and filtered down each frame on a
  sub-pixel camera box; the camera no longer chases each new country, it
  drifts over the world (`FILL_ZOOM`), new countries flash a white outline
  (`GLOW_S`), then eased moves to each top 3 (`TOP_ZOOM`) and back to the
  opening view for the loop (`camera_keys`); the label changes at most
  every `LABEL_MIN` 0.22 s. ~70 s CPU a Short (was ~35). Taiwan / W. Sahara stay grey (no WB data).
  Countries too small for the map are dots at their capital (WB coords).
- Autopilot: one map a day at `settings["slot"]` (default 17:00 SA). The
  next map is made ahead (one waits at a time, even with posting off) and
  uploaded with `publishAt` once its slot is under 30 h away, so it doesn't
  depend on the waker's hours. Posting starts OFF (`autopilot` false) until
  the first live fetch has been checked. A refused upload mentioning quota
  waits; a disconnect or real upload error sends ntfy (`_earth/alerts.json`).
  Category Education (27). mp4s deleted 3 days after going public.
- Instagram (1 Dec): @rankedearth, `INSTAGRAM_ACCOUNTS["earth"]` with
  `handle`; a Facebook login now picks the Page linked to that handle
  (`instagram.pick_page`), and an account without a handle (Dropvolve) takes
  the first Page that isn't another account's handle -- so one login that
  shares both Pages can serve both. The earth tick posts a map as a Reel once
  it's public on YouTube (within 12 h, setting `instagram`, default on); the
  app sleeps, so that happens at the next wake after the slot. First day
  (1 Dec) the Reel waited for the 20:05 wake-up and Dean saw no Reel and no
  alert, so the waker cron now also runs at 15:05 UTC = **17:05 SA**
  (`5 6,7,8,13,15,18 * * *`). **Planning runs that rewrite the waker cron
  must keep 15 UTC** (or 5 min after whatever the Ranked Earth slot is). ntfy on an Instagram disconnect / failed Reel, and (Dean, 1 Dec:
  "notify me if it could not post to insta or youtube for this channel")
  `_check_missed` after every tick with posting on: today's slot 1-6 h
  gone with nothing public on YouTube near it, or a map public 2.5-24 h
  (`IG_LATE_H`) that isn't on Instagram.
- **v3 look + satellite (1 Dec):** Dean asked for better visuals and
  "actual visuals of the place". Layout (`earth_map.render`): gradient
  backdrop, "RANKED EARTH" pill, two-tone question, the map in a rounded
  card (`CARD`) with a faint lat/long grid and land shadows, a "now ranking"
  bar (flag disc, big rank, name, value, countdown), a gold / silver / bronze
  podium for the top 3 with flags, confetti on #1. Flags: flag-icons (MIT)
  1x1 for all 193 members, pre-rendered with cairosvg in the sandbox into
  `assets/earth/flags/<ISO3>.webp` (480 KB). Each top-3 reveal (4 s apart,
  `TOP3` 24/28/32, `END` 36.5) is a **satellite dive**: `clipper/earth_globe.py`
  draws an orthographic globe from NASA Blue Marble NG (public domain;
  `assets/earth/bluemarble.jpg`, 5400x2700, taken from the `basemap-data`
  PyPI wheel -- NASA's own hosts are blocked in the sandbox) in numpy at
  half resolution (~40-70 ms a frame), turning then zooming onto the
  country (`dive`, `MAX_R` 2600), the border lit in its podium colour as
  it lands, then **a photo of the place** (`clipper/earth_photos.py`:
  Pixabay search with `PIXABAY_API_KEY`, tags must name the country or its
  capital, no people; WB capital cities in `wb_countries2.json`) fades in
  with a slow push-in and a caption, then back to the map for the loop.
  No photo found = the satellite view holds. ~100 s CPU a Short. Brainstormed
  with Dean, not built: our own checked photo library (3-5 per country
  from Pexels / Pixabay / Wikimedia with licences) to replace the live
  search; drone clips for #1.
- **Daily stats report (1 Dec, kept apart from Dropvolve's):**
  `Earth.report` once a day from the tick (`REPORT_EVERY_H` 20, retry after
  3 h; needs only the Ranked Earth YouTube login) reads the channel's own
  Analytics (`ball_learn.fetch_stats`, 60 days) and prints `[earth-report]
  {json}` lines with one `run`: `summary` (channel subs / views, maps
  posted, median views of maps 48 h+, best, made ahead, skipped topics),
  one `topic` line per topic (median views), one `video` line per posted
  map (views, stayed %, avg % watched, likes, comments, shares, top 3,
  Instagram status), `end`. Saved to `_earth/report.json`; page box
  "Daily stats report" (`POST /api/earth/report` makes it now, `GET`
  downloads). **To read it:** Railway get-logs, filter "earth-report".
  Claude's weekly Ranked Earth check-in (Saturdays 10:17 SA, this session)
  uses it to pick and add topics.
- No ties at #1 (1 Dec): the first new-look map, "Where is everyone
  online?", had UAE / Saudi Arabia / Kuwait all at 100.0%. `fetch` now
  raises TopicError when #1 and #2 show the same value, so the make tries
  another topic (that one is skipped for 3 days).
- First live fetch (1 Dec): life expectancy #1 Kuwait 84.6 (2024) -- the
  World Bank's (UN WPP) figure; Monaco / San Marino / Hong Kong are higher
  but outside the ranked set. Correct per the source, so allowed.
- Topics (12 Dec check-in): `cities` and `no_trees` removed (their #1 is always a tie at 100% / 0%, so they only ever skipped). Added `pop_growing` / `shrinking` (SP.POP.GROW) and `few_women` (SP.POP.TOTL.FE.ZS), in the vein of the best maps (fewest babies 3.3k, emptiest 2.6k / 88% watched); the weakest were most people (580) and no electricity (639). Watch the logs for "skipped" on the new ones.
- **Viewer fixes (13 Dec):** two comments asked "where did Australia go": it was missing from every map. `world50.json` has three AUS entries (Australia + Ashmore and Cartier + Indian Ocean Ter.) and `plan()` kept the last tiny one, so the mainland was never drawn. Now each code takes its largest shape and the small territories stay grey. Titles viewers misread: "the oldest / youngest country" (read as history) -> "...population"; the army map ranks % of GDP, so its title says "biggest share of their economy" (viewers expected the US). Rural now uses SP.RUR.TOTL.ZS (rural share), not the urban share shown low. `earth_channel.MAP_VERSION`: a made-but-not-uploaded map of an older version is set aside (`hidden`) and made again -- bump it when a fix changes the maps.
- Topics take `max` (a value above it is a World Bank glitch, left out and logged "left out as data glitches"): phones `max=300` (Fiji showed 574 per 100). Read the `[earth] <topic>: ... top 5` log line for each new topic before trusting it.
- A scheduled map deleted in YouTube Studio (e.g. wrong data) gives its slot back: `Earth._check_removed` (hourly while one waits, 1 unit) marks it `youtube.removed` + hidden, `taken()` skips it, and the tick makes a new map for that slot. The app's scopes can't delete on YouTube, so a bad scheduled map is deleted by Dean in Studio.
- Not built yet: stock-footage intro, weekly long compilation.
- **Paused (15 Dec):** Dean: stop the map videos to save Railway and focus on
  Dropvolve. `earth_channel.PAUSED = True` makes the tick do nothing (no
  make, upload, Reel, report or alerts) and the selfcheck reports it "off";
  the waker's 15 UTC hour was dropped. To resume: `PAUSED = False` and add
  15 back to the waker cron.

## Instagram posting (Oct 2026)

- Dean pasted Meta's Content Publishing docs and asked to set it up, for
  the Ball Evolution channel ("Dropvolve", the name/pfp/banner/bio were
  made for him in the sandbox) first. `clipper/instagram.py` uses the
  Instagram API with Instagram Login (no Facebook Page): authorize at
  instagram.com/oauth/authorize (scopes `instagram_business_basic,
  instagram_business_content_publish`, `force_reauth`), code -> short
  token (api.instagram.com/oauth/access_token, response wrapped in
  `data[]`) -> 60-day token (`ig_exchange_token`) + `/me` user_id/username,
  stored in `BASE_DIR/_instagram_token_<account>.json`, refreshed
  (`ig_refresh_token`) once over a day old with < 20 days left.
- Posting a Reel: Instagram downloads the video itself, so the app serves
  it at a public one-off link `/ig-media/<token>.mp4` (no app password,
  random token, 1 hour, in memory). Container (`media_type=REELS`,
  `share_to_feed`) -> poll `status_code` every 10 s until FINISHED (10 min
  cap) -> `media_publish` -> permalink. Runs in a background thread; the
  video's json gets `instagram: {status: posting|posted|error, ...}`.
  Caption = YouTube title + description, "#Shorts" removed.
- `INSTAGRAM_ACCOUNTS` in `webapp/main.py` holds just "balls"; routes
  `/auth/instagram/login?account=`, `/auth/instagram/callback` (redirect
  URL to register in the Meta app: `https://<RAILWAY_PUBLIC_DOMAIN>/auth/
  instagram/callback`), `POST /api/instagram/disconnect`, `POST
  /api/balls/videos/{id}/instagram`. Needs `INSTAGRAM_APP_ID` /
  `INSTAGRAM_APP_SECRET`. Own accounts need no App Review: the Instagram
  account is added as an Instagram Tester (accepted in the Instagram app).
- **Facebook Login route (Oct 2026):** on both of Dean's Meta apps the
  Instagram use case only offered "API setup with Facebook login" (no
  Instagram-login setup, nothing under "Add more to this use case"), so
  `INSTAGRAM_LOGIN` defaults to `facebook`: facebook.com dialog (scopes
  `instagram_basic, instagram_content_publish, pages_show_list,
  pages_read_engagement, business_management`, or `config_id` from
  `INSTAGRAM_FB_CONFIG_ID`) -> user token -> `fb_exchange_token` long-lived
  -> `/me/accounts` with `instagram_business_account` -> the first Page
  with a linked Instagram account; its Page token (doesn't expire) is
  stored with `graph: graph.facebook.com` and used for /media and
  media_publish. @dropvolve must be linked to a Facebook Page. The
  redirect URL goes in Facebook Login for Business -> Settings -> Valid
  OAuth Redirect URIs; App ID/secret from App settings -> Basic. Dean is
  the app admin, so no tester invite. `INSTAGRAM_LOGIN=instagram` keeps
  the Instagram Login route.
- Instagram's API can't schedule a post, and the Railway app sleeps, so
  posting is "📸 Post to Instagram" now, not on the YouTube schedule.
  Meta's hosts are blocked in the sandbox: tested with a fake `requests`.

- **Reels cut off by a restart (31 Dec):** the 08:00 Reel sat on "posting" all day because the container
  stopped seconds after it began. The tick now retries a Reel stuck there for 15+ min (`_balls_reel_cut_off`, up to
  3 tries, within 24 h), after `instagram.find_posted` checked the account's latest posts for the same caption, so it
  never goes up twice. The selfcheck calls it "stuck" and lists stuck / failed Reels as problems.

## Clip layout

- Clips render in the IRL layout by default (`reframe.LetterboxLayout`,
  the whole scene letterboxed; `JobRequest.irl_layout=True`). Each clip's
  "Switch to facecam" button opens the manual box-picker, and "apply to
  the other clips" converts a whole job. Unticking "IRL layout" brings back
  automatic facecam detection (`compute_layout`). Dean chose this default.
- **Card style (Oct 2026, default):** Dean liked the "Cheerful Videos"
  look and asked for it on every clip, switchable by hand. A whole-scene
  clip renders as `reframe.CardLayout(video_y, video_h)`: white 1080x1920,
  the mascot as the profile picture, channel name + handle (profile
  `handle`, `CLIPPER_BRAND_HANDLE`, default "@caughtonstream24"), the hook
  as the post text for the whole clip (Inter, wrapped by measuring with
  Pillow, shrinks past 3 lines), then the whole frame at full width, the
  spoken captions over its bottom edge. No blue verified tick (claiming
  verification you don't have reads as misleading); Dean was told.
  `captions.build_card_ass` makes `_clip_NN.card.ass` FROM the clip's
  normal `_clip_NN.ass` (its caption lines keep their timing), so the
  normal file is untouched and facecam re-renders keep using it; any clip,
  old ones too, can switch. Render: `scale` + `pad` (keeps the source fps),
  `render.ass_filter` adds the bundled fonts dir only for `.card.ass`
  files, so normal clips burn exactly as before. `JobRequest.card_style`
  (default on; old jobs' new clips get it too) applies wherever the
  letterbox would be used, vertical sources stay letterboxed. Per clip:
  "🪪 Switch to old look / card style" = `POST .../mark-irl?card=`
  (no flag follows the job). Registry layout name "card". "✏️ Edit card
  text" (Dean asked to change the post text) = `POST .../card-text`: sets
  `clip["hook_text"]` (emoji stripped, the card font has none; empty = no
  post text), swaps the HookText line in the normal .ass too
  (`captions.set_hook_text`) and re-renders the card via mark-irl.

## Gotchas

- ASS subtitle colours are `&HBBGGRR` (blue-green-red), not RGB: `00CCFF`
  is yellow. Render a frame and look before claiming a colour.
- Sandbox: commands that `pkill`/background a server often exit 144
  without having failed — re-check state instead of retrying blindly.
  `rm -rf "$VAR"/…` is refused by a safety check; use literal paths.
- After checking out another branch, a stray `webapp/__pycache__` can be
  left behind; it's untracked and safe to delete.
- `_persist(job_id)` takes `jobs_lock` itself, and `jobs_lock` is a plain
  (non-reentrant) `threading.Lock`. Call it *after* leaving a
  `with jobs_lock:` block, never inside one — inside, the request deadlocks.
- Words in the clip-picking prompt leak into generated titles/descriptions.
  That includes the mood buttons' `data-mood` text, which is sent verbatim
  as the `focus`. "banter", "insane", "chaos" etc. in prompt text made the
  output sound AI-written; keep hype words out of anything the model reads.

## Testing without ffmpeg or API keys

- `import webapp.main` is fast (it starts daemon worker threads). Set
  `CLIPPER_JOBS_DIR` to a temp dir, leave `APP_PASSWORD` unset (auth is
  skipped), then use FastAPI's `TestClient` and patch the ffmpeg/Claude
  helpers as `webapp.main.<name>` (e.g. `trim_clip`, `_render_atomic`).
- A hung request: run under `timeout` with
  `faulthandler.dump_traceback_later(N, exit=True)` to see where it's stuck.
- Page JS lives in Python triple-quoted strings (`_CHANNEL_HOME_TEMPLATE`,
  `*_HTML`). To syntax-check it, evaluate the string with
  `ast.literal_eval` first, then `node --check` the `<script>` body. A raw
  regex extract keeps `\\'` escapes unprocessed and reports false errors.

## Railway deploys

- Uvicorn runs with `--log-config webapp/log_config.json`: its INFO lines go
  to stdout, warnings/tracebacks to stderr. Railway shows every stderr line
  as a red "error", so with uvicorn's default config a healthy startup
  looked like errors to Dean. A red line in the logs should now mean a real
  problem.
- Project `12720d82-23db-498d-b4f6-2a69cf5fff42`, service
  `978f7dca-a5bf-4663-8446-ed3a6625841f`, environment
  `a30ad832-9974-4645-bed0-37002a3af844` (production).
- Merges to `main` auto-deploy. After a merge, check `get-logs` /
  `environment-status` to confirm the deploy went out clean before telling
  Dean it's live.

## Whose videos get clipped

- The README deliberately says nothing about whose videos to clip. Keep it
  out of there; this is the place for it.
- The tool works the same on Dean's own uploads and on other people's
  public videos. The difference is legal/platform, not technical:
  re-publishing someone else's content can run into copyright and
  platform ToS issues depending on how much is used, how (commentary /
  criticism / fair use vs. straight re-upload) and where it's posted.
  That's a per-video gut-check before publishing, not before
  experimenting locally.

## Other standing preferences

- **Agents for big jobs (20 Nov):** when Dean gives a big project -- intense
  research (channel deep-dives, niche/competitor research) or a large
  development job -- you may deploy subagents to split the work, without
  asking first. Keep it lean: a few focused agents with clear, separate
  briefs (not one per small question), do the cheap parts (data pulls you
  already know how to do) yourself, and don't use them for small tasks.

- **Railway cost (10 Nov):** Dean: don't use too much Railway, it gets
  expensive. Better visuals may cost a bit more render time, "just not a
  lot". Prefer work done once (pre-rendered assets, shipped in the repo)
  over per-video CPU; say the extra minutes per video when proposing a
  heavier look. His 3D-Model repo (OpenGL / moderngl) needs a GPU, which
  Railway doesn't have -- not for Railway.
- No paid signups/subscriptions for libraries or tools — check for a free
  option first (e.g. plain CSS charts instead of a charting library).
- Dean posts ~2 clips/day, chosen manually by eye — factor this into any
  quota/cost estimates (YouTube API, Claude API, Railway usage, etc.).
- He prefers a separate page per feature/channel (linked from the top nav)
  over controls bolted onto an existing page.
- For UI changes he likes a mockup first when the change is big, then a
  live-browser check (Playwright screenshots) before the PR.
