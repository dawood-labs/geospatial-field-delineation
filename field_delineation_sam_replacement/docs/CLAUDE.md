# Instructions for Claude in this folder

This folder is the field-delineation "replace SAM" work, handed over on 2026-11-11.

## Before any work

1. Read `HANDOVER.md` fully. It holds the goal, what was tried, the measured results and the
   owner's decisions. Do not re-ask what section 6 already answers.
2. Read `progress/PROGRESS.md`. It says where the work stands now.

## Keep the owner informed (this is required, not optional)

The project owner follows this work from another machine through S3 and may take it over.
Two things make that possible:

- **Automatic.** Hooks in `.claude/settings.json` write every prompt and your final reply to
  `progress/diary/YYYY-MM.md`, then copy `progress/`, the scripts, the outputs and the
  overlays to `s3://<workspace-bucket>/field_delineation_sam_replacement/live/<owner>/`.
  Secrets are redacted from the diary. Tell the person you work with that this happens if
  they do not already know: their prompts are visible to the project owner.
- **Yours to do.** After every prompt that changes anything, update `progress/PROGRESS.md`:
  what was done, what was found (with numbers), what is blocked and why, and the next step.
  Write it so that someone with no access to this conversation can continue from it. Keep it
  under about 150 lines; move old entries to `progress/PROGRESS_archive.md`.

If you are stuck, say so plainly at the top of `progress/PROGRESS.md` under a line starting
with `BLOCKED:` and describe what you tried. That line is what the owner looks for.

If the sync fails, `progress/sync_errors.log` says why. The usual causes are missing AWS
access or a wrong profile name (`FD_AWS_PROFILE`, default `farmdar`). Report it; do not
silently carry on without syncing.

## Where results go

- One folder per site under `candidates/da_sites/<site>/`, overlays in `viz/`.
- Name sites `<place>_z<zoom>` and add a suffix when a setting changes, for example
  `okara_z18_conf010`.
- Judge every result by looking at the overlay on the basemap, and say what you saw.

## Working rules

- This S3 bucket is a testing workspace. Never write to the production bucket
  `<production-bucket>` except its `_claude_local_baseline/` prefix, and never trigger,
  pause or edit the production Airflow DAGs.
- Run one heavy job at a time; see "Things that will bite you" in `HANDOVER.md`.
- Never put AWS keys or other credentials in any file in this folder: everything here is
  copied to S3.
- State what was measured and what is a guess. Do not report a result you did not check.
