```text
    █ ▄▀▀▀▄ █▀▀▀▄ █▀▀▀▀  ▀█▀  █▄  █ █▀▀▀▄ █▀▀▀▀ █▀▀▀▄
    █ █   █ █▄▄▄▀ █▄▄▄    █   █▀▄ █ █   █ █▄▄▄  █▄▄▄▀
█   █ █   █ █   █ █       █   █  ██ █   █ █     █ ▀▄
 ▀▀▀   ▀▀▀  ▀▀▀▀  ▀      ▀▀▀  ▀   ▀ ▀▀▀▀  ▀▀▀▀▀ ▀   ▀
```

**Collect the job postings of the companies you care about, then let your AI agent find the ones that fit you.**

`jobfinder search` fetches the postings of the careers pages of about 270 companies (Greenhouse, Lever, Ashby, Workable, Teamtailor, Welcome to the Jungle, Homerun, SmartRecruiters, Eightfold and Workday job boards), keeps the ones that match your locations and keywords, and stores them in a SQLite database on your machine. Then you browse that database:

- **with your AI agent** (Claude Desktop, any MCP client, Claude Code, one running a local model too), through the `jobfinder mcp` server: it finds the postings that fit you (*"read my profile and find the postings that fit it"*), and writes your CV for one of them, as a PDF, from your own CV and with nothing made up (*"write my CV for the Acme backend posting"*);
- **in your terminal**, with the `jobfinder tui` dashboard (needs the `tui` extra).

Scoring each posting against your profile is optional: by an LLM through OpenRouter, by a local model with Ollama, or by your agent.

