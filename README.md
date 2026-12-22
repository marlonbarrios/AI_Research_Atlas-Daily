# AI Research Atlas

A daily-updated, interactive network visualization of recent AI/ML papers from arXiv.

## Use it online or locally

The **same interactive site** works in three ways — online (served), locally served, or straight from local files. No build step is needed to view it.

| Mode | How to open it | Interactive network, filters, search, trends, day pages, themes, About | Ollama summaries & chat | PDF saving + most-downloaded stats |
| --- | --- | --- | --- | --- |
| **Online (served)** | Open <https://marlonbarrios.github.io/ai-research-atlas-daily/> | Yes — full interactive app and every daily snapshot page | Often blocked from a hosted HTTPS page; run `./serve.sh` and open `http://localhost:8000` (direct calls need `OLLAMA_ORIGINS` + browser local-network permission) | PDF buttons open arXiv in a new tab; saving into `downloads/` needs the local server |
| **Local server** | `./serve.sh` → <http://localhost:8000> | Yes — full interactive app, all features | **Yes** — proxied by `./serve.sh` to Ollama (no CORS setup) | **Yes** — batch/single downloads into `downloads/`, progress, ledger and stats |
| **Local files (no server)** | Double-click `site/index.html` (or a page in `site/days/`) | Yes — works offline; data is inlined and switching snapshots opens that day's page | Direct browser call to Ollama; usually blocked from `file://` — use `./serve.sh` | PDF buttons open arXiv in a new tab |

**In short:** online hosting (or any static web server serving `site/`) and opening the files locally both give the full interactive Atlas; running `./serve.sh` locally adds PDF downloads, the most-downloaded category/topic statistics, and an Ollama proxy for local AI summaries and chat. Those two server-backed extras are the only mode-specific features — everything else behaves the same everywhere.

- **Online URL:** <https://marlonbarrios.github.io/ai-research-atlas-daily/> (repo: <https://github.com/marlonbarrios/ai-research-atlas-daily>).
- **Focus topics:** Mechanistic Interpretability and Recursive Self-Improvement are first-class topics alongside Safety & Alignment, LLMs, Reasoning, and 20 more.

## Features

