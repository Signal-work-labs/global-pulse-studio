# Pulse candidate image build
After this tool is merged, run `ops/pulse/build-image.sh <reviewed-commit>` from an authorized checkout. It creates a separate candidate tag and imports the application as the image's non-root user with no network. It does not replace the current tag, start a web service, load deployment credentials, or change any timer or repository.

The current server-only deployment controller is not wired to this script. Switching it over is a separate reviewed operator change. To adopt it, keep the currently running image as rollback, gate recreation on this script, then require internal and public health checks with the same persistent volumes. On failure, reuse the known-good image, not a new build under the same umask.

On December 22, an automatic rebuild and its fallback both failed because copied source mode bits made Python modules inaccessible to the runtime user. A clean archive of the exact reviewed revision, normalized read/execute bits, and an unprivileged import test were used to restore Pulse. This helper makes that verified build path repeatable and keeps untracked environment backups out of the build context.

## Opt-in host controller adoption (Pulse only)

The shared timer is host-local and merging this PR does not change it. An
operator must save a copy of its deploy script, confirm the existing Pulse
Compose file defines service `web` and container `pulse-web`, and install this
reviewed helper at a fixed absolute path outside the working checkout. Keep the
existing shared lock and backup guard, and leave other app entries unchanged.

For Pulse alone, compare the fetched target against the running container's
full `org.opencontainers.image.revision` label rather than only Git HEAD.
Stop for manual triage if the running label is missing or not a recognized
commit. Keep existing CI gates; absent required checks are not approval.
Immediately after the common backup guard and before the generic build, add:

```bash
if [ "$app" = pulse ]; then
  /path/to/installed/rollout-reviewed.sh "$files" "$new"
  pulse_result=$?
  case "$pulse_result" in
    0) notify "pulse deployed ${new:0:7}: $subject" ;;
    3) notify "pulse rollback was not verified; operator action required" ;;
    *) notify "pulse candidate was not deployed; inspect deployment log" ;;
  esac
  if [ "$pulse_result" != 0 ]; then printf '%s\n' "$new" > "$skip"; fi
  continue
fi
```

The Pulse row must have exactly one Compose file. The helper smoke-imports
before any restart and checks the candidate label; it starts only `web`,
from a verified local image without builds/pulls. It verifies image identity
and container health after rollout and rollback, without modifying volumes or
configuration. Keep the captured incumbent tag through later verification.

Validate the host patch with `bash -n`; before and after the first approved
rollout, inspect the image, mounts, and public `/api/health`. Keep the saved
controller for adoption rollback. If image rollback cannot be verified,
investigate under the same lock using the retained tag instead of rebuilding
repeatedly. Review incompatible data migrations separately before any deploy.

### Native source-build security review

The runtime uses hash-pinned, source-built SQLite without FTS5. It preserves
the Python base image's other shared-library dependencies via normal APK
dependency resolution and removes the redundant vendor `sqlite-libs`
package (rather than hiding its findings). The image build and CI assert the
actual loaded path, absence of the redundant library and inability to
create an FTS5 table. Grype's two FTS5 exceptions are removed; the existing
high/critical gate still applies to all detected packages.

FFmpeg's input archive is hash-pinned in the Dockerfile. CI checks the exact
compiled filter and protocol inventory and logs the candidate binaries'
SHA-256 hashes and version. Native source builds must still be checked
against upstream advisories when reviewing new releases; a package scan
does not establish complete source-level coverage.

Pillow CVE-2026-137940 (ImageMath) still has no published fixed PyPI release
as of 2026-12-25. The existing exception is unchanged; the build and CI assert
both affected modules are absent. Upgrade to the published fixed wheel,
verify the hash lock and remove that exception when available. This is an
explicit residual advisory, not a claim of zero vulnerabilities.
