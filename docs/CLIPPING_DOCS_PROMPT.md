# Prompt: document the Clipping Studio and Clipping Editor

Copy everything below the line into a new Claude Code session opened in the repository that contains the
clipping studio and clipping editor code.

---

You are documenting two apps: the **Clipping Studio** and the **Clipping Editor**. Write full documentation
for each, plus a short guide to using them day to day. Work from the code, not from memory or guesses.

## Step 1: find out what exists (do this before writing)

1. Find the code for both apps. If they are one codebase, say so and work out where one ends and the other
   begins. If you cannot tell which is which, list what you found and ask me before writing.
2. Read the README, any existing docs, the changelog, and the entry point (the file that starts the app).
3. List every menu, panel, dialog, button, setting and keyboard shortcut by reading the code that defines
   them. Check shortcuts in the code; do not invent them.
4. Find where each app stores settings, projects, cache and output, and what formats it reads and writes.
5. Find how the two apps connect, for example files or sidecar data one writes and the other reads, and
   which folder they share. Document that hand-off in both.
6. If you can run the app, run it, and take notes on what you actually see. If you cannot, say which
   parts are from the code only.

## Step 2: write these files in `docs/`

1. **`CLIPPING_STUDIO.md`**: full documentation.
2. **`CLIPPING_EDITOR.md`**: full documentation.
3. **`CLIPPING_DAILY_USE.md`**: one page on how to use both on a normal day, in the order I would do things.

Each full document should have a contents list and these sections, skipping any that do not apply:

- What it is, and who it is for, in two or three sentences
- Install and start
- The window: what each area holds
- Each feature, step by step, in the order a person would use it
- Settings, with what each option does and its default
- Where files live (settings, projects, cache, output)
- Keyboard shortcuts, grouped by menu
- Troubleshooting, as a table of problem and fix
- For developers: how to run the tests and a map of the code

The daily-use guide should be a short routine (get the footage or sound in, edit, export), a table of the
ten most useful shortcuts, a short list of occasional tasks, and what to check when something goes wrong.

## Rules

- Say only what the code supports. If you are unsure, write "unverified" next to it and list those items
  at the end of your reply.
- Write for someone who is not a developer. Short sentences. Name each button as it appears on screen.
- Do not copy long passages from other documents. Link to them.
- Note what is saved to disk and what is not, and which actions can be undone.
- Match the tone and format of any existing docs in the repo.
- Do not change code. Documentation files only.
- Do not commit. Leave the files uncommitted and tell me what you wrote.

## Step 3: check your work

- Every shortcut, menu name and setting you wrote exists in the code.
- Every file path and folder you named is real.
- Every link between documents works.
- Read the daily-use guide once as a new user and fix anything unclear.

## Reply with

Three lines: the files written, anything you marked unverified, and any questions for me.
