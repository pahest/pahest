# Pahest: notes for people and AI agents who change the code

Pahest shows the sessions of Claude Code, Codex and the Claude desktop app as web pages, and makes backups of them. Keep it small: a change that adds an option, a file format or a screen must be worth it to most users. The user guide is `README.md` and https://pahest.revdoku.net.

## Rules

1. **Read only.** Never write to the folders of the apps, and never run the apps. Pahest writes only in the folder of the pages (a temporary folder, or a backup) and in the folder that `pahest restore` gets, which must be new or empty.
2. **No network.** Pahest never connects to the internet, and its pages load nothing from it. Do not add code that downloads chats from claude.ai or chatgpt.com: the terms of these services do not allow it.
3. **Nothing is shortened.** A page shows each message, thinking, tool call and tool result in full. A backup copies the apps' files byte for byte. Only bookkeeping (ids, token counts, settings, text the app adds by itself) is left out of the pages; each page links to its transcript file.
4. **Plain files, no dependencies.** Python 3.9 or later, standard library only. No database, no server, no settings file.
5. **Text from sessions is never trusted.** It is escaped. Only `http`, `https` and `mailto` links are clickable.
6. **Plain, short English** in messages and documents. Many users are not programmers.

## Files

| File | What it does |
| --- | --- |
| `cli.py` | The commands: `pahest` (view), `pahest backup`, `pahest restore`. |
| `apps.py` | Where each app keeps its files, what a backup copies (`COPIED`), and how to find the sessions. |
| `transcripts.py` | Reads a Claude Code or Codex transcript into a list of items: your messages, AI text, thinking, tool calls. |
| `pages.py` | Makes the start page, one list for each app and one page for each session, in several processes. |
| `markdown.py` | Markdown to safe HTML, for the text of the AI. |
| `backup.py` | Copies files (as APFS clones where possible), keeps files the apps deleted, restores. |
| `pages.py` → `_write` | In a backup, a page or picture that is the same as in the previous backup is a clone of it. |
| `assets/` | `style.css` and `pahest.js` (the search box and "Expand all"). |

A backup folder is `files/` (the apps' files, in the layout of a home folder), `pages/`, `assets/`, `index.html`, one list page for each app and `README.txt`.

## Working on it

- Tests: `python3 -m unittest discover -s tests -t tests`. They use a fake home folder and must pass on Python 3.9 (`/usr/bin/python3` on a Mac) and a current Python.
- Try it on your own sessions: `./pahest`, or `./pahest backup /tmp/pahest-test`.
- After a change to the pages or to `pahest.js`, look at the pages in a browser.
- A new app needs: its folder in `apps.Places`, what to copy in `apps.COPIED`, a finder in `apps.find_sessions`, and a reader in `transcripts.py`.
- When an app adds a new kind of record, show it if it is part of the conversation, else leave it out (add its type to the skip list if it is large).
