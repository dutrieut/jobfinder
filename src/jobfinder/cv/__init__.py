"""The CVs an agent writes for a job. The user's facts (`source`, their `cv.yaml`)
and the words an agent sends (`document`) become a CV (`resolve`), laid out as
HTML by a layout (`layout`, which imports Jinja2) and printed as a PDF by Chromium
(`pdf`, which imports Playwright): import those two only to render.
"""
