# Global Pulse Studio

> Geopolitical Intelligence & Narrative Research Platform for Long-Form Video Essayists.

Global Pulse Studio transforms noisy international reporting into structured documentary video dossiers. It monitors global wire feeds and think tanks, scores events by their video essay potential, detects strategic chokepoint friction, and generates 5-act documentary outlines with visual B-roll prompts and primary citations.

---

## Features

1. **Discover**:
   - Ingests wire reports (Reuters, BBC, Al Jazeera) and policy think tanks (CFR, CSIS).
   - Deduplicates identical reporting across syndicates with SHA-256 canonical hashing.
   - Computes an **Explainer Score** (0–100) based on strategic keywords, maritime chokepoints, multi-actor friction, and source diversity.
   - Categorizes events by severity: `crisis`, `escalating`, `routine`.

2. **Research**:
   - Compiles chronological escalation timelines with direct links to primary reporting.
   - Maps key actors, defense alliances, and strategic priorities.
   - Highlights critical maritime passages, canals, and land corridors.
   - Surfaces contradictions and conflicting narratives across state media and independent OSINT.

3. **Script**:
   - Suggests 4 template video essay hooks & narrative angles (filled with the actors and chokepoints detected in coverage; writing prompts, not analysis):
     - *The Resource & Supply Chain War*
     - *The Historical Grievance / Unresolved Border Angle*
     - *The Deterrence Trap & Game Theory Angle*
     - *The Great Power Proxy Battlefield*
   - Generates a **5-Act Documentary Essay Structure** complete with timecodes, key narration questions, and visual B-roll / 3D map graphics cues.
   - Exports directly to clean Markdown ready for scriptwriters and video editors.
   - In **Script → Export → YouTube recording kit**, select Short or Long-form and a shot range to download a silent MP4, a timed voiceover script, a draft SRT and source credits. Shorts fit within 3 minutes and long-form cuts within 15 minutes, including credits. Uncited or disputed factual shots need review before export; the script notes which factual shots have not been checked. Turn on **Add my voiceover** to attach one WAV, MP3 or M4A take per selected shot (8 MB per take, 32 MB total for Short or 48 MB for Long-form). Preview your takes before downloading. The export uses your recordings once, extends shots for longer takes without speeding them up, and leaves the five-second credits silent. The ZIP includes the narrated MP4 and updated draft captions based on the script, not a transcription. Review captions and credits before publishing. Recordings aren’t saved to the project, and nothing uploads to YouTube automatically.

4. **Verification Before Production**:
   - Collapses republished wire copy into **independent origins**, so corroboration counts distinct newsrooms instead of article volume.
   - Classifies source governance (state-controlled, state-funded, commercial wire, public broadcaster) and penalises readiness when corroboration leans on state media; state-controlled-only support can never reach `ready`.
   - Flags contradictions, unsupported statements, and `[NEEDS SOURCE]` beats before anything is recorded.

5. **Video Production Package & Watchable Draft Animatic**:
   - Turns the verified script into a per-beat **shot list** (Markdown brief and CSV spreadsheet) with citations and B-roll cues.
   - Derives a **timeline, runtime estimate, and SRT/VTT captions** from narration word counts; blocked `[NEEDS SOURCE]` beats are listed as warnings and never get timings or captions.
   - Optionally synthesises **narration audio (WAV)** with Gemini TTS, using the same key as scriptwriting.
   - Makes a **1080p rough cut (MP4)**: a short documentary opener that uses staged artwork when available, one segment per line with full-frame artwork (or a clearly labelled visual cue), compact timed captions, and a sources card paced to the number of entries. Staged stills get a subtle push-in; locator maps stay fixed so their labels and attribution remain readable. With AI narration each line is voiced separately and cached, so the cards follow the voice and remaking the video only voices changed lines. The MP4 also carries the captions as a subtitle track.

6. **Professional NLE Timeline Export**:
   - Exports frame-accurate edit sequences directly into **Apple Final Cut Pro (FCPXML 1.9)**, **Adobe Premiere Pro (FCP 7 XML / xmeml)**, and **DaVinci Resolve / Avid (CMX 3600 EDL)**.
   - Automatically places timed shot clips and gap items on the timeline with embedded markers for B-roll prompts, primary source citations, state-controlled media warnings, and spoken narration.

