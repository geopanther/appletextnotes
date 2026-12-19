# User reference

Start with the [README](../README.md) for installation and your first sync.

## Commands

Global options go before the command:

```bash
appletextnotes --workspace /path/to/notes --env-file /path/to/account.env sync
```

Commands discover initialized workspaces in parent directories. `init` uses the
selected folder directly. A workspace belongs to one account and mailbox; use a
separate folder for another account.

| Command                    | Behavior                                                                                                                          |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `init`                     | Initialize a workspace and install automatic sync on macOS. Repeating it preserves existing state.                                |
| `init --create-folder`     | Also allow creation of a missing IMAP mailbox.                                                                                    |
| `init --no-launch-agent`   | Skip installing automatic sync. Existing agents remain registered.                                                                |
| `sync`                     | Reconcile both directions, including merges and deletions.                                                                        |
| `pull` / `push`            | Download / upload changes, deferring merges that need writes on both sides.                                                       |
| `sync --dry-run`           | Preview changes without writing local or remote data. Also available for `pull` and `push`.                                       |
| `status` / `status --json` | Inspect local state without connecting or reading credentials.                                                                    |
| `resolve FILE`             | Upload an edited conflict file after checking the latest remote version.                                                          |
| `auto-sync` / `watch`      | Perform one unattended sync if note contents changed since the previous successful invocation. These commands exit when finished. |

Exit codes: `0` success, `1` operational error, `2` invalid configuration or input,
`3` conflicts or uncertain identity. Sync results are JSON on stdout; conflict
instructions go to stderr.

## Configuration

Settings take precedence in this order:

1. Command-line options.
2. `APPLETEXTNOTES_` environment variables.
3. The current directory's `.env`.
4. The workspace's `.env`.

`--env-file PATH` replaces both default dotenv files. Passwords have no CLI option.
Manual network commands prompt with input hidden when the password is unset; the
entered password is never saved. `--non-interactive` disables prompting and
requires the password to be configured. An empty password is invalid.

Every setting below has the `APPLETEXTNOTES_` prefix:

| Setting                        | Default                                                            |
| ------------------------------ | ------------------------------------------------------------------ |
| `IMAP_SERVER`, `IMAP_USERNAME` | Required                                                           |
| `IMAP_PASSWORD`                | Prompted for manual commands; required for unattended use          |
| `IMAP_FOLDER`                  | `Notes`                                                            |
| `IMAP_SECURITY`                | `tls`; `starttls` is also supported, with certificate verification |
| `IMAP_PORT`                    | 993 for TLS; 143 for STARTTLS                                      |
| `TIMEOUT_SECONDS`              | 30                                                                 |
| `INDENT_SPACES`                | 4                                                                  |
| `MERGE_TIMEOUT_SECONDS`        | 30                                                                 |
| `MERGE_COMMAND`                | Git command below                                                  |

The CLI also accepts `--imap-server`, `--imap-username`, `--imap-folder`,
`--imap-security`, `--imap-port`, `--indent-spaces`, and `--merge-command`.

### Custom merge tools

The default needs Git but works outside a Git repository:

```json
["git", "merge-file", "--stdout", "--diff3", "{local}", "{base}", "{remote}"]
```

Set `APPLETEXTNOTES_MERGE_COMMAND` to a JSON argument array. A custom tool must
accept all three file placeholders, print merged UTF-8 text to stdout, and exit with `0` for a clean
merge or `1` for conflicts. The built-in Git adapter also accepts Git's conflict
counts. Arguments run without a shell; use `{{` and `}}` for literal braces.
Timeouts, missing executables, and invalid output stop the merge without uploading. Interactive
tools need a noninteractive wrapper.

## Automatic sync

On macOS, `init` installs two agents for your logged-in GUI session:

- The remote agent pulls at login and every ten minutes. It does not upload local edits.
- The local agent uses native `WatchPaths` events to run one sync when note contents
  change. It ignores conflict companions, metadata, and other file types. There is
  no local polling loop or scheduled upload fallback.

