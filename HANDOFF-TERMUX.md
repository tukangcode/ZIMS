# ZIMS Termux handoff

Work in progress on `wip/termux-jobs-setup-preview`, based on `feature/termux` at `4413187`. Continue on this branch or branch from it. Keep the working Termux installer available on the base branch while testing.

## What works on the base branch

A phone user confirmed that the CLI, TUI, libzim writer, FFmpeg, yt-dlp and zims-reader were installed. The diagnostic reported unavailable Android Downloads. The user wants to fix storage from the menu, view background builds, and preview YouTube and website items before archiving.

## Changes staged for integration

- `zims_terminal/background.py` tracks detached builds with JSON sidecars and private logs. Try `zims jobs` and `zims jobs ID --tail 20`. Older logs have no verified status.
- `zims_terminal/mobile.py` and `install-termux.sh` add storage checks and six installation stages. Termux CLI actions are `zims setup storage`, `zims setup basic` and `zims setup full`. These can request permissions or install packages.
- `zims_terminal/cli.py` and `jobs.py` add listing and build options. Try `zims list media @CHANNEL --tab videos --page 1 --limit 10` or `zims list web URL --max-pages 5 --depth 1`. Use the same source and settings with `zims build media` or `zims build web` and repeated `--pick` arguments.
- `luna/engines/m2_warc_mirror/warc_mirror.py` adds HTML preview and explicit page selection. Test that ordinary crawls still work.

## Next steps

1. **Fix the missing menu first.** Interactive `zims setup` calls `tui.setup_menu()` which is not implemented. The old TUI is unchanged. Keep keys 1–9, use 8 for setup and add 0 for jobs. The current number bindings only handle 1–9. Include refresh, job details, recent log lines, and a way back on narrow screens.
2. Show storage status, free space, diagnostics, and basic/full install progress. Confirm package changes and storage actions. Keep Android permission prompts interactive. Recheck Downloads after permission changes and preserve private HOME access when denied.
3. Connect media and web review menus to `jobs.list_items`. Expose tab, channel from video, page, limit, quality, subtitles, depth and page count as applicable. Show titles and identifiers, let users select with Space and accept with Enter. Carry exact picks into foreground and background commands. Clear stale picks on source or range changes. Handle redirects and selection failures explicitly.
4. Add tests for interrupted jobs, inaccessible process metadata, rejected storage prompts, mocked YouTube listings, and a local website with linked pages and assets. Verify preview skips assets, selected builds exclude unchecked pages, and ordinary builds remain compatible. Update TERMUX.md and TERMINAL.md.
5. Run `python tests/test_mobile.py` and `python tests/test_terminal.py`. Dispatch the Termux and Terminal workflows on this branch if available. Their push filters exclude this WIP branch. Test Android permission prompts on a physical phone.

## Verification at checkpoint

Existing local suites passed 18 tests with one live Kiwix test skipped. No dedicated tests cover the new menus or selection paths yet. Live YouTube, Android permissions, and the revised installer remain unverified on this branch. Keep private log paths and URLs out of public bug reports.