7. **B-Roll & Media Asset Staging**:
   - Upload and attach custom visual assets (satellite passes, photos, charts) to individual beats directly in Story Studio.
   - Pillow compositor scales and overlays staged B-roll onto 1080p animatic video cards with documentary lower thirds and attribution credits.
   - Automatically links media file paths into FCPXML and Premiere Pro XML timeline exports for instant NLE relinking.
   - One-click **locator map** per beat: a 1080p map of the story's detected chokepoints and countries (alliances are not plotted), drawn offline on a public-domain Natural Earth basemap and staged like any other B-roll.
   - One-click **scene image** per beat: Gemini (`GPS_GEMINI_IMAGE_MODEL`, default `gemini-2.5-flash-image`) draws an illustration of the line's suggested visual. It is credited on screen as "AI-generated illustration, not real footage", and the prompt asks for no real people, logos or text. Each image is a billed API call.

8. **Plug-and-Play Web Dashboard**:
   - Zero-dependency dark-mode dashboard served directly from the FastAPI application.

---

## Quickstart

### 1. Install Dependencies

**Backend (Python 3.11.5+)**:
```bash
cd backend
pip install -r requirements.txt
```

**Frontend (React 18 + Vite + Tailwind CSS)**:
```bash
cd frontend
npm install
```

### Configuration
Google sign-in is required; every other setting is optional. All are documented in [`backend/.env.example`](backend/.env.example). To configure keys:
```bash
cp backend/.env.example backend/.env   # then fill in the values you need and restart the backend
```

