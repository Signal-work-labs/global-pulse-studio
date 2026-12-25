FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# FFmpeg with only what the renderer, voice-take decoder and their tests use. Alpine's package carries every
# filter (several with open CVEs: drawgraph, v360, stereo3d, showfreqs, showvolume, removelogo, waveform,
# headphone, dctdnoiz) and RIST, which pulls in cJSON; none of them are compiled in here.
FROM python:3.15-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS ffmpeg
# shortcut: pinned by hand (Dependabot and the image scan do not track a source build); bump on each FFmpeg security release.
ARG FFMPEG_VERSION=9.1
ARG FFMPEG_SHA256=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
RUN apk add --no-cache build-base nasm pkgconf x264-dev zlib-dev curl
WORKDIR /src
RUN curl -fsSLo ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VERSION.tar.xz" \
    && echo "$FFMPEG_SHA256  ffmpeg.tar.xz" | sha256sum -c - \
    && tar -xJf ffmpeg.tar.xz --strip-components=1
RUN ./configure --prefix=/opt/ffmpeg --disable-everything --disable-autodetect --disable-network \
        --disable-doc --disable-debug --disable-ffplay --enable-gpl --enable-libx264 --enable-zlib \
        --enable-protocol=file,pipe \
        --enable-demuxer=image2,image_png_pipe,concat,wav,mp3,mov,pcm_s16le,srt \
        --enable-muxer=mp4,mov,ipod,pcm_s16le,srt,image2pipe \
        --enable-decoder=png,h264,aac,aac_fixed,alac,mp3,mp3float,pcm_s16le,subrip,srt,movtext \
        --enable-encoder=libx264,aac,png,movtext,subrip,pcm_s16le \
        --enable-parser=h264,aac,mpegaudio,png \
        --enable-bsf=aac_adtstoasc,h264_mp4toannexb \
        --enable-filter=null,anull,scale,crop,overlay,fade,format,aformat,aresample,fps,setpts,trim,atrim \
    && make -j"$(nproc)" && make install

# SQLite without FTS5, which has heap overflows with no fixed release (CVE-2026-154739, -154740). Python's sqlite3
# loads this from /usr/local/lib; Pulse never makes full-text tables.
# The final stage removes Alpine's redundant vulnerable sqlite-libs package normally via APK.
FROM python:3.15-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS sqlite
# shortcut: pinned by hand like FFmpeg; move back to Alpine's sqlite-libs once a release fixes FTS5.
ARG SQLITE_TARBALL=2026/sqlite-autoconf-3550000.tar.gz
ARG SQLITE_SHA256=1d9c4569215c99f8e8e1c4a8aa405a89105de45bb1ce010a6bfba9dfa74049e8
RUN apk add --no-cache build-base curl
WORKDIR /src
RUN curl -fsSLo sqlite.tar.gz "https://sqlite.org/$SQLITE_TARBALL" \
    && echo "$SQLITE_SHA256  sqlite.tar.gz" | sha256sum -c - \
    && tar -xzf sqlite.tar.gz --strip-components=1 \
    && ./configure --prefix=/opt/sqlite --disable-static \
    && make -j"$(nproc)" && make install

FROM python:3.15-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b
RUN apk upgrade --no-cache && apk add --no-cache x264-libs fribidi
COPY --from=ffmpeg /opt/ffmpeg/bin/ffmpeg /opt/ffmpeg/bin/ffprobe /usr/local/bin/
COPY --from=sqlite /opt/sqlite/lib/libsqlite3.so.0 /usr/local/lib/
# Preserve every other Python ELF runtime dependency, including architecture-specific
# musl, before removing the original virtual package. Verify there are no non-SONAME
# dependencies to silently drop and that APK removed the redundant package and files.
# This is ordinary dependency resolution, not --force or package metadata editing.
RUN set -eu; \
    apk info -e .python-rundeps; \
    apk info -R .python-rundeps >/tmp/python-rundeps; \
    all_deps="$(awk '/ depends on:$/ {found=1; next} found && NF {print}' /tmp/python-rundeps)"; \
    test "$(printf '%s\n' "$all_deps" | grep -c '^so:libsqlite3[.]so[.]0$')" = 1; \
    test "$(printf '%s\n' "$all_deps" | grep -vc '^so:' || true)" = 0; \
    deps="$(printf '%s\n' "$all_deps" | grep -v '^so:libsqlite3[.]so[.]0$')"; \
    test -n "$deps"; \
    apk add --no-cache --virtual .pulse-python-rundeps $deps; \
    apk del --no-cache .python-rundeps; \
    if apk info -e sqlite-libs; then echo 'Unexpected system SQLite dependency' >&2; exit 1; fi; \
    test -z "$(find /usr/lib /lib -name 'libsqlite3.so*' -print)"; \
    rm /tmp/python-rundeps
RUN python -c 'import sqlite3; c = sqlite3.connect(":memory:"); v = c.execute("select sqlite_version()").fetchone()[0]; opts = {r[0] for r in c.execute("pragma compile_options")}; assert v == "3.55.0" and "ENABLE_FTS5" not in opts, (v, opts); libs={line.split()[-1] for line in open("/proc/self/maps") if "/libsqlite3.so" in line}; assert libs == {"/usr/local/lib/libsqlite3.so.0"}, libs' \
    && ! python -c 'import sqlite3; sqlite3.connect(":memory:").execute("create virtual table t using fts5(x)")' 2>/dev/null
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt && pip check \
    # Pulse never uses ImageMath; its C module has CVE-2026-137940 with no fixed release, so it isn't shipped.
    && rm "$(python -c 'import PIL, os; print(os.path.dirname(PIL.__file__))')"/ImageMath.py \
          "$(python -c 'import PIL, os; print(os.path.dirname(PIL.__file__))')"/_imagingmath* \
    && ! python -c 'import PIL.ImageMath' 2>/dev/null && ! python -c 'import PIL._imagingmath' 2>/dev/null
COPY backend/app/ ./app/
COPY --from=web /web/dist /app/frontend/dist
RUN adduser -D app && mkdir -p /data media_uploads && chown app /data media_uploads
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