- **Interactive map** — pan, zoom, drag, hover-to-spotlight, click papers for abstract/authors/DOI/arXiv/PDF links and related papers ranked by shared topics.
- **Filters & search** — filter by topics, the six arXiv categories and free text (press `/`); reset in one click.
- **Trends & relevance** panel — topic momentum vs the previous daily snapshot, sparklines across the archive, publication-date distribution, strongest topic pairs (click to filter), and download activity.
- **Trend lens** — fade papers older than the newest publication day, bright-ring fresh papers, and show rising-topic badges.
- **Daily day pages** — every snapshot gets its own standalone page and JSON; the **Snapshot** dropdown lists every day and works online, on `file://`, and with the local server.
- **Slow ambient motion** — after the force layout settles, nodes drift by ~1–3 px on long, unrelated cycles; the drift pauses while dragging and honors `prefers-reduced-motion`.
- **Light & dark themes** — toggle in the top bar; saved in the browser and applied to the network, details, trends and About page.
- **Ollama summaries & chat** — connect from the top-bar **Ollama** button to Ollama on your computer, pick any installed model, and summarize or chat (streaming) about papers you select in the network, one paper, the papers shown by your filters, or the whole snapshot. Shift-click papers in the network (or press **Add to Ollama selection** in a paper's details) to build the selection — picked papers get a violet ring and badge, and the top bar shows the count. The panel is a floating window you can drag by its header, recenter with a double-click, minimize, or close; **Download PDF** saves the whole conversation, with model and context details, as a PDF file.
- **PDF saving + stats (local server)** — downloads PDFs for shown papers into `downloads/` and reports the most downloaded category and topic.
- **About page** — explains what the Atlas is, how the pipeline works, and how to use it.

## Screenshots

| | |
| --- | --- |
| ![AI Research Atlas network with three papers selected for Ollama](screenshots/network.png) <br> **Daily network** — 351 papers, 24 topics, 492 links; three papers picked for Ollama (violet ring + check, top-bar count). | ![Picked papers in the network with the tooltip showing selection state](screenshots/network-selection.png) <br> **Picking in the network** — Shift-click (or Alt/⌘-click) papers to add or remove them; the tooltip confirms “✓ selected for Ollama”. |
| ![Paper details with the In Ollama selection button](screenshots/paper-details.png) <br> **Paper details** — arXiv, PDF and DOI links, abstract, related actions, and **✓ In Ollama selection**. | ![Floating Ollama window with model, scope and paper picker](screenshots/ollama-setup.png) <br> **Floating Ollama window** — connect to local Ollama, choose a model, and set the context to selected papers, shown papers, or the whole snapshot. |
| ![Ollama summary of three selected papers in the light theme](screenshots/ollama-light.png) <br> **Summaries & chat (light)** — a local model (`qwen2.5-coder:7b`) summarizes the three selected papers with headings and bullet lists. | ![The same conversation in the dark theme](screenshots/ollama-dark.png) <br> **Dark theme** — the same floating window in dark mode. |
| ![Follow-up answer with the Download PDF button](screenshots/ollama-followup.png) <br> **Follow-up questions** — ask about the picked papers and press **Download PDF** to save the thread. | ![Exported conversation PDF opened in Chrome](screenshots/ollama-pdf.png) <br> **Conversation PDF** — the exported 2-page PDF (title, snapshot, model, papers in context, formatted replies) opened in Chrome. |
| ![Mobile view of the floating Ollama window](screenshots/mobile-ollama.png) <br> **Mobile** — the floating window becomes a single-column sheet that fits the screen. | ![Mobile paper details with the In Ollama selection button](screenshots/mobile-details.png) <br> **Mobile selection** — open a paper and tap **Add to Ollama selection** to pick papers for Ollama on touch screens. |

## Using each mode

### Online (hosted)

Open <https://marlonbarrios.github.io/ai-research-atlas-daily/>. The site is fully static: `index.html`, `about.html`, `days/*.html`, `data/*` and the bundled `lib/force-graph.min.js`. Because data is stored in JSON files, the Snapshot dropdown, day pages, trends, themes and the About page all work on GitHub Pages, Netlify, any static web host, or any web server pointed at `site/`.

On the online copy, clicking **Download PDF** / **PDF ↗** opens the arXiv PDF in a new tab; batch saving into a folder on your computer is disabled because browsers cannot write to `downloads/` on a remote site. Run the local server for that.

### Local server (all features, including PDF saving)

```bash
./serve.sh            # http://localhost:8000  (use PORT=8080 ./serve.sh for another port)
```

`./serve.sh` serves the same `site/` folder and adds a small local API:

- `GET /api/health` — confirms the download service is available
- `GET /api/stats` — saved PDF totals, most downloaded category and topic
- `POST /api/download` — saves PDFs for shown papers into `downloads/` (3 workers, retries, existing files skipped)
- `GET /api/download/status?id=…` — polled by the page for progress
- `GET /api/ollama/tags` — proxies installed models from Ollama (`OLLAMA_HOST`, default `http://127.0.0.1:11434`)
- `POST /api/ollama/chat` — proxies a streaming chat request to Ollama and relays its NDJSON tokens

It never touches the network except to fetch PDFs from arXiv and to talk to the local Ollama server when you use the AI panel. Existing PDFs in `downloads/` are skipped and counted in `downloads/ledger.json`.

### Local files (offline, no server)

Open `site/index.html` directly, or any `site/days/<date>.html`. The latest snapshot and manifest are inlined into each page, so the network, filters, details, trends, themes and About page work with `file://`. If a day's JSON cannot be fetched (as happens with `file://`), choosing another snapshot opens that day's standalone generated page instead of downloading data. PDF buttons open arXiv.

### Ollama summaries & chat (local AI)

Open the **Ollama** panel from the top bar, press **Connect**, and pick one of the models installed in Ollama from the dropdown. Choose what to discuss — **Selected papers** (the papers you picked), **Shown by filters**, or **Whole snapshot** — then press **Summarize** or type a question.

- **Picking papers from the network:** Shift-click (or Alt/Option- or ⌘/Ctrl-click) any paper in the network to add or remove it from the Ollama selection without opening its details, or open a paper and press **＋ Add to Ollama selection**. Picked papers get a violet ring and check badge, the **Ollama** button shows how many are selected, and the picker inside the panel stays in sync. Adding a paper switches the context to **Selected papers**; **clear selected papers** empties it. You can keep picking while the AI window is open or minimized.
- **Floating window:** the panel sits centered over the network instead of docking to the side, so you can still read details and pick papers behind it. Drag its header to move it, double-click the header to recenter, press **–** to minimize it to just its header, and **×** (or `Esc`) to close. On narrow screens it fills the workspace.
- **Download the conversation as PDF:** once there are messages, press **Download PDF** to save the thread as `ai-research-atlas-ollama-<snapshot-date>.pdf` — a self-contained PDF (no external libraries) with the paper list in context, model name, roles and formatted replies.
- **Reading the replies:** long contexts are trimmed to fit the model (the panel says how many papers fit), replies stream token by token while the model writes, **Stop** cancels generation, **Clear** starts a fresh thread, and the endpoint and chosen model are remembered in the browser.

- **With `./serve.sh`** the local server proxies `/api/ollama/tags` and `/api/ollama/chat` to Ollama, so the page works with no browser CORS setup. The upstream defaults to `http://127.0.0.1:11434`; override it with `OLLAMA_HOST=http://host:port ./serve.sh`. `ATLAS_OLLAMA_TIMEOUT` (seconds, default `900`) caps a streaming request.
- **On the static site** (GitHub Pages or `file://`) the panel can try a direct browser call to Ollama at `http://localhost:11434` (editable in the panel). This only works if Ollama allows the page's origin (`OLLAMA_ORIGINS=https://marlonbarrios.github.io`, or `OLLAMA_ORIGINS=*` on a trusted machine) **and** the browser lets the page reach `http://localhost` (some versions block it as mixed content or require local-network permission; `file://` pages send a `null` origin). If the direct call fails, the panel says so — run `./serve.sh` and open `http://localhost:8000`; the local proxy works reliably in every browser.
- **Privacy:** only the selected paper metadata, abstracts and your questions are sent, and only to the Ollama server you connect to on your own computer. Nothing goes to this site's host or any third party.

## Refresh & publish online

```bash
./refresh.sh          # fetch arXiv → retag → rebuild site/ → publish online
./publish.sh          # push the current site/ to GitHub Pages (gh-pages branch)
ATLAS_PUBLISH=0 ./refresh.sh   # local refresh without publishing
```

`refresh.sh` runs `fetch_arxiv.py` (recent papers per category, merged by arXiv ID) then `build_graph.py` (keywords → topics → graph → manifest → day pages → `site/index.html` → filled `about.html`), then calls `publish.sh`. Logs go to `logs/refresh.log`.

**Publishing defaults:** `publish.sh` targets `git@github.com:marlonbarrios/ai-research-atlas-daily.git`, branch `gh-pages`, served at <https://marlonbarrios.github.io/ai-research-atlas-daily/>. Each run replaces the root of `gh-pages` with the built `site/` plus `.nojekyll`, commits and pushes (with retries). A sparse cache under `~/Library/Caches/ai-research-atlas-gh-pages` keeps publishes small. Override the repo, branch, URL or cache in `publish.conf` (copied from `publish.conf.example`) or with environment variables. Set `ATLAS_PAGES_REPO=none` to skip publishing.

The source project lives on the default `mondrian` branch; `gh-pages` contains only the generated website. A push triggers GitHub Pages to update the hosted site in about a minute.

**Daily refresh on GitHub (no Mac required):** `.github/workflows/daily.yml` runs the same pipeline on GitHub's servers every day at **06:00 America/New_York** (two UTC schedules plus a New York-hour guard handle daylight saving). It checks out the `mondrian` source, restores earlier day snapshots from `gh-pages`, runs `fetch_arxiv.py` and `build_graph.py`, and publishes `site/` to `gh-pages`. The hosted site therefore keeps updating even when this Mac is asleep or offline. The workflow also runs when source files that shape the site (`template.html`, `about.html`, `build_graph.py`, `topics.json`, `config.json`, `fetch_arxiv.py` or the workflow itself) are pushed to `mondrian`, so code changes go live without a manual `./publish.sh`. Run it on demand from the repo's **Actions → Daily refresh → Run workflow**, or watch its status at <https://github.com/marlonbarrios/ai-research-atlas-daily/actions/workflows/daily.yml>.

`fetch_arxiv.py` is bounded by `request.max_total_seconds` (default 600 s, per-request timeout 30 s, 3 attempts), so a slow arXiv response can no longer hang a refresh indefinitely; any categories skipped at the deadline are listed in the snapshot's `failures` field while the rest of the site still builds. If fetching fails completely, the previous local and online sites stay intact. If publishing fails, the local site is still rebuilt and the failure is logged; running `./publish.sh` later pushes the same site.

An optional local OpenCode automation can also run `./refresh.sh` on this Mac at 06:00 America/New_York; it is redundant once the GitHub workflow is active and is kept paused to avoid duplicate publishes.

## Files

| File | Purpose |
| --- | --- |
| `config.json` | arXiv categories, per-category limits, queries and API request settings |
| `topics.json` | 25 editable topics: names, colors and keywords (title matches weigh 4×, abstract 1×; score ≥ 3 required; max 2 topics per paper) |
| `fetch_arxiv.py` | Fetches recent papers from the arXiv API → `data/raw/papers-<date>.json`, `data/raw/latest.json` |
| `build_graph.py` | Tags papers, builds graph JSON, manifest, standalone day pages, latest `index.html`, and copies/fills `about.html` |
| `template.html` | App shell (styles + force-graph app, floating Ollama summaries/chat window with network selection and built-in PDF export; snapshot data is inlined at build time) |
| `about.html` | About this project page (copied to `site/about.html` with live counts/dates) |
| `site/` | Generated static site: `index.html`, `about.html`, `days/<date>.html`, `data/manifest.json`, `data/days/*.json`, `data/latest.json`, `lib/force-graph.min.js` |
| `serve.py` / `serve.sh` | Local server: static site + `/api/health`, `/api/stats`, `/api/download`, `/api/download/status`, plus the Ollama proxy `/api/ollama/tags` and `/api/ollama/chat` |
| `download_pdfs.py` | PDF downloader, ledger and stats; also a CLI |
| `refresh.sh` | Daily wrapper: fetch + build + publish (if configured), logged to `logs/refresh.log` |
| `publish.sh` / `publish.conf.example` | Publishes `site/` to the `gh-pages` branch of `marlonbarrios/ai-research-atlas-daily`; optional overrides |
| `.github/workflows/daily.yml` | GitHub Actions daily refresh at 06:00 America/New_York: fetch → build → publish `site/` to `gh-pages` |
| `downloads/` | Saved PDFs + `ledger.json` (created by the first local download; local only) |
| `screenshots/` | Screenshots used in this README (network selection, floating Ollama window, exported PDF, mobile) |
| `LICENSE` | MIT license text |

## Categories

`cs.AI` (80), `cs.LG` (90), `cs.CL` (70), `cs.CV` (80), `stat.ML` (50) and `cs.PHYS` (50) — `cs.PHYS` bundles `physics.data-an`, `physics.comp-ph`, `physics.gen-ph`, `physics.soc-ph`. Limits live in `config.json`.

## PDF downloads from the terminal (local)

```bash
python3 download_pdfs.py --stats
python3 download_pdfs.py --id 2612.29329
python3 download_pdfs.py --day 2026-12-19 --topic "Mechanistic Interpretability" --limit 10
python3 download_pdfs.py --group cs.LG --limit 5
python3 download_pdfs.py --all --limit 20
```

Options: `--id` (repeatable), `--day`, `--topic`, `--group`, `--search`, `--all`, `--limit`, `--workers`, `--delay`, `--out`, `--stats`. Files land in `downloads/<arxiv_id>.pdf`; existing files are skipped and counted. This works locally regardless of whether the site was opened online, via `serve.sh`, or from disk.

## Editing topics

Edit `topics.json`, then run `python3 build_graph.py` to retag the latest snapshot instantly and rebuild the site (`./publish.sh` to push). Keywords are normalized (lowercase, hyphens treated as spaces, whole-word boundaries), so `vision-language` and `vision language` are equivalent. `max_tags_per_paper`, `min_score`, `title_weight` and `abstract_weight` live at the top of the file.

## Notes

- Tagging is keyword-based and deliberately transparent; papers that miss every topic fall back to **Other**.
- The About page is in the top bar and sidebar in every mode (online at <https://marlonbarrios.github.io/ai-research-atlas-daily/about.html>, locally at `site/about.html`).
- The site is static and has no trackers or external scripts. The only network calls are to arXiv (paper metadata and PDFs), your chosen hosting provider, and — only when you open the Ollama panel — an Ollama server on your own computer. The conversation PDF is generated entirely in your browser.

## License

MIT License

Copyright (c) 2026 Marlon Barrios Solano

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