### Optional: Enable Fact-Check Lookups
Event detail views can search published fact-checks (AFP, Reuters, BOOM, PolitiFact and other IFCN signatories) through the free [Google Fact Check Tools API](https://developers.google.com/fact-check/tools/api). Create an API key in Google Cloud, enable the "Fact Check Tools API", then:
```bash
echo 'GPS_FACTCHECK_API_KEY=your-key' >> backend/.env
```
Without a key the app still works; the fact-check panel explains how to enable it.

### Bring official evidence into a story
When a private project starts from an India lead, open **Research → Editorial brief → Attach original report**. Studio reads the exact official publisher page and saves its accessible text and original title/date as a report for the script writer. Repeated clicks reopen the same report, and redirects away from the chosen publication are rejected. If the page cannot be read, no report or verdict is created; inspect the original or add another public report. Even a saved official report is an attributed institutional statement, not independent verification.

### Optional: Write Cited Narration Scripts (Gemini)
The Script screen can write a full narration script from the event's reports and your claims. Every factual line must cite one of those sources; citations are verified in code and unsupported lines are flagged `[NEEDS SOURCE]`. Get a key from [Google AI Studio](https://aistudio.google.com/apikey), then:
```bash
echo 'GPS_GEMINI_API_KEY=your-key' >> backend/.env
# optional: any current Gemini text model (default gemini-2.5-flash)
echo 'GPS_GEMINI_MODEL=gemini-2.5-flash' >> backend/.env
```

### Use the editorial brief for narration
The **Script** screen can show the saved working angle, unknowns and next check from Research. Select the optional planning context checkbox only if you want those exact fields sent to the configured Gemini writer on Write or Rewrite. If the saved brief changes elsewhere, refresh the context and review it again. Freeform source notes stay private; editorial context is not a citation and script generation still requires actual reports or claims. A project with an attached public report can generate a cited script without a linked news cluster.

A script can only be as long as its reports allow: two short reports won't fill 12 minutes. To finish a script:
- **Add reports** under the script (by link, or **Find reports with AI**, which searches Google). Added reports are cited as `W1`, `W2`, ...
- **Make it longer** adds new lines from material the script doesn't use yet; existing lines and their checks are kept.
- On a line that needs a source, **Find a source** searches for one and **Add and cite** attaches it. On a weak line, **Suggest a fix** proposes a wording its sources support, for you to review and save.
- **Check unchecked lines** checks only new and edited lines.

### Triage Indian research leads
From **Discover → India research inbox**, search publisher titles across all saved leads, filter RBI / SEBI / ISRO and page through results, newest collected first. Use **Story drafts** to resume projects already started from a lead, including reviewed leads. **Mark reviewed** only changes the inbox review state; it does not verify a claim, delete the draft or publish anything. Open the official publisher link and confirm the evidence before scripting.

### Edit and narrate a video cut

Open **Script → Timeline**. Use the scene bin or either track to select a scene. The monitor shows its staged visual or the rendered cut. The inspector shows the exact narration, timing and sources; copy a scene's narration, open the exact line for editing, or download **Scene scripts** for all included scenes in the current cut order. Under **Scene timing and order**, move a scene, leave it out, or change its length. Restore omitted scenes from the scene bin. Cut edits do not alter the script or source links. **Short** makes a 1080 × 1920 cut up to 3 minutes / 24 scenes. **Long-form** makes a 1920 × 1080 cut up to 15 minutes / 80 scenes. Both limits include the five-second credit slate.

In **Timeline**, select a scene to find or upload a visual, check its source links and evidence, and record a take without leaving the editor. The scene list flags missing visuals, missing takes, and source-review gaps. **Find real images** is also available in the line’s Evidence panel. Search Wikimedia Commons using public keywords such as the event, location, and year, then open the file page to check what it actually shows and its usage terms. The picker supports public-domain, CC0, and selected CC BY stills. It never stages a result automatically; the image credit and source links travel with the export. For a current event without a clear match, leave the scene unstaged or upload a visual you have permission to use.

Record into your mic or add a WAV, MP3, or M4A take for any scene. Longer takes extend that scene instead of being cut or sped up. **Render cut** works with or without voiceover and uses the same evidence checks as the recording kit. Once rendered, selecting a scene seeks to it in the preview. Download the MP4, draft captions and source credits together, or move the MP4 to **Prepare post**. Press **Save timeline and voiceover** to store the selected Short or Long-form cut, scene order, omitted scenes, timing, and recordings with your private project. Closing the tab does not save automatically. Each file can store up to 8 MiB of PCM WAV and each saved timeline up to 24 MiB of recordings, including originals and edited copies. The draft can be reopened after sign-in on another device. If script scenes change, recordings from the earlier scene revision are not restored. Recording needs microphone permission on HTTPS or localhost.

The Script workspace guides you through **Research → Script → Edit → Review → Export**. After rendering, **Review final cut** checks for missing source evidence, pictures and credit text, and asks you to play the video, compare its draft captions with the actual audio, and confirm sources and reuse rights yourself. Add credit when uploading a picture. Intentional silent scenes can still be reviewed. Review is temporary and reset when the cut, script evidence or staged assets change. Missing pictures or credits still allow a rough download, but block the timeline's final handoff. External MP4s can still go directly through Prepare post's manual review; nothing uploads automatically.

The timeline export puts staged pictures first and fits the whole visual without cropping it. Missing artwork is labeled **Visual needed**. Voiceover levels are balanced between scenes without changing timing. The MP4 includes a selectable draft caption track, and the package still includes a separate SRT for editing or uploading. Review captions against the recording before publishing. Timeline exports display each script act’s title at its chapter change. For an opening scene with a credited still and enough time, the picture cuts briefly to the story title and then the chapter, without adding runtime or shifting voice and captions.

### Produce independent Content Desk editions

From **Content Desk → Story editions**, save a reviewed edition with checked source lines, then choose **Open edition video editor**. The edition opens the existing timeline with only its selected scenes, in its editorial order. Documentary is landscape (16:9); Short and Reel are portrait (9:16), with a 60-second edition limit including credits. The documentary limit is 15 minutes including credits. Reorder, omit or change scene timing, record or upload takes, and save each edition independently. The scene ids, visual assets and credits come from the original story: edit shared visuals in Script and reopen the edition to review changes. Copy matching saved takes from the story timeline or another edition without replacing your own takes. Saved drafts are private to the project owner.

The render rechecks the exact edition, current report evidence and shared visual revision before and after video generation; stale editions must be reviewed again. It uses the existing bounded recording-kit renderer and the actual decoded voiceover length. Review the complete rendered cut and captions, then download the reviewed video and the separate captions/credits package. Publication remains manual; no account is connected, no private material is sent to AI, and rough renders are never labeled approved.

### Prepare a YouTube video or Instagram Reel

Open **Script → Prepare post** after exporting or editing the finished MP4. Widescreen cuts go to the YouTube long-form flow; vertical cuts can go to YouTube Shorts or Instagram Reels. Preview it locally, choose a platform, then edit the title or caption, source and visual credits, and hashtags. The flow keeps separate text for YouTube and Instagram, validates the aspect ratio and short-form duration for this workflow, and requires a final review before opening the platform. Copy or download the post notes and complete the upload there. Global Pulse never sends a video to either platform from this screen. Use **Save post drafts** to keep platform copy and credits with the project. The rendered video, thumbnail and review confirmations are not stored in the draft; reselect or render the video and review it before uploading. Saved editor drafts are available to the signed-in project owner only, including on shared installations. Deleting the source script or project also deletes its saved editor drafts. These drafts and recorded voiceovers are stored on the Studio server only when you explicitly save; they are never sent to an AI provider or publishing platform by saving.

### India source desk and evidence review

**Investigations** is a separate workspace from **News**. Use **Historical events** to reconstruct a timeline from primary records, or **Conspiracy theories** to compare supporting and contrary evidence and note open questions. Download either worksheet before refreshing. Starting a video project copies only the title and does not use the news feed. The **India source desk** still lives under the script’s Reports.

For infrastructure facts, open **Evidence → Edit line → Infrastructure stage**. Choose announced, approved, contract awarded or completed, then select a cited report and paste a single exact sentence that states the stage. The English phrase check flags missing passages, future or conditional language, and stage mismatches; it is not a truth guarantee or a check that the evidence refers to the same project. Keep the human source review. Tagged shots without matching evidence cannot be included in the recording kit, and are excluded from the timed production timeline. Existing untagged shots keep their previous behavior.

### Optional: Narration Audio (Gemini TTS)

The production package can also render narration audio by reusing `GPS_GEMINI_API_KEY`. Defaults are the Gemini TTS preview model and the `Kore` voice; override them if you prefer:
```bash
echo 'GPS_GEMINI_TTS_MODEL=gemini-2.5-flash-preview-tts' >> backend/.env
echo 'GPS_GEMINI_TTS_VOICE=Kore' >> backend/.env
```
Without a key the shot list, timings and captions still work; only the audio download returns a 503 with instructions.

### Optional: Automatic Scans
By default feeds are only scanned when you click Scan. To scan in the background every 30 minutes:
```bash
echo 'GPS_SCAN_INTERVAL_MINUTES=30' >> backend/.env
```

### Optional: Correction Watch and Web Archive
**Check reports for changes** (script menu) re-reads every report the script cites and marks lines whose report was edited, gained a correction note, or disappeared. To run it for every script once a day:
```bash
echo 'GPS_WATCH_INTERVAL_HOURS=24' >> backend/.env
```
**Save to archive** links the newest Wayback Machine copy of a source. To save fresh copies, add free archive.org keys (https://archive.org/account/s3.php):
```bash
echo 'GPS_ARCHIVE_ORG_KEYS=access:secret' >> backend/.env
```

### Required: Sign in with Google
The dashboard and private API routes need a signed-in user. Only the email addresses you list get in, and the app stays locked until this is configured. The static public `/welcome/` page, its three fictional preview images, sign-in routes and the `/api/health` probe do not require a session. The welcome page is independent of project data; its screenshots show the built frontend with a mocked fictional ferry proposal.

1. In [Google Cloud Console → APIs & Services → Credentials](https://console.cloud.google.com/apis/credentials), create an **OAuth client ID** of type **Web application**. Add these authorized redirect URIs:
   - `http://localhost:5173/api/auth/callback` for the Vite dev server;
   - `http://localhost:8001/api/auth/callback` if you use the built app served by FastAPI.
2. Add the settings to `backend/.env`:
```bash
GPS_GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
GPS_GOOGLE_CLIENT_SECRET=your-client-secret
GPS_AUTH_ALLOWED_EMAILS=["you@example.com"]
# Optional: admins, the only people who can delete projects, facts, images and feeds; they must also be in the list above
GPS_ADMIN_EMAILS=["you@example.com"]
# The redirect URI you open the app through (must match one registered above)
GPS_OAUTH_REDIRECT_URI=http://localhost:5173/api/auth/callback
GPS_SESSION_SECRET=   # python -c "import secrets;print(secrets.token_urlsafe(32))"
```
Everyone signed in can see and edit every project and manage feeds. Only admins can delete projects, facts, images and feeds (the app may also remove a project its creator just made if setting it up failed).

Restart the backend. If any setting other than `GPS_ADMIN_EMAILS` is missing, the login page says sign-in is not configured and the backend log names what is missing. Sessions last 12 hours (`GPS_SESSION_HOURS`). On a server, set `GPS_OAUTH_REDIRECT_URI` to `https://<your-domain>/api/auth/callback`.

### 2. Start the Backend API Server
```bash
cd backend
python -m uvicorn app.main:app --reload --port 8001
```

### 3. Start the React + Vite Frontend (Dev Mode)
```bash
cd frontend
npm run dev
```

### 4. Open the Web Dashboard
- **React + Vite Frontend (Live HMR)**: [http://localhost:5173](http://localhost:5173)
- **Production Built SPA (FastAPI-served)**: [http://localhost:8001](http://localhost:8001)
- **Interactive Swagger API Docs**: [http://localhost:8001/docs](http://localhost:8001/docs)

---

## Hindi videos

Each project has a script and video language, English or Hindi, chosen when it is created or under Script > Angle, length and outline. Hindi projects get Hindi narration, captions and video text; research and sources stay in their original language, and line checks compare the Hindi lines with those sources. Numbers stay in digits so they can still be checked.

The rough cut needs `ffmpeg`. It draws text with the bundled Noto Sans Devanagari font (`backend/app/data/fonts`, SIL Open Font License), and Hindi also needs the FriBiDi library: `apt-get install libfribidi0` on Debian/Ubuntu, or `brew install fribidi` and start the backend with `DYLD_LIBRARY_PATH=/opt/homebrew/lib` on macOS. Without it, Hindi rough cuts are refused instead of being drawn wrongly.

## Running the Automated Test Suite

Run all unit and integration tests:
```bash
cd backend
PYTHONPATH=. pytest tests -v
```

All 193 tests cover:
- HTML sanitization and URL deduplication
- Strategic keyword and chokepoint entity extraction
- Explainer score and severity classification
- Wire-copy merging, reliability-weighted triangulation, and fact-check lookup
- Claim ledger: verdicts, evidence links, export warnings
- Independent-origin corroboration and the per-claim verification gate
- Source governance risk, readiness penalties, and state-controlled status caps
- Multi-source event clustering
- Radar API endpoints, feed seeding, and source pause/delete
- Full creator project lifecycle: Project -> Angles -> Dossier -> 5-Act Script Outline -> Markdown Export
- Production package: shot list, monotonic timings, captions, narration text, and blocked-beat handling
- Draft animatic rendering: 1080p Pillow storyboard card generation, concat timeline demuxing, silent and TTS narration audio multiplexing, ffmpeg toolchain status checks, and API streaming/download endpoints
- Professional NLE timeline exports: FCPXML 1.9, Premiere Pro xmeml, and CMX 3600 EDL formatting, SMPTE timecode/framerate math, B-roll markers, citations, and download endpoints
- B-roll media asset staging: multipart image uploads, Pillow visual compositing, and NLE media relinking
- Browser dashboard serving

---

## Project Structure

```
global_pulse_studio/
├── backend/
│   ├── app/
│   │   ├── config.py             # Feed seeds, database config, limits
│   │   ├── database.py           # Async SQLAlchemy engine & sessionmaker
│   │   ├── models/               # Source, Article, EventCluster, Project, Dossier, ScriptOutline
│   │   ├── schemas/              # Pydantic v2 validation models
│   │   ├── services/
│   │   │   ├── ingester.py       # Async RSS crawler, sanitizer, dedup
│   │   │   ├── clusterer.py      # Jaccard + entity event clustering
│   │   │   ├── scorer.py         # Explainer score & chokepoint analyzer
│   │   │   └── narrative.py      # 4-angle generator & 5-act documentary outliner
│   │   ├── routers/
│   │   │   ├── health.py         # Liveness probes
│   │   │   ├── radar.py          # Feed scanner & event clusters
│   │   │   └── projects.py       # Creator workspaces, dossiers & outline generator
│   │   └── main.py               # Application factory & static dashboard mounting
│   ├── tests/                    # async pytest integration & unit tests
│   └── requirements.txt
└── frontend/
    └── index.html                # Modern Tailwind dark-mode research studio dashboard
```

### Security rollout notes

- A new deployment of the server-side session store signs out existing browser sessions once. Use HTTPS in production and set a strong random `GPS_SESSION_SECRET`.
- Projects are private to their creator and admins by default. Before deploying to an existing workspace, verify `GPS_ADMIN_EMAILS` includes an allowed operator who can review older, ownerless projects. Use `GPS_SHARED_PROJECTS=true` only if everyone on the sign-in allowlist should see and edit all projects. The cross-project claim cache is disabled in private mode.
- Block network access from the web process to internal ranges and cloud metadata. Apply request-size, rate and timeout limits at the reverse proxy as well. The video render slot is per process; deploy one rendering worker or enforce a shared queue limit.
- Serve the built frontend in production, not the Vite development server.

### Background rough exports

From **Script → Timeline → Background renders**, first save your timeline and voiceover, then choose **Render last saved cut**. It uses the most recent explicitly saved Short or Long-form edit (not unsaved changes), and the queue and download remain available when you leave. An identical export request reuses its entry. If the saved timeline, evidence, visuals or post copy changes before processing, queue the updated cut instead. A failed render can be retried once when its inputs still match. An interrupted job is shown as failed after the worker restarts; it does not run again unasked.

Only the project owner can see or download these **rough** bundles. Each includes the existing recording-kit MP4, timed script, draft SRT and credits/description, plus saved platform drafts when available. It does not include a thumbnail or carry an approval. Review the current cut before publishing; nothing is uploaded or posted automatically. The existing immediate preview/export is unchanged.

The on-server worker uses the application database plus a private `media_uploads/.render-jobs` directory that should be on the durable media volume. Keep the existing SQLite/media volumes private and project workers on the same local filesystem; use one ASGI worker so existing foreground renders share the same render lock. The queue allows 10 active jobs, up to five retained exports per project, and expires them after 48 hours. Background bundles are capped at 160 MiB each, with a 1.5 GiB storage cap and a 2 GiB minimum free-space reserve. Set `GPS_RENDER_JOBS_ENABLED=false` to disable background rendering (foreground export still works).

### Correct draft subtitles before publishing

After rendering a cut, open **Review caption wording** beneath the playback monitor. Choose a cue, listen from its start, and correct its wording to match your recording. Timestamps stay read-only: these are script-based timing guides, not automatic transcripts. Download the corrected SRT before continuing to Prepare post. Edits live in the current browser render only; another render starts a new review. The original MP4 (including any embedded draft captions) and rough recording kit are unchanged, so use the corrected sidecar SRT in the platform or editor and check timing there. Nothing is posted automatically.

### Content Desk: one story, independent editions

Open **Content Desk** after creating a project you own. Each story can keep a separate YouTube documentary (15-minute target), YouTube Short (60-second target), and Instagram Reel (60-second target). Start with checked lines or select and reorder the precise factual narration you want. Only supported factual lines with current original-report citations are eligible; unsupported, changed, disputed, and claim-ledger-only lines are excluded. Edit narration and run checks in Script before using new wording. The editions share source evidence but do not overwrite the original script, and a source or script change invalidates prior review. The editor must review the selected sequence and original evidence before downloading the cited text; this is not approval of a rendered video.

Save a private editorial playbook (audience, tone, hooks and preferred language) to consult while planning each edition. It is not submitted to a model and does not translate the original script. Add planned dates, record an actual publication after manual publishing, and record a dated performance snapshot (views, optional likes, comments and average retention, plus a takeaway). Calendar views track ideas, drafts, recorded reviews and manually reported publications. Publication records preserve their historical script and accept updated performance snapshots only. The Content Desk does not connect social accounts, generate unaudited claims, upload a video, publish, or fetch analytics. Existing production and publish tools remain unchanged.

Content Desk records are visible only to the project owner, even in shared workspaces; the playbook is account-private. Existing ownerless projects do not appear in the private desk. All data lives in additive database tables created at startup; no existing project or script is rewritten.
