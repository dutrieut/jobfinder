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
