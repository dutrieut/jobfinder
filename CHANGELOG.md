# Changelog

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
