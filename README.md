# appletextnotes

Synchronize one IMAP Notes mailbox with editable UTF-8 plain-text files. Python
3.14 and Git (for the default merge command) are required. macOS and Linux are
supported.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install
appletextnotes:

```bash
uv tool install appletextnotes
appletextnotes --help
```

Set connection settings in your environment or an optional `.env` in the workspace
or current working directory. Explicit command-line settings take precedence over
environment variables, followed by the current directory's `.env`, then the
workspace's `.env`. `--env-file PATH` replaces both default dotenv files. Passwords
have no CLI argument.
If `APPLETEXTNOTES_IMAP_PASSWORD` is unset, network commands prompt for it with input
hidden. The entered password is used only for that invocation and is never saved.
Set the variable for unattended commands. An explicitly empty password is invalid.

```bash
export APPLETEXTNOTES_IMAP_SERVER=imap.example.org
export APPLETEXTNOTES_IMAP_USERNAME=you@example.org
# Optionally set APPLETEXTNOTES_IMAP_PASSWORD to skip the password prompt.
mkdir notes
cd notes
appletextnotes init --no-launch-agent
appletextnotes sync --dry-run
appletextnotes sync
appletextnotes status --json
# Enable automatic sync on macOS after reviewing the first sync:
appletextnotes init
```

`init --create-folder` explicitly permits creating a missing mailbox. Subsequent
commands never recreate a missing mailbox. The default mailbox is `Notes`.
`--workspace PATH` selects a workspace; other commands also search parent
directories for an initialized workspace. Global options precede the command.
`status` is offline and does not read credentials.

On macOS, `init` installs and starts a user launch agent for this workspace by
default. Automatic sync applies changes immediately, including deletions; use
`init --no-launch-agent` to review a dry run first or to manage sync yourself.
Linux skips launch-agent installation. Repeating `init` preserves existing notes
and sync state and refreshes the agent; it rejects a different account or mailbox.

The agent runs `appletextnotes watch` with the active Python installation. It
reconciles both directions at startup and every ten minutes, and checks note
contents every two seconds to upload local `.txt` creations, edits, renames and
deletions. Only files in the workspace root participate; conflict companions,
metadata and other file types are ignored. Content polling catches in-place
editor saves as well as file replacements. Unchanged notes cause no uploads.
Conflicts use the same preservation and explicit resolution rules as manual sync.
Connection or configuration failures retry after 30 seconds; local edits made
during a sync are checked again afterward. The agent runs while you are logged in,
restarts after a crash, and resumes checking after the Mac wakes.

Background sync cannot prompt for a password and does not inherit exported shell
variables. Set `APPLETEXTNOTES_IMAP_PASSWORD` in the workspace's `.env`, the
initialization directory's `.env`, or the explicit `--env-file PATH` supplied to
`init`. Restrict access to credential files, for example with `chmod 600 .env`.
Alternatively, supply it through the user's launchd environment. Passwords are
never copied into the plist or sync state. A password entered at the `init` prompt
is used only to initialize the workspace; the agent needs one of these unattended
sources. Dotenv passwords are read again on every sync, so updates need no restart.

Each workspace has its own
`~/Library/LaunchAgents/com.appletextnotes.sync.<workspace-id>.plist`; `init`
prints the exact path. The packaged template is
[`src/appletextnotes/templates/com.appletextnotes.sync.plist`](src/appletextnotes/templates/com.appletextnotes.sync.plist).
The installed plist preserves effective non-secret settings, `PATH`, the original
working directory and any explicit dotenv path. Run `init` again to refresh these
settings or the Python installation path after changing them. Logs are written to
`.appletextnotes/agent.stdout.log` and `.appletextnotes/agent.stderr.log`.
Installation failures leave the workspace intact; rerun `init` from your logged-in
macOS session to retry.

To stop automatic sync, replace the example ID with the path printed by `init`:

```bash
agent="$HOME/Library/LaunchAgents/com.appletextnotes.sync.<workspace-id>.plist"
launchctl bootout "gui/$(id -u)" "$agent"
rm "$agent"
```

`init --no-launch-agent` skips installation and leaves an existing agent running.
You can also run `appletextnotes watch` in the foreground on macOS or Linux;
Ctrl-C stops it. It requires an initialized workspace and unattended credentials.

