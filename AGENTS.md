# ai-tooling

Skills, agent definitions and slash commands that work in any AI coding tool, with an installer for macOS, Linux and Windows.

## Commands

```bash
pre-commit run --all-files
./install.sh --dry-run      # shows what would be installed, changes nothing
```

The hooks run the installer and skill tests through `tests/run-suite.sh`.

## Where things are

- `skills/<name>/SKILL.md`, `agents/` and `commands/` hold the content.
- `harnesses.tsv` says which folder each kind goes to. `install.sh` and `install.ps1` read it.
- The installer's design is in `docs/superpowers/specs/2026-07-08-installer-design.md`.

## Rules

- Work on a branch and open a pull request. Do not push to `main`.
- Write skills without assuming one tool. No tool-specific names where plain words will do.
- `install.sh` and `install.ps1` must behave the same. Change both. Only CI checks `install.ps1`; the local hooks do not.
- The installer never overwrites a file it did not put there unless given `--force`.
- Do not run the installer without `--dry-run` unless asked. It writes to the home folder.
- The duty-cycle figures in the voltage skill's Tooling section come from `calibrate.sh`. Rerun it and paste its output; do not edit them by hand.
- The installer exits 2 when it skipped something, also on a dry run. That is not an error.
