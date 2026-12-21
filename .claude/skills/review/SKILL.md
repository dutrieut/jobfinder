---
name: review
description: Review the local changes, a remote branch or a pull request with the reviewer agent.
argument-hint: "[branch or PR number] [goal of the change]"
disable-model-invocation: true
context: fork
agent: reviewer
---

Review this target: $ARGUMENTS

If the target is empty, review the local changes.

Otherwise, the first word is a target only if it is an integer (a pull request number)
or if `origin/<first word>` exists after `git fetch origin` (a branch). Review that
target; the rest is the goal of the change. If the first word is neither, the whole
text is the goal of the local changes.

Start your report with what you reviewed: local changes, or the branch and its commit.