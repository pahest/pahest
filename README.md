# Pahest

Pahest shows your sessions with **Claude Code**, **Codex** and the **Claude desktop app** in your browser. It can also make a backup of them, and copy a backup back into a folder.

It works offline. It only reads the files of the apps, and it never changes them.

<table>
<tr>
<td width="50%" valign="top"><a href="docs/screenshots/list.png"><img src="docs/screenshots/list.png" alt="The sessions of an app"></a><br>The sessions of an app, with a search box.</td>
<td width="50%" valign="top"><a href="docs/screenshots/session.png"><img src="docs/screenshots/session.png" alt="One session"></a><br>One session. Tool calls and thinking are folded.</td>
</tr>
</table>

## Install

You need a Mac with [Homebrew](https://brew.sh). Open the **Terminal** app and type:

```sh
brew install pahest/pahest/pahest
```

To update it later: `brew upgrade pahest`. Without Homebrew: `git clone https://github.com/pahest/pahest.git`, then run `pahest/pahest`.

## Use

| Command | What it does |
| --- | --- |
| `pahest` | Shows your sessions in your browser. Nothing is saved. |
| `pahest backup` | Saves a backup in `~/pahest-backups`. |
| `pahest restore` | Lists your backups. |
| `pahest restore BACKUP FOLDER` | Copies the files of a backup into a new folder. |

Each app has its own list of sessions. The Claude desktop app keeps two kinds of sessions on your computer: its Code sessions are Claude Code sessions, so Pahest shows them with Claude Code; its Cowork sessions have their own list.

### See your sessions

Type `pahest`. Pahest makes web pages of your sessions and opens them in your browser:

- the start page, with one card for each app;
- for each app, a list of its sessions, newest first, with a search box;
- for each session, every message. Tool calls and the AI's thinking are folded: click one to open it.

The pages are temporary. When you are done, press **Enter** in the Terminal. Pahest closes and deletes the pages.

### Make a backup

Type `pahest backup`. Pahest copies the files of the apps into a new folder in `~/pahest-backups`, named by the date and time, for example `2026-12-18-10-00-00`. It also makes the same web pages in it: open `index.html` in that folder.

- Each backup is complete. You can delete old backups when you do not need them.
- On a Mac, the copies are clones: they share disk space with the originals, so a backup takes little space. Only the web pages take new space.
- If an app deleted a session, for example Claude Code after 30 days, the next backup keeps the session from the previous backup.
- Pages that did not change are clones of the pages in the previous backup, so the next backup takes little new space too.
- To save the backups on another disk, give a folder: `pahest backup /Volumes/MyDisk/pahest-backups`. On another disk the copies are not clones: they take as much space as the files of the apps. To see the backups there: `pahest restore /Volumes/MyDisk/pahest-backups`.

### Copy a backup back

Type `pahest restore` to see your backups. Then copy one into a new folder, for example:

```sh
pahest restore 2026-12-18-10-00-00 ~/restored
```

The folder then has the same layout as your home folder: `.claude` is Claude Code, `.codex` is Codex, and `Library/Application Support/Claude` is the Claude desktop app. In Finder, press **Cmd+Shift+.** to see the folders whose names start with a dot. To use a session again, copy its file to the same place in your home folder. Pahest never writes into the folders of the apps itself.

## Good to know

- **It does not back up your projects.** It saves the sessions: what you wrote to the AI apps, what they answered, and the files that the apps keep about the sessions. Keep another backup for your code and documents.
- **Only what is on your computer.** Chats on claude.ai and chatgpt.com are on the companies' servers. Use each app's own export: *Settings → Privacy → Export data* (Claude) and *Settings → Data controls → Export data* (ChatGPT).
- **Some thinking cannot be read.** The apps keep part of the AI's thinking encrypted. The pages do not show it.
- **It never copies your logins** (`.credentials.json`, `auth.json`), caches or logs.
- It is made for macOS. It also works on Linux. It needs Python 3.9 or later. Codex compresses its older sessions: with a Python older than 3.14, Pahest reads them with the `zstd` program (`brew install zstd`). Homebrew installs Pahest with a new Python, so this applies only without Homebrew.
- It is not made by, or connected to, Anthropic or OpenAI. It is open source ([MIT license](LICENSE)).

## More

- [The guide](https://pahest.revdoku.net), with screenshots.
- [How it is built](AGENTS.md), for people and AI agents who change the code.
- [How to help](CONTRIBUTING.md).

*Pahest* is the Armenian word **պահեստ** (say “pa-HEST”). It means “reserve”.