- Searching and browsing need no account and no API key.
- Your postings, likes and applications live in one SQLite file on your machine.
- Everything is configurable, in plain files: what to look for, the companies to follow, the LLM and its scoring rubric, the format of the CVs your agent writes. See [Configuration](#configuration).

<img width="829" height="672" alt="claude-python-postings" src="https://github.com/user-attachments/assets/05aaf838-b5b7-4803-b99d-ae182e5ff1a2" />

## Quick start

Python 3.13 or newer is required. Install it as a command with [uv](https://docs.astral.sh/uv/), which also fetches Python 3.13 if you do not have it (with `pipx`, Python 3.13 must already be installed):

```bash
uv tool install "jobfinder @ git+https://github.com/dutrieut/jobfinder"
```

**1. Say what you look for.**

```bash
jobfinder init             # writes your editable files, and tells you where they are
jobfinder edit config      # opens one in your editor: config, profile, cv...
```

Edit `config.yaml`: your locations and the keywords of the titles you want; the search keeps only the postings that match them. Then `profile.md` (`jobfinder edit profile`): who you are and what you look for, which your agent reads to judge the postings (and so does the scoring). And `cv.yaml` (`jobfinder edit cv`), your full CV, if you want your agent to write your CV for a posting. You never need to look for these files: [`jobfinder edit`](#edit) opens them where they are. There is no search by default: until `config.yaml` says what to look for, `jobfinder search` stops and tells you to write it. Everything else has built-in defaults.

**2. Fill your database.**

```bash
jobfinder search
```

It fetches every company concurrently and stores the new postings in `jobfinder.db`, in your data directory. Run it again whenever you want the new ones: it adds what is new and removes what was taken down, except the postings you liked or applied to. Details in [`search`](#search).

**3. Browse it with your agent**, for instance Claude Desktop: add the `jobfinder` server to its configuration (see [the AI agent](#the-ai-agent-mcp)), restart it, then ask *"read my profile and find the postings that fit it"*. The same section covers the other clients, Claude Code included, and what the agent can do. Or use [the dashboard](#the-dashboard).

`jobfinder --version` prints the installed version (give it when you report a problem: `0.2.1.dev3+g3fa9c1d` names the exact commit), `jobfinder -h` and `jobfinder <command> -h` the options.

## Updating

```bash
uv tool upgrade jobfinder
```

It installs the latest state of `main`, with the new companies of the built-in list. If you installed a version (`@v0.2.0`), install the new one instead, with its tag: `uv tool install --force "jobfinder @ git+https://github.com/dutrieut/jobfinder@vX.Y.Z"`.

**On Windows, stop the MCP server first.** Windows cannot replace `jobfinder.exe` while your agent runs it, and the update fails with *"failed to remove file `...\jobfinder.exe`: The process cannot access the file because it is being used by another process (os error 32)"*. Close your client (Claude Desktop, Claude Code...) or disconnect the server (`/mcp` in Claude Code), update, then start it again.

**Then run `jobfinder init`.** It writes the files that a new version adds (`cv.yaml` came with 0.5.0) and leaves the ones you have alone.

**From 0.4 to 0.5, your CV moves from `cv.md` to `cv.yaml`.** The dates, employers and degrees of a CV now come from a structured file, so that your agent can no longer change them. `jobfinder init` writes the `cv.yaml` template; ask your agent to fill it from your `cv.md` (*"convert my cv.md to my cv.yaml, following the template"*), then run `jobfinder edit cv` to read it over. `cv.md` is no longer read. The `cv.max_pages` key of `config.yaml` is gone too, a CV being one page: delete that line if you wrote it, or the file is reported as invalid. The PDFs are now printed by Chromium: run `playwright install chromium` once (see [A CV for a posting](#a-cv-for-a-posting)).

## The AI agent (MCP)

`jobfinder mcp` is an [MCP](https://modelcontextprotocol.io) server: your agent reads the stored postings, your profile and your rubric, and finds the ones that fit you, scored or not. It searches words in the descriptions, narrows by date, sector or score, reads the promising postings in full, and tells you why they fit. It can also score them against your rubric, with no API key (see [Scoring](#scoring-optional)), like the postings you pick and mark the ones you applied to, as the dashboard does, and [write your CV for a posting](#a-cv-for-a-posting), as a PDF. That is all it writes: it deletes nothing, and fetches nothing from the job boards (run `jobfinder search` for that).

With a client that supports [MCP Apps](https://modelcontextprotocol.io/seps/1865-mcp-apps-interactive-user-interfaces-for-mcp), such as Claude Desktop, you get more than text: during the conversation, the agent opens an interface in the chat to browse your postings, with their score, and to like them or mark them as applied (see *The jobs view* below). The two work together: the posting you select in the list is passed to the agent, so you can talk about it right away, with *"what do you think of this one?"* or *"does it fit my profile?"*, without naming it or pasting anything. Here it is in Claude Desktop:

https://github.com/user-attachments/assets/c219b58e-ed2d-48ee-84b9-0abec4f05b78

**Claude Desktop, and the clients like it.** In Claude Desktop, open *Settings*, *Developer*, *Edit Config*, and add the server to the file that opens:

```json
{ "mcpServers": { "jobfinder": { "command": "jobfinder", "args": ["mcp"] } } }
```

Then quit Claude Desktop completely and start it again. Any client that supports MCP Apps and is configured with such a file works the same way, and shows the jobs view.

**With a local model.** Any client that starts its MCP servers over stdio works the same way, whatever its model, local ones included (for instance [LM Studio](https://lmstudio.ai), or [Goose](https://block.github.io/goose/) with Ollama): give it the command `jobfinder` with the argument `mcp`. The server opens no port and makes no network request: it reads your database and your files, and only your client talks to its model. With a local model, your profile and your postings never leave your machine; only `jobfinder search` needs the internet, to fetch the postings.

**Claude Code.** Add the server with:

```bash
claude mcp add jobfinder --scope user -- jobfinder mcp
# with other directories, the global options go before `mcp`:
claude mcp add jobfinder --scope user -- jobfinder --config <dir> --data <dir> mcp
```

`--scope user` makes it available in every folder you open Claude Code in. Claude Code does not support MCP Apps, so it cannot show the jobs view: the answers are purely textual, the agent lists the postings in the conversation, and the exchanges are less interactive. Everything else works the same, the likes, the scoring and the CVs included.

Then talk to your agent as usual, for instance:

- *"Read my profile, then find the Python backend postings found this week that fit it."*
- *"Which companies does jobfinder follow in fintech? Show me their newest postings."*
- *"Give me the details of the best scored posting and explain its score."*
- *"Score the 20 newest postings that are not scored yet."*
- *"Like the three you found most relevant."* Then, next time: *"show me the postings I liked"*.
- *"Write my CV for the Acme backend posting."*

| Tool | What the agent gets |
|---|---|
| `list_jobs` | One page of short entries (title, company, location, link, score, liked / applied / expired, when jobfinder found it) and the total. Filters: `text` (whole words in the title, the location or the description, `text_mode` `any` or `all`, with the passage where they appear), `found_since`, `scored`, `min_score`, `liked`, `applied`, `expired`, `ats`, `company`, `tags`; `sort` by score or date; `limit` (1-200, 50 by default) and `offset` |
| `show_jobs` | Opens the jobs view (see below) on the first page of your postings, with the same filters as `list_jobs` (`q`, `uids`, `text`, `liked`, `applied`, `scored`, `min_score`, `company`, `sort`, `limit`); for a client with no such view (Claude Code for instance), the same page as `list_jobs` with a `notice` telling the agent to present the jobs itself |
| `get_job` | One posting: its description as Markdown, the extra fields its job board sent (the remote policy, the salary or the team, when it gives them), your marks, the justification of each criterion of its score, and who gave it (`agent` or the LLM model asked), with the model that answered when you asked a router such as `openrouter/auto` |
| `get_profile` | Your `profile.md` |
| `get_rubric` | Your rubric, as the scoring model reads it (without the weights) |
| `list_companies` | The companies searched, with their slug and sectors |
| `set_liked` | Likes a posting (`liked: true`) or removes the like (`false`), and returns the posting |
| `set_applied` | Marks a posting as applied to (`applied: true`) or removes the mark (`false`), and returns the posting |
| `score_job` | Stores the agent's answer to your rubric for a posting (a level and a justification per criterion, yes or no per knockout), computes its 0-100 score from the weights and returns the posting; replaces its previous score |
| `get_cv` | Your `cv.yaml`, its entries with their `id`, and the format of the CVs to write: the sections allowed, in their order (`allowed_sections`), the maximum of pages, the language |
| `write_cv` | Lays out as a PDF the CV the agent wrote for a posting, and returns the path of the file; refuses a CV longer than the maximum of pages, or with a section out of the format (a section of the format that your CV has nothing for is left out); replaces the CV written before for the posting. It takes the `uid` of a stored posting, or the company and the title of one you gave your agent in the chat |

**The jobs view.** In a client that supports [MCP Apps](https://modelcontextprotocol.io/seps/1865-mcp-apps-interactive-user-interfaces-for-mcp), such as Claude Desktop, ask for it (*"show me my liked postings"*) and `show_jobs` opens a page in the conversation (the page comes from [jobfinder-ui](https://github.com/dutrieut/jobfinder-ui)): your postings with their score, a search in the title and the company, a filter (liked, applied, not scored) and a sort; then, for the posting you pick, its description, the justification of its score, and buttons to like it, mark it as applied and open the offer. The job you pick is also told to the agent, so you can ask about *this posting* in the chat. It uses the tools above, so it shows and changes the same data as the agent and the dashboard.

The likes and applications are the same as in the dashboard, which shows them at its next reload (`r`), and a posting you liked or applied to is kept when it leaves its job board. Marking a posting again keeps the date of the first time. Your agent asks you before it calls a tool that writes, unless you allowed that tool for good.

Your files are read at each call, so a change of the profile, the rubric or the CV needs no restart, and a problem (no `profile.md`, an invalid `matching.yaml`) comes back to the agent as a message saying what to fix. The database is shared with the dashboard and `search`, which can run at the same time.

### A CV for a posting

Your agent writes your CV for a posting from your `cv.yaml` only: it picks the entries that fit the posting by their `id`, words them for it, and never states anything that `cv.yaml` does not (your `profile.md` is not read for this). The dates, employers, schools and degrees are copied from `cv.yaml`, never from what the agent writes: a CV that names an entry you do not have, or a technology or skill you did not list, is refused. jobfinder lays it out, so every CV has the same clean format whatever the agent: one column, standard titles, the dates on the right, text that the software of the recruiters can read (it is real text in the PDF, nothing only in an image).

- A CV is **one page**, always: it is laid out to be dense and readable, with your name, role, contact and latest degrees at the top. The other settings are the `cv` section of [`config.yaml`](#cv-cvyaml-and-the-cv-section-of-configyaml): the sections and their order, English or French, and the layout.
- The posting can be one that jobfinder does not store (it is outside your search, or you found it elsewhere): paste it in the chat, and the agent writes the CV from what you gave it. The file is then named after the company and the title.
- A CV that does not fit the page is first tightened by the layout (a slightly smaller type and tighter spacing, in two steps), and only then refused: the agent shortens it by itself. The agent is told to pick what matters most for the posting, in short sentences.
- Your email and your links can be clicked. A link shows as you wrote it in `cv.yaml`, `github.com/you` for instance, and leads to `https://github.com/you`.
- The agent is told how full the page is and what it left out of your CV, so it can fill the page (not leave a third of it empty) and keep your education, languages and interests, which take a line each. A CV that does not fit is refused with how much to cut.
- The PDF goes to your Downloads folder, named after the company and the posting (`cv-acme-4012.pdf`); writing the CV of the same posting again replaces it. The agent tells you where it is.
- **The PDF is printed by Chromium** (through [Playwright](https://playwright.dev/python/)), which is not part of jobfinder: install it once, in the environment where jobfinder is installed, with `playwright install chromium` (`uv run playwright install chromium` from a clone; about 150 MB). Without it, the agent gets an error saying so. Any character your fonts have is written.

## The dashboard

```bash
jobfinder tui
```

It needs the `tui` extra.

```bash
uv tool install "jobfinder[tui] @ git+https://github.com/dutrieut/jobfinder"
```

A terminal view of the same database: the postings in a list (`♥` liked, `✓` applied, the score), the selected one in full on the right, and a sidebar to filter and sort them. Details in [`tui`](#tui).

| Key | Action |
|---|---|
| `↑` `↓` | Move in the list |
| `/` | Search in the title or the company |
| `f` | Show or hide the sidebar |
| `l` | Like or unlike the job |
| `a` | Mark the job as applied to, or remove the mark |
| `o` | Open the offer in the browser |
| `s` | Score the selected job |
| `x` | Cancel the scoring run |
| `r` | Reload the jobs from the store |
| `q` | Quit |

## Scoring (optional)

Without scoring, your agent and the dashboard show every posting found. Scoring rates each one from 0 to 100 against your profile, with a rubric you can tune (`matching.yaml`, see [Rubric](#rubric-matchingyaml)): the criteria (role, skills, seniority, conditions, pay) and the knockouts that reject a posting. Three ways:

- **With an LLM through OpenRouter.** Get a key (a free model is the default), then:

  ```bash
  export OPENROUTER_API_KEY=...
  jobfinder score       # or `s` on a posting in the dashboard
  ```

  The scores are stored: the dashboard sorts by them, your agent filters and sorts on them (`min_score`), and a posting is scored again only when something changed. Only the posting (its description and the extra fields its job board sent) and your profile go to the LLM. Details in [`score`](#score).

- **With a local model through [Ollama](https://ollama.com)**, no API key, and nothing leaves your machine. Pull a model, then say so in your `config.yaml`:

  ```bash
  ollama pull qwen3:8b
  ```

  ```yaml
  llm:
    client:
      provider: ollama
      model: qwen3:8b
      # url: http://localhost:11434/v1   # the default; another machine running Ollama
    service:
      max_async_requests: 1   # a local model answers one posting at a time
  ```

  Then `jobfinder score` (or `s` in the dashboard). The model's answer is constrained to the rubric's JSON schema, so even a small model gives a valid one. **Raise the context length of Ollama first**: set `OLLAMA_CONTEXT_LENGTH=8192` (or more) before `ollama serve`, or set it in the settings of the Ollama app. A prompt (your rubric, your profile and one posting) is about 3,000 to 7,000 tokens, and Ollama cuts what goes over its context length without telling: the model would then score a truncated posting. Ollama has to be running while you score.

- **With your agent**, no API key needed. Ask it, for instance, *"score the 20 newest postings that are not scored yet"*: it reads your rubric and your profile (`get_rubric`, `get_profile`), reads each posting (`get_job`) and answers the rubric for it with `score_job`. It answers the same grid as the LLM, and the 0-100 score is computed in code from your weights, so its scores and the LLM's are comparable and show the same way in the dashboard. Each posting costs some of your agent's usage, so ask it for a few dozen at a time rather than all of them.

The scores of the LLM (OpenRouter or Ollama) and of your agent are stored the same way, and a posting has one score at a time. They are not replaced the same way:

- `jobfinder score` (or `s` in the dashboard) scores a posting again only when something changed since its score: the model, your profile, your rubric or the posting. Otherwise it leaves it as it is, even when you name it with `--uid`. It keeps the scores your agent gave whatever the model, so it does not pay to redo them.
- Your agent replaces the score of every posting it scores, up to date or not, whoever gave it.

### Rubric: `matching.yaml`

The built-in rubric is `src/jobfinder/defaults/matching.yaml`: five weighted criteria (role fit, skills, seniority, work conditions, compensation), each with an anchored 0-3 scale, and two knockout questions. Your `matching.yaml` only needs the keys you change. Naming one criterion, or one level of one scale, is enough; texts and lists (`knockouts`) are replaced as a whole. For example, to weigh the salary less and say how far a seniority gap may go:

```yaml
version: 2
criteria:
  compensation:
    weight: 0.5
  seniority_fit:
    scale:
      1: Noticeably off, a gap of three years or more.
```

Bump `version` whenever you change it. Scores are also computed again when the content of the rubric changes, so the old ones are never mixed with the new ones. The criteria and knockouts expected in the answer are fixed by `src/jobfinder/scoring/llm_answer.py`: you can change their weights, questions and scales, but adding, renaming or removing one means editing that file too.

## Configuration

The application ships with defaults for everything but what only you can say: what to look for (the `search` section of `config.yaml`), your profile and your CV. The defaults are the settings (`config.yaml`), a list of about 180 companies (`companies.yaml`) and the scoring rubric (`matching.yaml`). You **override** them with files of the same name in your configuration directory, which only need to contain what you change. `jobfinder init` writes starting points there, each one explained and with a real use case to uncomment; it never overwrites an existing file unless you pass `--force`.

### Which files, and how they combine

| File (in your config directory) | Required? | What it does |
|---|---|---|
| `config.yaml` | its `search`, to search | Your settings, merged over the built-in ones: mappings are merged key by key, **lists are replaced**. `search` has no built-in value. |
| `companies.yaml` | no | Your companies, **added** to the built-in ones. A company with the same `slug` (under the same ATS) replaces the built-in one. |
| `matching.yaml` | no | Your changes to the built-in rubric, merged like `config.yaml`: mappings key by key, texts and lists replaced. See [Rubric](#rubric-matchingyaml). |
| `profile.md` | to score | Your profile, sent with every scoring call. There is no built-in one. |
| `cv.yaml` | to write a CV | Your full CV, the facts from which your agent writes one for a posting. There is no built-in one. |

Every file is validated when the program starts: an unknown key (a typo) or an invalid value stops it with a message that names the key and the directory, before any request is made.

### Where the files are

| | Windows | Linux | macOS |
|---|---|---|---|
| Config | `%APPDATA%\jobfinder` | `~/.config/jobfinder` | `~/Library/Application Support/jobfinder` |
| Data (the database, the dashboard's logs) | `%LOCALAPPDATA%\jobfinder` | `~/.local/share/jobfinder` | `~/Library/Application Support/jobfinder` |

To use other directories, pass `--config <dir>` / `--data <dir>` **before** the subcommand, or set the environment variables `JOBFINDER_CONFIG_PATH` / `JOBFINDER_DATA_PATH` (the command line wins). `jobfinder init` prints the directories it uses, and `jobfinder edit <file>` opens a file of the config directory in your editor.

### Search: `config.yaml`

The one section you must write is `search`: there is no built-in one, and `jobfinder search` stops until you write yours (`jobfinder edit config`).

```yaml
search:
  # A job is kept if its location AND its title each match one of these terms,
  # and its title matches none of exclude_keywords.
  locations: [Paris, Ile-de-France]
  title_keywords: [Engineer, Backend, Python]
  exclude_keywords: [Intern, Sales]
```

Matching is case-insensitive and on whole words (`Go` matches "Go Developer" but not "Django"); accents are **not** ignored (`Ile-de-France` and `Île-de-France` are different terms). A job without a location or without a title is never kept.

The keys you may want to change, with their built-in values; write only those you change (the others are in `src/jobfinder/defaults/config.yaml`):

```yaml
http:
  timeout_s: 20            # timeout of each request, in seconds
  max_async_requests: 5    # requests in flight at the same time
  ats_max_failures: 3      # companies of one ATS failing in a row before it is given up

llm:
  client:
    provider: openrouter   # or ollama, for a local model (see Scoring)
    model: openrouter/free
  service:
    max_async_requests: 5  # LLM calls in flight at the same time
```

If an unreliable connection makes `search` give up an ATS too early, raise `ats_max_failures`.

Secrets (API keys) never go in these files: use environment variables. Scoring through OpenRouter needs the one named by `llm.client.api_key_name` (`OPENROUTER_API_KEY` by default); Ollama needs none, and ignores `api_key_name`.

### Companies: `companies.yaml`

```yaml
ats:
  greenhouse:
  - name: Foo
    slug: foo
    tags: [ fintech, payments ]   # optional sectors, for the dashboard's filter
  lever:
  - name: Qux
    slug: qux
```

Your companies are added to the built-in ones. To change the name or the sectors of a built-in company, list it again with the same `slug`. A built-in company cannot be removed; use `jobfinder search --company <slug>` to look at one company only.

The supported ATS, with their key under `ats`:

| ATS | Config key | Slug, in the URL of the job board |
|---|---|---|
| Greenhouse | `greenhouse` | `boards.greenhouse.io/<slug>` |
| Lever | `lever` | `jobs.lever.co/<slug>` |
| Ashby | `ashbyhq` | `jobs.ashbyhq.com/<slug>` |
| Workable | `workable` | `apply.workable.com/<slug>` |
| Teamtailor | `teamtailor` | `<slug>.teamtailor.com` |
| Welcome to the Jungle | `welcomekit` | the `organization_reference` of its embed (`welcomekit.co/api/v1/embed?organization_reference=<slug>`), a short code such as `a8KoLro` |
| Homerun | `homerun` | `feed.homerun.co/<slug>` |
| SmartRecruiters | `smartrecruiters` | `jobs.smartrecruiters.com/<slug>` (capitals matter) |
| Eightfold | `eightfold` | `<slug>.eightfold.ai`, plus `domain`, the domain of the company (`microsoft.com`) |
| Workday | `workday` | `<slug>.<dc>.myworkdayjobs.com/<site>`, plus `dc` (`wd3`) and `site` |

To find the **slug** of a company, open its careers page: it is the identifier in the URL of the job board. Eightfold and Workday also need the extra keys of their row, on the company:

```yaml
  workday:
  - name: Airbus
    slug: ag
    dc: wd3
    site: Airbus
```

A company without the keys of its ATS makes the search stop before any request, with a message naming the company and the missing keys.

Workday only lists the 2000 newest postings of a company: older ones are not seen, and are deleted from your database as any posting that left its job board.

### Profile: `profile.md`

Your target roles, skills, experience, work conditions and deal-breakers. It is sent with every call, so keep it compact and leave out personal details (name, phone, email): free LLM endpoints may log prompts. The template is the profile of a fictional person, to show the expected detail: replace it with yours and remove its `TODO` line, since scoring warns while one remains. `jobfinder edit profile` opens it in your editor.

### CV: `cv.yaml` and the `cv` section of `config.yaml`

`cv.yaml` is your CV, the only source of the CVs your agent writes: every job and mission with its dates, what you did and its results, your projects, education, skills, languages. Write everything, the agent chooses for each posting; a result you leave out never appears in a CV. Every job, mission, project, degree and certification has an `id`, unique in the file, by which the agent picks it; dates are `YYYY-MM`, and an `end` left out means *ongoing*. The template, with the CV of a fictional person, explains each key: replace its content with yours. An invalid file is reported with the key at fault when the agent reads it. Only the agent reads it, never the scoring.

To change it, run `jobfinder edit cv`: it opens `cv.yaml` in your editor, wherever your config directory is. The agent reads it again at each call, so the next CV it writes takes your change into account, with no restart.

The format of the CVs, in `config.yaml`:

```yaml
cv:
  sections: [ summary, experience, projects, skills, education, languages, interests ]
  language: en              # en or fr: the titles and the dates
  layout: classic           # the look of the PDF: a folder of jobfinder/cv/layouts/
  output_dir: ~/Documents/CV   # not set: your Downloads folder
```

`sections` is the list of the sections to write, in the order of the PDF, among `summary`, `experience`, `projects`, `skills`, `education`, `certifications`, `languages` and `interests`. A section your `cv.yaml` has nothing for, projects for instance, is simply left out; the summary right under your title has no title of its own. The jobs and the missions are put latest first, whatever order the agent gives. The `cv` section is read when `jobfinder mcp` starts: restart the server after changing it.

A CV is always one page; there is no setting for it. The layout tightens itself in two steps (the `density-1` and `density-2` looks of its style) before a CV is refused, and the top of the page shows the two latest degrees of the `education` section, which then only lists the older ones.

A layout is a template and its style, `cv.html` and `style.css` in a folder of `src/jobfinder/cv/layouts/`: to try another look, copy `classic`, change it and name it in `layout`.

## Commands

Global options go **before** the subcommand: `jobfinder --config <dir> --data <dir> search`.

### `init`

```bash
jobfinder init [--force]
```

Creates the configuration and data directories and writes the five template files (`config.yaml`, `companies.yaml`, `matching.yaml`, `profile.md`, `cv.yaml`) into the first one. Files that exist are left alone; `--force` overwrites them. It ends with the paths of `profile.md` and `cv.yaml`, the two files to fill in.

### `edit`

```bash
jobfinder edit {profile,cv,config,companies,matching}
```

Opens one of your files in your editor: the one of the `VISUAL` or `EDITOR` environment variable (`code --wait`, `notepad`, `vim`…), else the application of your system for the file. A file that does not exist yet is not created: run `jobfinder init` first. It needs no valid config, so it opens a `config.yaml` that has an error, to fix it.

### `search`

```bash
jobfinder search [--ats greenhouse] [--company <slug>] [--dry-run]
```

Fetches every configured company concurrently, filters the jobs, then:

1. adds the jobs that are not stored yet and logs how many are new, company by company;
2. deletes the stored jobs that are no longer listed (and their scores), except the ones you liked or applied to: those are kept and marked as expired, and restored if they are listed again.

Details:

- Already stored jobs are never modified: a job is identified by its uid, `ats:slug:id`.
- **A company that cannot be fetched** (HTTP error after the retries, unreadable response) keeps all its stored jobs: not seeing them says nothing about whether they still exist. The same goes for a company that is **skipped** because its ATS was given up (see `http.ats_max_failures`): it is logged as `lever/acme : skipped, ATS looks down`. A company removed from your files has its jobs deleted.
- **When an ATS is down**, the log shows each failed attempt (`https://api.lever.co/v0/postings/acme?mode=json : attempt 2/6 got HTTP 504`), then once `api.lever.co : 3 companies failing, the host seems down: it is no longer queried`, then one line per skipped company. The other ATS are searched as usual and nothing is lost: run `search` again later, or `search --ats lever` to retry only that one.
- The last log line sums the run up and tells the two cases apart: `Summary: 12 new offer(s), 1 target(s) failed, 3 target(s) skipped`.
- `--ats` and `--company` restrict the search to one ATS or one company. Nothing is deleted in that case.
- `--dry-run` writes nothing. It logs what would be new (the jobs not stored yet, not the whole listing) and what would be deleted.

### `score`

```bash
jobfinder score [--uid <ats:slug:id>]
```

Scores every stored job, or only `--uid`. A job is **scored again only if something changed**, even when given with `--uid`: the model, the rubric `version`, the content of the profile or of the rubric, or the content of the job, its description and the extra fields its job board sent included (so moving to another model, an Ollama one for instance, scores every job again). A score your agent gave is kept whatever the model. Expired jobs are skipped unless given with `--uid`.

The uid of a posting is `<ats>:<company slug>:<id>`, `greenhouse:acme:4012` for instance. The [dashboard](#tui) shows it in the detail of the selected posting, under the link to the offer; your agent gets it with every posting it lists or reads (`list_jobs`, `get_job`), so you can ask it: *"What is the uid of the Acme backend posting?"*

- The LLM answers one integer per criterion (0-3, or `null` when the posting does not say enough) and a yes/no per knockout, each with a justification. The answer is validated strictly; a markdown fence around it is tolerated.
- The score is `100 * sum(weight * level) / (max_level * sum(weight))`, over the criteria that are not `null`. Any triggered knockout gives a `null` score.
- A job whose LLM call fails or whose answer is unusable is logged and left unscored; the next run retries it. Every score is stored as soon as it is computed.
- The last log line sums the run up: `Summary: 10 scored, 2 not scored, 40 already up to date`.
- If something prevents scoring (no API key, no `profile.md`, an invalid `matching.yaml`), all the problems are listed at once, each with how to fix it.

### `tui`

```bash
jobfinder tui
```

The dashboard; its keys are listed [above](#the-dashboard).

It reads the SQLite file directly, so a `search` can run in another terminal while it is open: press `r` to see the new postings.

```
 JOBFINDER  watch the job boards, keep what fits
┌ sidebar ──────────┬ jobs ────────────────────────────┬ the selected job ───────────────┐
│ Title or company  │ ♥ ✓ Score Title      Company Date │ # Backend Engineer              │
│ Scored / Liked /  │ ♥   87    Backend …  Acme    08-14│ Acme · Paris · 2026-08-14       │
│ Applied / Expired │     64    Platform … Globex  08-02│ Score 87/100 · Sectors: fintech │
│ Min score         │     –     Go Engin…  Initech 07-30│ [Open the offer](…)             │
│ Sort              │                                   │ Uid: greenhouse:acme:4012       │
│ Sectors           │ 3 of 212 job(s)                   │ ## Score                        │
│                   │ Scoring… 4/12  (x to cancel)      │ - role_fit: 3 — …               │
│                   │                                   │ ## Description                  │
└───────────────────┴───────────────────────────────────┴─────────────────────────────────┘
```

**The list** shows one row per posting, best score first: `♥` liked, `✓` applied, the score (`–` not scored yet, `×` rejected by a knockout), the title, the company and the publication date. The line under it tells how many postings are shown out of the stored ones.

**The detail** on the right is the posting as Markdown: where and when, its score and sectors, the link to the offer, its uid (what [`score --uid`](#score) takes), the justification the LLM gave for each criterion of your rubric (and the knockouts it triggered), then the description. A posting you liked or applied to that left the job board is shown as `expired`, and kept.

**The sidebar** narrows the list: a text search in the title or the company, yes / no / any for *scored*, *liked*, *applied* and *expired*, a minimum score, the sort (best score first, most recent first) and the sectors of the companies (any of the ticked ones). It starts hidden on terminals narrower than 110 columns.

**Scoring from the dashboard.** `s` scores the selected posting in the background: the line under the list shows `Scoring… 1/1`, the list and the detail are refreshed when it ends, and a notification tells what the run did. A problem (no API key, an invalid rubric, no `profile.md`) appears as a notification that says what to fix; a posting the LLM could not score (the provider failed, its answer was unusable) is counted as `not scored`, with the path of the log file that tells why. One run at a time. The key, the profile and the rubric are read when the run starts, so you can edit them without restarting the dashboard.

**Logs.** The dashboard draws on the whole terminal, so its logs go to `jobfinder.log` in your data directory instead: each launch adds to it, and past 1 MB it is kept as `jobfinder.log.1` and a new one starts.

A typical session: `jobfinder search && jobfinder score`, then `jobfinder tui`, sort by score, read the best ones, `l` the interesting ones, `o` to apply, `a` once done. The next `search` removes the postings that were taken down, except the ones you liked or applied to.

### `mcp`

```bash
jobfinder mcp
```

The MCP server for an AI agent, over stdio, described [above](#the-ai-agent-mcp). Its logs go to stderr, stdout carries the protocol.

### `delete-jobs`

```bash
jobfinder delete-jobs [--yes] [--all]
```

Deletes the stored jobs and their scores, except the ones you liked or applied to unless `--all` is given. Asks for confirmation unless `--yes`.

## Data

`storage.type` selects where results are kept; only `sqlite` exists.

- **`sqlite`**: one file, `jobfinder.db`, in the data directory, in WAL mode (safe for concurrent use, so `search` can run while the dashboard is open). `jobs` holds each parsed `Job` as JSON, with the fields its job board sent that jobfinder does not read (`extra`); `scores` its score (the `criteria`, `knockouts`, `value` (the 0-100 score, `null` if rejected) and `meta` (model, rubric version, hashes) used for caching); `applications`, `likes` and `expirations` the dates you applied, liked, or the job left its ATS; `discoveries` the date jobfinder first stored it (none for the jobs stored by a version that did not record it yet). All of them are deleted with their job.
- The schema is created or completed when the file is opened; a file written by a newer version is refused.
- To start over, delete the file or run `jobfinder delete-jobs --all`.

## Development

```bash
git clone https://github.com/dutrieut/jobfinder
cd jobfinder
uv sync                     # the application and the dev tools
uv run pytest
uv run ruff check . --fix   # lint first (it also sorts the imports)...
uv run ruff format .        # ...then format
uv run mypy                 # type check
```

Before each commit, run the three checks (lint, format, mypy) and the tests.

### Project layout

```
src/jobfinder/
|-- cli.py          # argparse, loads the config, opens the store, reports the errors
|-- errors.py       # JobfinderError: what the user can fix, reported without a traceback
|-- config.py       # typed, validated configuration, built-in files merged with the user's
|-- user_files.py   # the user's directories, the names of their files, how to read them
|-- dict_merge.py   # merge of the built-in config with the user's
|-- file_io.py      # text and YAML reading whatever the file encoding, built-in files
|-- models.py       # Job and Target models
|-- adapters/       # one module per ATS: fetches the board of a company, reads its postings
|-- job_query.py    # filtering and sorting of the stored jobs, for the TUI and the MCP server
|-- text_match.py   # whole-word matching, for the search filters and job_query
|-- logo.py         # the header of the TUI
|-- utils.py        # date and HTML helpers
|-- defaults/       # built-in config.yaml, companies.yaml and matching.yaml
|-- templates/      # the files written by `init`
|-- commands/       # one module per subcommand (init, search, score, tui, mcp, delete-jobs)
|   '-- context.py  # what cli.main gives to each handler
|-- search/         # SearchService (fetch, filter, store, clean) and the HTTP session
|-- runner.py       # runs one task at a time in the background (the scoring of the TUI)
|-- scoring/        # ScoreService, rubric, prompt builder, LLM answer schema, ScoreRecorder
|   '-- providers/  # LLM clients (OpenAI-compatible: OpenRouter, Ollama)
|-- storage/        # StoreClient interface, SQLite backend, factory
|-- tui/            # the Textual dashboard
|-- cv/             # the CV an agent writes: cv.yaml (source), CvDocument, resolve, layouts/ (Jinja2), PDF by Chromium
'-- mcp/            # the MCP server: its tools and what they return
tests/
|-- fixtures/
|   |-- responses/  # samples of ATS responses, one folder per ATS
|   '-- defaults/   # what the tests use as the built-in files
'-- ...
```

### Conventions

- Imports are absolute (`from jobfinder.config import Config`), enforced by ruff. Every function is annotated, `mypy` is clean.
- What the user can fix (invalid file, missing profile or API key, storage problem) is a `JobfinderError`, raised where it is detected with a message that says how to fix it. Only `cli.main` turns it into an exit; the dashboard shows it in a notification. Anything else is a bug and keeps its traceback.

### Tests

```bash
uv run pytest
uv run pytest tests/test_parsers.py -k greenhouse   # a single file / test
uv run pytest --cov=jobfinder                       # with coverage
```

The network is never used in tests: the HTTP session is replaced by a fake that serves JSON from `tests/fixtures/`, and the LLM client is a fake too. The user's directories are redirected to temporary ones, so the tests never read nor write your own files. The built-in files of `src/jobfinder/defaults/` are replaced by the tests' own copy in `tests/fixtures/defaults/`: changing a default value breaks no test, but adding or removing a key there requires the same change in the copy (`tests/test_builtin_files.py` says so).

**Adding a test case for an ATS:**

1. Save an API response in `tests/fixtures/responses/<ats>/<scenario>.json`. Keep two or three postings and strip what is not needed. Name the file after the scenario (`secondary_locations.json`, `empty_board.json`), not after a company or a date.
2. Add a line to the `parametrize` list of the matching parser test, with the expected `Job` objects (Greenhouse, Lever, Ashby), or a test that calls the adapter's `fetch` on `fakes.FakeAts` (the others: `tests/test_adapters_single_request.py`, `tests/test_adapters_detail.py`). `FakeAts` takes a function that gets each request and returns the JSON to answer, and keeps the requests so that the test can check which pages and details were asked.

Storage backends share the same behaviour contract (`tests/test_store.py`): a new backend must pass the same tests as `SqliteStore`.

### Adding things

- **A new ATS:** write an adapter in `adapters/` (an `async fetch(ctx)`, see the other ones) and register it in `adapters/__init__.py` under the name used in the YAML, add its endpoint to `defaults/config.yaml`, fixtures and tests.
- **A new storage backend:** implement the `StoreClient` interface (`storage/providers/base.py`), register it in `storage/factory.py` and in the `storage` config, and add it to the `backend` fixture of `tests/test_store.py`.
- **A new LLM provider:** implement the `LLMClient` protocol (`scoring/providers/base.py`) and register it in `scoring/factory.py` and in the `llm.client.provider` config.

### Releasing

The version comes from git (`hatch-vcs`), so there is none to bump by hand: a tagged commit is that version (`v0.2.0` gives `0.2.0`), any other one the next patch in development with its commit (`0.2.1.dev3+g3fa9c1d`: 3 commits after `v0.2.0`). Everything merged on `main`, an update of the companies for instance, is installed without a release; a release is a tag with its changelog, for a change worth announcing:

1. Open a pull request "Prepare vX.Y.Z" with the `## X.Y.Z` section of `CHANGELOG.md` (no `v` in the title): a sentence on the release, the install command pinned on the tag, then what is new in groups. It becomes the notes of the release. Merge it on `main` or on a `release/*` branch.
2. In the GitHub Actions tab, run the `Release` workflow (`.github/workflows/release.yml`) on that branch with the input `tag`: `vX.Y.Z`.

The workflow fails if it is not run on `main` or a `release/*` branch, if the tag already exists, or if `CHANGELOG.md` has no section for the version. Otherwise it runs the CI, then creates the tag and a release titled `jobfinder X.Y.Z` with that section as notes (no file attached).
