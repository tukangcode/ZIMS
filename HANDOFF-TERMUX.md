# ZIMS Termux handoff

Work in progress on `wip/termux-jobs-setup-preview`, based on `feature/termux` at `4413187`. Continue on this branch or branch from it. Keep the working Termux installer available on the base branch while testing.

## What works on the base branch

A phone user confirmed that the CLI, TUI, libzim writer, FFmpeg, yt-dlp and zims-reader were installed. The diagnostic reported unavailable Android Downloads. The user wants to fix storage from the menu, view background builds, and preview YouTube and website items before archiving.

## Changes staged for integration

- `zims_terminal/background.py` tracks detached builds with JSON sidecars and private logs. Try `zims jobs` and `zims jobs ID --tail 20`. Older logs have no verified status.
- `zims_terminal/mobile.py` and `install-termux.sh` add storage checks and six installation stages. Termux CLI actions are `zims setup storage`, `zims setup basic` and `zims setup full`. These can request permissions or install packages.
- `zims_terminal/cli.py` and `jobs.py` add listing and build options. Try `zims list media @CHANNEL --tab videos --page 1 --limit 10` or `zims list web URL --max-pages 5 --depth 1`. Use the same source and settings with `zims build media` or `zims build web` and repeated `--pick` arguments.
- `luna/engines/m2_warc_mirror/warc_mirror.py` adds HTML preview and explicit page selection. Test that ordinary crawls still work.

## Menu integration

The Termux menu now uses 0 for background jobs and 8 for setup. Media and website reviews offer fetch and selection before building. See TERMUX.md for commands. Both GitHub workflows now run on pushes to this branch.

## Remaining device checks

Test real Android permission dialogs, restricted process visibility, background jobs under battery management, live YouTube listing and downloading permitted media. The automated tests use a simulated media provider and a local HTTP site. Never share private log contents without reviewing them.
