# Pulse candidate image build
After this tool is merged, run `ops/pulse/build-image.sh <reviewed-commit>` from an authorized checkout. It creates a separate candidate tag and imports the application as the image's non-root user with no network. It does not replace the current tag, start a web service, load deployment credentials, or change any timer or repository.

The current server-only deployment controller is not wired to this script. Switching it over is a separate reviewed operator change. To adopt it, keep the currently running image as rollback, gate recreation on this script, then require internal and public health checks with the same persistent volumes. On failure, reuse the known-good image, not a new build under the same umask.

On December 22, an automatic rebuild and its fallback both failed because copied source mode bits made Python modules inaccessible to the runtime user. A clean archive of the exact reviewed revision, normalized read/execute bits, and an unprivileged import test were used to restore Pulse. This helper makes that verified build path repeatable and keeps untracked environment backups out of the build context.