- `pull` downloads remote changes and propagates unchanged remote deletions locally.
- `push` uploads local changes and propagates unchanged local deletions remotely.
- `sync` reconciles both directions, including three-way merges.
- `--dry-run` on these commands reads and plans without writing local or remote data.
- `resolve FILE` uploads an edited conflict file after checking the latest remote version.
- `resolve --keep-local FILE` resolves uncertain identity by uploading a separate new note.
- `resolve --accept-remote-deletion FILE` confirms no remote note belongs to the file and deletes it locally.
- `link FILE --remote-uid UID` explicitly associates a tracked file with a remote note.

Directional commands defer merges requiring writes to both sides; use `sync` for
those changes. JSON plans name each action. Exit codes are `0` for success, `1`
for operational errors, `2` for invalid configuration/input, and `3` for conflicts
or uncertain identity. `status --json` reports persisted state, including pending
operations and original conflict versions. Text status also compares local files.

Each note's first line is its title. Imported filenames match `[a-z0-9_-]+\.txt`,
such as `meeting-notes.txt`, with numeric suffixes such as `meeting-notes-2.txt`
for duplicate titles or occupied names (ignoring case). Titles are converted to
lowercase ASCII, with accents removed and punctuation or whitespace replaced by
hyphens. Titles without usable characters use `untitled.txt`. Identifiers live
only in `.appletextnotes/state.json`. Title edits do not rename files; existing
tracked filenames, including older ID suffixes, remain
valid. Create new notes as `.txt` files in the workspace root. Files are compared
by content, independently of mtimes.
Deletion is a synchronization action: use a dry run to review it.

All incoming HTML becomes plain text before comparison, storage, or merging.
Formatting, images, attachments (including text attachments), scripts and styles
are discarded. HTML alternatives take precedence over plain alternatives. Block
breaks, list labels and table cells remain readable. Outgoing messages are always
UTF-8 `text/plain`, with Apple note identification headers. Importing HTML alone
does not replace the remote message.

Complete groups of four leading spaces become actual tabs; remainder, inline and
trailing spaces remain. LF line endings and final-newline differences are preserved.
Set `APPLETEXTNOTES_INDENT_SPACES` or `--indent-spaces` to change the width before
initializing a workspace; changing it later can appear as content edits.

| Setting (`APPLETEXTNOTES_` prefix) | Default                                              |
| ---------------------------------- | ---------------------------------------------------- |
| `IMAP_SERVER`, `IMAP_USERNAME`     | Required for network commands                        |
| `IMAP_PASSWORD`                    | Prompted if unset                                    |
| `IMAP_FOLDER`                      | `Notes`                                              |
| `IMAP_SECURITY`                    | `tls`; alternatively `starttls` (required, verified) |
| `IMAP_PORT`                        | 993 for TLS; 143 for STARTTLS                        |
| `TIMEOUT_SECONDS`                  | 30                                                   |
| `INDENT_SPACES`                    | 4                                                    |
| `MERGE_TIMEOUT_SECONDS`            | 30                                                   |
| `MERGE_COMMAND`                    | JSON argv shown below                                |

The default merge command works outside a Git repository:

```json
["git", "merge-file", "--stdout", "--diff3", "{local}", "{base}", "{remote}"]
```

Override it using `APPLETEXTNOTES_MERGE_COMMAND` or `--merge-command` with a JSON
argument array. All three placeholders are required. No shell is involved; shell
metacharacters are literal. Literal braces in other arguments must be doubled.
Inputs are UTF-8 files in a temporary `.appletextnotes` directory. The tool must output
the complete merged text on stdout: exit 0 means clean, exit 1 means conflicted.
The built-in Git adapter also accepts Git's positive conflict counts up to 127.
Timeouts, invalid UTF-8, missing executables and other exit codes stop the operation
without uploading. Interactive tools require a noninteractive wrapper.

Sync compares current local and remote canonical text against `base_text`, the
last shared version saved in state (`base_hash` is its SHA-256 digest). One-sided
changes are propagated. Identical changes on both sides advance the base. Different
changes on both sides trigger a three-way merge; clean merges are saved locally
and uploaded automatically. There is no "newest timestamp wins" rule. `pull` and
`push` defer these merges; `sync --dry-run` only plans them.

