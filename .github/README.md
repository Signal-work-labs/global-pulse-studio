# PR and main-branch validation

The CI workflow runs on pull requests and pushes to main, with a manual rerun
option and a weekly scheduled recheck for newly disclosed advisories. It uses
read-only repository permissions, commit-pinned actions,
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
  with networking disabled. Both x64 and ARM64 candidates are built from
  pinned official multi-architecture base-image digests and the hashed Python
  lock. Anchore Grype scans each exact candidate, failing on high/critical
  vulnerabilities whether or not a fix exists. No images are published.

Dependabot version updates are configured for Python, npm, Docker and GitHub
Actions. They create reviewable PRs once this configuration reaches the
default branch; security-alert/automatic-security-update settings are separate.
No automatic merge is configured. Check lock consistency after each update.
The Alpine OS packages are upgraded and resolved during image build; the image scanner
checks the installed packages rather than assuming they are safe.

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


## Runtime base comparison (2026-12-23)

The previous Debian-based candidate returned 86 distinct high/critical CVE
identifiers (333 package/advisory matches) on each architecture. An isolated
ARM64 candidate built from the official Python 3.12 Alpine digest with Alpine
upgrades and FFmpeg 9.1 returned 13 distinct high-risk CVEs (83 matches) in the
same Grype release, no critical matches, and no reported fixed versions for
those remaining advisories. This is a reduction, not proof of security.
Check both architectures independently. All 367 backend tests passed in the
Alpine candidate as non-root with networking disabled and adequate test scratch
space; the bundled Hindi render toolchain was available. The runtime continues
to use UID/GID 1000. CI now tests the actual candidate on both architectures,
not only the host's Debian-based Python environment. Keep high/critical
scans and Python audit blocking; no exceptions. Do not deploy before all
checks and the persistent-volume compatibility preflight pass.
