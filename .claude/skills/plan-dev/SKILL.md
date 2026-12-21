---
name: plan-dev
description: Plan a jobfinder feature, fix or refactoring with the user before any code is written.
argument-hint: "[what to build or fix]"
disable-model-invocation: true
---

# Plan a change

To plan: $ARGUMENTS

Change no file before the user accepts the plan.

1. Read the code concerned, its callers and its tests. Look for what already does
   part of the job, and for the rules of CLAUDE.md that apply.
2. If a choice changes what the user gets and the code does not settle it, ask: three
   questions at most, each with the answer you recommend.
3. Write the plan, one page at most:
   - **Goal**: what will work that does not today, and what stays out
   - **Approach**: the one you chose, and the best alternative with why not
   - **Steps**: the branch (`claude/<subject>`, from `origin/main` unless the user
     names another base), then small commits in order, with their files
   - **Tests**: the behaviours to test, errors included
   - **Risks**: stored databases, scores computed again, MCP tools, Windows. Only
     those that apply.
   - **Documentation**: what to update, if anything
4. Stop and wait for the user's agreement.

A plan for a small fix is a few lines. Do not add anything the user did not ask for.