Launchd can coalesce or miss events. Use manual `sync` to verify all changes or
retry a failed upload. Manual commands work over SSH; the agents require a GUI
session.

Keep `APPLETEXTNOTES_IMAP_PASSWORD` in the workspace's `.env`, the `.env` in the
directory where you ran `init`, or the explicit `--env-file PATH` passed to `init`.
Protect the file, for example with `chmod 600 .env`. The password is read again on
each command and is never copied into agent plists or sync state. The user launchd
environment is another supported
source; ordinary shell exports and prompted passwords are not inherited.

Agents retain the effective non-secret settings, `PATH`, working directory, and
explicit dotenv path from initialization. Rerun `init` after changing those settings
or replacing the Python installation, and after upgrading from the old polling
agent. Installation errors leave workspace state intact; rerun `init` in a GUI
session to retry.

### Logs and stopping sync

Read errors in `.appletextnotes/agent.sync.stderr.log` and
`.appletextnotes/agent.watch.stderr.log`. Matching `stdout.log` files contain sync
results.

`init` prints the two plist paths in `~/Library/LaunchAgents`. To stop automatic
sync, replace `<workspace-id>` below with the ID from those paths:

```bash
for kind in sync watch; do
    agent="$HOME/Library/LaunchAgents/com.appletextnotes.${kind}.<workspace-id>.plist"
    launchctl bootout "gui/$(id -u)" "$agent"
    rm "$agent"
done
```

## Files and formatting

Notes are UTF-8 `.txt` files in the workspace root. The first line is the title.
Imported names use lowercase ASCII titles and numeric suffixes for collisions,
such as `meeting-notes-2.txt`; titles without usable characters use `untitled.txt`.
Existing filenames remain valid and title edits do not rename them.

HTML imports discard formatting and attachments. Outgoing notes use UTF-8 plain
text. Complete groups of `INDENT_SPACES` leading spaces become tabs. Line endings
are normalized to LF; other spaces and final-newline differences are preserved.
Set indentation before initializing, since changing it later can appear as
content edits.

Changes are detected by content, not modification times. Compatible edits merge;
overlapping edits and edit-versus-delete cases need explicit resolution. Keep
backups of both your notes and `.appletextnotes`, which contains saved note content
as well as sync state. OAuth and CloudKit are not supported.

## Conflicts

For text conflicts, edit the original note and remove all conflict markers, then
run the printed `resolve` command. The `_remote-conflict.txt` companion is excluded
from note discovery and removed after successful resolution. Further remote edits
are checked before uploading your resolution.

When a remote counterpart cannot be identified, choose deliberately:

| Command                                 | Result                                                                                            |
| --------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `resolve --keep-local FILE`             | Upload the file as a separate new note. Any unrecognized counterpart remains remote.              |
| `resolve --accept-remote-deletion FILE` | Confirm its remote counterpart is gone and delete the local file. No remote messages are deleted. |
| `link FILE --remote-uid UID`            | Associate a known remote note with the file, then run `sync`.                                     |

Sync prints quoted commands and possible matches. Only link a UID you know belongs
to the file. An empty candidate list does not prove remote deletion. If a command
reports that the counterpart can now be identified, run `sync` to review it.

## Troubleshooting

| Problem                              | Action                                                                                                                                              |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Missing or invalid settings          | Correct the named `APPLETEXTNOTES_` setting. Check dotenv precedence above.                                                                         |
| Automatic sync is inactive           | Check GUI login, the dotenv password, and agent error logs. Rerun `init` to refresh registration.                                                   |
| Workspace is locked                  | Let the other sync finish, then retry.                                                                                                              |
| Sync stopped after an interruption   | Rerun `sync` to recover pending operations. If it still fails, back up the workspace before manual repair; do not delete state to bypass the error. |
| Workspace belongs to another account | Create a separate workspace for the new account or mailbox.                                                                                         |

See [validation and Apple interoperability](validation.md) for testing details.
