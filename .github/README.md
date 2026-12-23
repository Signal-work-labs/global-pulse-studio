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
  and fail for high/critical npm advisories (lower severities remain visible).
  The audit checks known advisories; it cannot prove that dependencies are safe.
- **candidate-image:** build the exact tested Git revision using
  `ops/pulse/build-image.sh`, and smoke-import the application as a non-root user
  with networking disabled. No images are published.

Review green results for the exact PR head before merging. These jobs do not
deploy, alter GitHub repository settings, or modify the VPS updater. Requiring
the checks in branch protection or the deployment controller is a separate,
explicit operator decision.