Unresolved merges create identical marked copies in the tracked file and a
`_remote-conflict.txt` companion. This suffix is reserved for conflict copies;
legacy `.remote-conflict.txt` copies remain excluded from note discovery and are
removed on resolution. State retains the original inputs in
`conflict.base`, `conflict.local`, and `conflict.remote`. The remote stays unchanged.
Edit the tracked file, remove all conflict markers, then run
`appletextnotes resolve FILE`.
`sync`, `pull`, and `push` print one shell-quoted resolve command per recorded
text or deletion conflict, including on repeat runs. Commands use the active CLI
executable and include the workspace and any explicit `--env-file`; reuse the same
connection settings when resolving.
Hints go to stderr, preserving JSON on stdout. Dry runs omit resolve commands
because planned conflicts have not been recorded yet.
Further remote edits are merged against the remote version observed at conflict
creation. Companions are excluded from note discovery and removed after successful
resolution. Repeated syncs preserve in-progress edits until you explicitly resolve.
Edit-versus-delete conflicts also preserve both observations. Saving a resolved
file and running `resolve` chooses to retain that note.

Identity uses known UIDs within UIDVALIDITY, then unique Apple UUIDs, Message-IDs,
and exact canonical content. Titles and timestamps are never identity evidence.
Clients that replace both UUID and content can require explicit linking; ambiguous
remote additions are held for review rather than causing local deletions. Use a
read-only IMAP client to inspect UIDs when linking.

For identity conflicts, sync prints copyable commands for these choices:

- **Keep the local file:** `appletextnotes resolve --keep-local FILE` uploads its
  current text as a separate new note with fresh identifiers. Existing remote
  notes stay unchanged. If an unrecognized counterpart still exists, both notes
  will remain.
- **Accept the remote deletion:**
  `appletextnotes resolve --accept-remote-deletion FILE` confirms none of the remote
  notes belongs to this file, removes the local file and records a tombstone.
  It does not delete any remote messages.
- **Associate a known counterpart:** `appletextnotes link FILE --remote-uid UID`
  associates the file with a remote note you have identified. Run sync afterward
  to reconcile the content.

Candidates listed in state and sync hints share an Apple UUID, Message-ID, or
exact saved base content with the file. Other unmatched messages are not listed
as candidates. An empty candidate list means no such evidence was found, not that
remote deletion is certain: some clients change both identity headers and text.
Sync refreshes existing identity conflicts and clears them automatically if a
unique counterpart can be identified again.

The explicit resolve choices recheck the mailbox and refuse if the counterpart
can now be identified; run sync to review it. Deletion also rechecks local content
and remote observations before removing the file. Operation intents preserve the
choice and observations for recovery after interruption.

Unmatched remote messages that already share an Apple UUID can be imported as
separate files, preserving each version without selecting a winner. Downloads
record these observations; a further unexpected version still stops the operation.
Uploads and remote deletions retain their duplicate-version checks.

Durable metadata lives solely in `.appletextnotes/state.json`, including merge bases,
identity evidence, conflicts, completed tombstones, operation intents and recovery
checkpoints. Atomic replacements and a transient directory lock protect writes.
There are no per-note modification timestamps in state: local mtimes and remote
message dates do not drive change detection or conflict resolution. Outgoing IMAP
messages have a `Date` header, but it is not stored as a note timestamp in state.
The workspace-level `last_successful_sync` is an ISO 8601 UTC timestamp updated
after a non-dry-run `sync`, `pull`, or `push` completes without conflicts. It starts
as `null` and remains unchanged on conflicts, errors, and dry runs; it is diagnostic
metadata, not a basis for deciding which content to keep.
Symlinks and workspace escapes are rejected. Credentials are not stored in state.
The state file **does contain note content**; protect and back it up with your files.
Do not reuse a workspace with a different account, mailbox or transport identity.

APPEND intent is saved before transmission. Uploads use an operation-specific
Message-ID and verify content before retiring the old UID. Restart searches before
retrying an uncertain APPEND, preventing duplicate uploads. Only the exact old UID
is flagged deleted. Selective expunge requires UIDPLUS; other servers keep that
message flagged until another client expunges it. Mailbox-wide EXPUNGE and CLOSE
are never issued. IMAP cannot provide a cross-client transaction: ambiguous races
stop and retain observations in pending state. Back up state before manually
repairing pending operations; do not delete state to bypass a recovery error.

See [contributing](CONTRIBUTING.md), [release procedures](docs/releasing.md), and
[validation and Apple interoperability](docs/validation.md). Background scheduling,
OAuth, attachment synchronization and CloudKit are outside this version's scope.

The development/release conventions are adapted from
[mdfluence](https://github.com/geopanther/mdfluence). Apple note headers and
replacement identity behavior were inspected in
[ImapNotes3](https://github.com/niendo1/ImapNotes3).
