# Changelog

## 0.5.0

Seven more job boards (ATS) and many more built-in companies.

### Install

```bash
uv tool install "jobfinder @ git+https://github.com/dutrieut/jobfinder@v0.5.0"
```

### What's new

#### Search

- read the boards of Workable, Teamtailor, Welcome to the Jungle, Homerun, SmartRecruiters, Eightfold and Workday, next to Greenhouse, Lever and Ashby
- add many built-in companies, with better sector tags
- a company that lacks a key its ATS needs (`domain` for Eightfold, `dc` and `site` for Workday) now fails at the start of the search with a message naming it, instead of requesting a URL with `None` in it
- ask each job once when a board changes while it is read
- Workday only lists the 2000 newest postings of a company: it is logged when the cap is reached
- Colour logs for warning, error and critical levels to improve readibility

#### CV

- **Breaking:** your CV moves from `cv.md` to a structured `cv.yaml`. Run `jobfinder init` for the template, and ask your agent to convert your `cv.md` with it; `cv.md` is no longer read
- the dates, employers, schools and degrees of a CV come from `cv.yaml`, never from the text of the agent: `write_cv` takes the entries by `id` and only the words (summary, bullets, context, technologies picked among yours), and refuses an unknown entry or a technology or skill you did not list
- `get_cv` gives your CV as data, with the ids of its entries
- the CV is laid out by a Jinja2 template (`cv/layouts/classic`: its `cv.html` and `style.css`, chosen by the new `cv.layout` key) and printed by Chromium, so the PDF matches the page in a browser. Chromium is not part of the package: run `playwright install chromium` once. Characters outside Western European languages are now written
- **Breaking:** a CV is one page, and `cv.max_pages` is removed from `config.yaml`: delete it if you set it. The classic layout is redesigned for it: name, role and contact at the top with the two latest degrees, dense type, compact skills, languages and interests. The agent writes shorter (at most 5 bullets of 220 characters per entry, a summary of 400)
- the technologies of an entry are easier to read: dark text with a coloured `STACK` label and dots between them, and the agent picks the 5 to 8 that matter most for the posting (it was up to 12, in light grey)
- `write_cv` now answers with how full the page is (`page_fill`), what your CV has and this one leaves out (`left_out`), and advice when the page has room; a CV over the page is refused with the share to cut, instead of a bare refusal. The agent no longer has to guess, and cuts the bullets of the older jobs before the education, languages and interests
- a CV that does not fit its page is tightened by the layout in two steps before it is refused, so the agent no longer has to cut it down to almost nothing

#### Fix

- `search --dry-run` now lists only the new offers, not every offer of the boards

## 0.4.2

The jobs view rounds the scores, and every tool of the MCP server now declares all four tool annotation hints, as some directories require.

### Install

```bash
uv tool install "jobfinder @ git+https://github.com/dutrieut/jobfinder@v0.4.2"
```

### What's new

#### Jobs view

- round the score of a posting in the view, so that it is clearer to read

#### MCP server

- set `destructiveHint` and `idempotentHint` on the reading tools, next to `readOnlyHint` and `openWorldHint`, so that every tool sets the four hints to an explicit value

## 0.4.1

The agent no longer tells you that the jobs view is open in a client that cannot display it.

### Install

```bash
uv tool install "jobfinder @ git+https://github.com/dutrieut/jobfinder@v0.4.1"
```

### What's new

#### Jobs view

- add a `notice` to the result of `show_jobs` when the client does not support MCP Apps (Claude Code for instance): it tells the agent that you see none of the postings, so it lists the ones that matter itself instead of saying that the view is open
- keep the view as it was in the clients that support MCP Apps, such as Claude Desktop

## 0.4.0

The agent can show your postings in a jobs view, a page in the conversation of the clients that support MCP Apps.

### Install

```bash
uv tool install "jobfinder @ git+https://github.com/dutrieut/jobfinder@v0.4.0"
```

### What's new

#### Jobs view

- add the tool `show_jobs`, which opens the jobs view on the first page of your postings in a client that supports MCP Apps (Claude Desktop for instance); the other clients get the page as text, like `list_jobs`
- show the score, the justification of its criteria and the description of the posting you pick, and like it or mark it as applied from the page
- tell the agent which posting you picked, so you can ask about it in the chat
- take the page from the jobfinder-ui project, with a workflow that fetches one of its releases and checks its sha256

#### Search for the agent

- add the `q` filter to `list_jobs` and `show_jobs`: it searches the title and the company, while `text` goes back to the title, the location and the description
- add the `uids` filter to keep only the given postings, so the agent can show a selection; the view says when it shows one
- tell the agent to read the extra data of a posting with `get_job`
