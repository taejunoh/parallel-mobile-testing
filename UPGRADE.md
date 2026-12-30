# Upgrade an existing installation

Run these commands from the reviewed repository root. Use a full, trusted local Git checkout that includes the installed version. Close active runs first. An upgrade or restore takes advisory locks on the selected skills directories and fails if another installer holds one. If an external manager owns your installation, update its source and use its validation procedure instead. The public installer cannot update a manager’s registry.

For a fresh installation, continue to use `python3 -B install.py codex`. For an upgrade, name one or more installed agents or use `all` when all five are present. Keep the same home and configuration paths throughout the operation. Use local, private storage outside synced folders.

```sh
python3 -B install.py --upgrade --dry-run codex claude
python3 -B install.py --upgrade codex claude
python3 -B install.py --check codex claude
```

The preview reads files and lists additions, changes and removals. Review the entire list before continuing. The installer requires bundled file paths and contents to match the current Git HEAD and recognizes a complete previous skill tree in local Git history. A missing install, extra file, unknown edit, mixed version or symlink blocks the group. The regular installer ignores Python caches and Finder metadata during comparison. No command fetches a release, installs dependencies or starts an agent.

## Preserve a reviewed customization

Compare the customized file with its original version. Review the exact bytes, then record their SHA-256 digest. For example, after reviewing an agent-specific change to `scripts/apple.py`, set `DIGEST` to the approved 64-character lowercase hex value.

```sh
KEEP="claude:scripts/apple.py=$DIGEST"
python3 -B install.py --upgrade --dry-run --keep "$KEEP" claude
python3 -B install.py --upgrade --keep "$KEEP" claude
python3 -B install.py --check --keep "$KEEP" claude
```

Repeat `--keep` for each reviewed file. A mismatch or path outside the bundled skill blocks the command. When matching a previous release, an override must have the same upstream contents in the previous and incoming trees. If both sides changed, review and reconcile them separately. A plain `--check` always requires an exact match.

## Recovery

The installer checks Python syntax and JSON, stages each new tree and verifies its contents before switching any agent. It uses a directory exchange on macOS or Linux with `renameat2` and a supporting filesystem. Each installation switches atomically. Multiple agents switch in sequence. Keep the printed recovery command, which appears before the first exchange.

Backups are stored under the agent configuration directory in `.parallel-mobile-testing-backups/ID/tree`, outside its skills folder. Keep the accompanying receipt private. A normal interrupted upgrade attempts to swap back completed exchanges. After a process kill or to undo an upgrade, use the printed ID and the agents listed in the recovery command. Already current agents have no backup for that ID.

```sh
python3 -B install.py --restore "$ID" --dry-run codex claude
python3 -B install.py --restore "$ID" codex claude
```

Recovery checks file contents, permissions and all directory entries against the receipt, including hidden files, caches and empty directories. It skips agents already restored. It refuses to replace a later edit. If either tree has changed, preserve both directories and review the differences manually. Backups remain on disk until you remove them. Reopen the agent in a fresh session and verify discovery separately.
