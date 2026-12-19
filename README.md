# appletextnotes

Sync an IMAP Notes mailbox with editable plain-text files on macOS or Linux.
HTML notes become plain text; formatting and attachments are not synchronized.

## Install

You need Python 3.14+, Git, and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv tool install appletextnotes
```

## First sync

Create a folder for your notes:

```bash
mkdir notes
cd notes
```

Create a `.env` file there with your account details:

```dotenv
APPLETEXTNOTES_IMAP_SERVER=imap.example.org
APPLETEXTNOTES_IMAP_USERNAME=you@example.org
APPLETEXTNOTES_IMAP_PASSWORD=your-password
```

The mailbox defaults to `Notes`. For another mailbox, add
`APPLETEXTNOTES_IMAP_FOLDER=YourFolder`.

Initialize without automatic sync so you can review the first changes:

```bash
chmod 600 .env
appletextnotes init --no-launch-agent
appletextnotes sync --dry-run
```

Review the output, including any deletions, then apply the changes:

```bash
appletextnotes sync
```

## Edit and sync

Create or edit UTF-8 `.txt` files directly in the notes folder. The first line is
the title. Imported files get names such as `meeting-notes.txt`; editing a title
does not rename its file.

Run these commands from the notes folder:

| Command                 | Purpose                     |
| ----------------------- | --------------------------- |
| `appletextnotes sync`   | Synchronize both directions |
| `appletextnotes pull`   | Download remote changes     |
| `appletextnotes push`   | Upload local changes        |
| `appletextnotes status` | Show local status offline   |

From another directory, use `appletextnotes --workspace /path/to/notes sync`.
Manual commands also work over SSH.

Back up your notes and the `.appletextnotes` folder together. That folder contains
sync state and saved note content; keep it when recovering from an error.

## Automatic sync on macOS

From your notes folder, run:

```bash
appletextnotes init
```

While you are logged into the Mac's desktop, remote changes are downloaded every
ten minutes and local `.txt` changes trigger syncing. The agents need the password in
`.env`; shell exports and prompted passwords are not passed to them.

Repeating `init` refreshes the agents without resetting your notes.
`init --no-launch-agent` skips installation but does not stop existing agents.
See [automatic sync management](docs/reference.md#automatic-sync) for stopping the
agents, finding logs, and using a different credentials file. Linux uses manual
commands.

## Resolve conflicts

Compatible edits merge automatically. If sync reports a conflict, edit the original
note, remove the conflict markers, and run the `resolve` command it prints.

If sync cannot match a local file to a remote note, follow its printed choices to
keep the file, confirm its remote deletion, or link a known note. See
[conflict resolution](docs/reference.md#conflicts) for details.

## More help

- [Command, configuration, and troubleshooting reference](docs/reference.md)
- `appletextnotes --help` or `appletextnotes COMMAND --help`
- [Changelog](CHANGELOG.md) and [contributing](CONTRIBUTING.md)
