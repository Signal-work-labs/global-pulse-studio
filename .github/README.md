# PR and main-branch validation

The CI workflow runs on pull requests and pushes to main, with a manual rerun
option. It uses read-only repository permissions, pinned GitHub-owned actions,
no production credentials, and disposable runner state.

- **backend:** install the hashed Python lock, check dependency consistency, and
  exercise the backend with FFmpeg, FFprobe and Hindi text support. A skipped
  test fails validation rather than silently omitting rendering coverage.
- **frontend:** install the npm lock with `npm ci`, run unit tests, and compile
  the production UI.
- **dependency-audit:** check the exact Python lock against known advisories,
  and fail for moderate/high/critical npm advisories (low severities remain visible).
  The audit checks known advisories; it cannot prove that dependencies are safe.
- **candidate-image:** build the exact tested Git revision using
  `ops/pulse/build-image.sh`, and smoke-import the application as a non-root user
  with networking disabled. No images are published.

Review green results for the exact PR head before merging. These jobs do not
deploy, alter GitHub repository settings, or modify the VPS updater. Requiring
the checks in branch protection or the deployment controller is a separate,
explicit operator decision.

## Pending upstream Pillow patch

As of 2026-12-23, CVE-2026-137940 is reported against Pillow 13.0.0.
The [maintainer advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
identifies 13.1.0 as the fixed version, but it is not yet released on PyPI.
Pulse does not use ImageMath, the affected operation, and limits upload,
Commons and render decoding to JPEG, PNG and WebP before parser dispatch.
These constraints reduce exposure; they are not a dependency patch.
Do not ignore the advisory or downgrade to an older vulnerable release.
Update the hash-locked dependency when the official fixed release ships,
then rerun the full CI suite.
