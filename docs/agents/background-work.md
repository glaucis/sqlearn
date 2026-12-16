---
type: guide
tags: [background-processes, subagents, controller, cleanup, polling, vm, bazel]
summary: "Rules for subagents and the controller to start background work only when needed and stop it when done, prompted by a polling loop that ran for 17 hours after a subagent finished."
related: [docs/agents/working-with-tomas.md, docs/agents/traps.md, HANDOFF.md]
mdindex: [type=83ca68, tags=b180cd, summary=562176, related=a31b65, qmd=a5cbb8]
qmd: {metadata: {type: guide, tags: [background-processes, subagents, controller, cleanup, polling, vm, bazel], archived: false}}
---
# Background work: start it when needed, stop it when done

Tomas, 2026-12-15, of the processes left running: "i start it when i need
to use car." The Mac is his own machine too:
nothing of a session runs once its work is done.

## Why

On 2026-12-15 a subagent of G1's build left a shell loop running for 17½
hours: to learn when `just verify local` ended, it checked the run's log every
10 seconds for a line that never came in that form, with no time limit. The
subagent got its answer another way, committed and reported; its background
loop outlived it, because ending a subagent ends none of its background work.
Other subagents of the same build woke the controller again and again with
"leftover timer" notices for the same reason.

## Rules for a subagent (put them in every implementer's and reviewer's brief)

1. **No polling loop of your own** (`until …; do sleep …; done`, `while
   true`, a `grep` waiting for a line): start a long command with the tool's
   background option and wait for its completion notice, or run it in the
   foreground with a timeout.
2. **Nothing of yours runs when you report**: before the final report, stop
   every background task you started, and say in the report that none is
   left.
3. **A wait has a bound**: when you must wait on something outside the tools'
   notices, the wait ends by itself (a timeout, a count), and its end is a
   failure you report, never a silent loop.

## Rules for the controller

1. **After each task** (and each fix round): list what still runs under the
   session (the background tasks; `ps` for processes whose parent is the
   session) and stop what belongs to a finished task. A subagent that keeps
   waking the session after its report has something left: stop it.
2. **Before the session ends**, or the work is called done: the same check,
   and nothing of the session left but what the user asked to keep.
3. **The machines**: `just loop` suspends the Windows VM and stops the Linux
   machine after a run; a VM started or restarted by hand is suspended again
   when its use ends. Bazel's server quits after 10 idle minutes
   (`.bazelrc`); after a long build, `tools/bin/bazel shutdown` gives its
   memory back at once.
