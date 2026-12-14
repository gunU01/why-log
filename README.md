# why-log

[한국어](README.ko.md)

"Why did we decide this?" why-log reads your Claude Code sessions after they end, pulls out decisions, todos and lessons with their reasons, and puts them in an inbox. Nothing becomes a record until you approve it. Records are markdown files on your computer.

## Install

Needs Python 3.9+, macOS or Linux, and a signed-in [Claude Code](https://claude.com/claude-code). No other packages.

```bash
git clone https://github.com/gunU01/why-log && cd why-log
python3 -m why_log preview   # see what would be sent; no model call
python3 -m why_log install   # adds SessionStart and SessionEnd hooks
```

Only sessions changed after installing are read.

## Use

| command | |
|---|---|
| `review` | approve, discard or edit what is waiting; `r` approves and retires the record it replaces |
| `status` | inbox, today's model calls, unfinished sessions |
| `preview [file]` | the exact conversation text that would be sent |
| `pause` / `resume` | stop and start processing |
| `uninstall` | remove the hooks; your records stay |

Run them as `python3 -m why_log <command>`. Approved records are in `~/.why-log/records/<project>/`.

## What leaves your computer

why-log makes one kind of network call: `claude -p`, with tools, MCP servers, settings and session saving turned off. It sends:

- what you and the assistant wrote, after masking. Tool output, code blocks and subagent conversations are left out.
- when a session is resumed or long, the titles of records already found in it.

It never pushes or syncs anything.

To skip projects, put parts of their paths in `~/.why-log/config.json`:

```json
{"exclude": ["client-work"], "model": "haiku"}
```

## Limits

- **Masking can miss things.** It covers known key formats, private keys, passwords written as `name=value`, long random strings, values in the project's `.env*` files, emails, phone numbers and Korean resident and account numbers. It does not recognise people's names, addresses, or a secret written as ordinary words.
- **Records can be wrong.** A record is kept only if its quoted evidence really is in the conversation, but the title and reason are written by the model. Read them before approving.
- Processing uses your Claude quota: at most 100 calls a day, and a very long session is finished over several runs.
- A session is read once it ends, or after 30 quiet minutes. Very short sessions (under 200 characters) wait until there is more.

## Test

```bash
python3 -m unittest        # no network
python3 eval/run.py        # real model calls on made-up sessions
```

On 2026-12-14 with `haiku`, the three made-up cases (a decision buried in a long session, a reversed decision, a resumed session) gave all four expected decisions and no extra records. That is a smoke test, not a measure of accuracy on real work.

## License

MIT
