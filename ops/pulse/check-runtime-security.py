"""Check exact candidate's mitigations and native source-build inventory."""
import hashlib
import importlib.util
import re
import sqlite3
import subprocess
from pathlib import Path

# From the current reviewed 9.1 build, including automatically selected
# dependencies. Expanding this list requires reviewing upstream advisories.
FILTERS = {
    "aformat", "anull", "aresample", "atrim", "alphamerge", "crop", "fade",
    "format", "fps", "hflip", "null", "overlay", "rotate", "scale", "setpts",
    "transpose", "trim", "vflip", "abuffer", "buffer", "abuffersink", "buffersink",
}


def parse_filters(output: str) -> set[str]:
    return set(re.findall(r"^\s*[.A-Z]{2,3}\s+(\w+)\s+\S+->\S+", output, re.M))


def parse_protocols(output: str) -> dict[str, set[str]]:
    protocols = {"Input": set(), "Output": set()}
    section = None
    for line in output.splitlines():
        if line.strip() in ("Input:", "Output:"):
            section = line.strip()[:-1]
        elif section and line.strip():
            protocols[section].add(line.strip())
    return protocols


def run(*args: str) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def main() -> None:
    assert subprocess.run(["apk", "info", "-e", "sqlite-libs"], capture_output=True).returncode == 1
    assert not list(Path("/usr/lib").glob("libsqlite3.so*"))
    assert not list(Path("/lib").glob("libsqlite3.so*"))
    with sqlite3.connect(":memory:") as conn:
        assert conn.execute("select 1").fetchone() == (1,)
        assert sqlite3.sqlite_version == "3.55.0"
        assert not any("ENABLE_FTS5" in row[0] for row in conn.execute("pragma compile_options"))
        try:
            conn.execute("create virtual table fts using fts5(x)")
        except sqlite3.OperationalError as exc:
            assert "no such module: fts5" in str(exc)
        else:
            raise AssertionError("FTS5 unexpectedly available")
        libs = {line.split()[-1] for line in Path("/proc/self/maps").read_text().splitlines()
                if "/libsqlite3.so" in line}
        assert libs == {"/usr/local/lib/libsqlite3.so.0"}, libs
    assert importlib.util.find_spec("PIL.ImageMath") is None
    assert importlib.util.find_spec("PIL._imagingmath") is None
    actual = parse_filters(run("ffmpeg", "-hide_banner", "-filters"))
    assert actual == FILTERS, (actual - FILTERS, FILTERS - actual)
    protocols = parse_protocols(run("ffmpeg", "-hide_banner", "-protocols"))
    assert protocols == {"Input": {"file", "pipe"}, "Output": {"file", "pipe"}}, protocols
    print(run("ffmpeg", "-version").splitlines()[0])
    for filename in ("/usr/local/bin/ffmpeg", "/usr/local/bin/ffprobe", "/usr/local/lib/libsqlite3.so.0"):
        with open(filename, "rb") as stream:
            print(hashlib.file_digest(stream, "sha256").hexdigest(), filename)
    print("No system SQLite library; source SQLite/FFmpeg inventory and Pillow mitigation verified.")


if __name__ == "__main__":
    main()
