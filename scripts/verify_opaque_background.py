#!/usr/bin/env python3
"""Verify jcode paints its theme background over the terminal's own.

Spawns the built jcode TUI in a PTY, replies to terminal queries advertising a
black terminal background, and checks that the rendered stream emits explicit
truecolor background SGRs (48;2;...). Before the opaque-background feature,
the TUI left unpainted cells on the terminal's default background, so no
background SGR was emitted and the terminal's theme showed through. The exact
fill colors are covered by the crate's unit tests; this script catches the
end-to-end regression where the TUI goes back to a transparent background.
"""

import os
import fcntl
import pty
import re
import struct
import termios
import select
import subprocess
import sys
import time

JCODE = os.path.expanduser("~/.jcode/builds/current/jcode")

SGR_BG_RGB = re.compile(rb"48;2;(\d+);(\d+);(\d+)[;m]")
SGR_BG_256 = re.compile(rb"\x1b\[48;5;(\d+)m")


def reply_queries(master_fd: int, buffer: bytes) -> bytes:
    bg = b"0000"  # black terminal background
    fg = b"ffff"
    replies = [
        (b"\x1b[6n", b"\x1b[1;1R"),
        (b"\x1b[c", b"\x1b[?62;c"),
        (b"\x1b]10;?\x1b\\", b"\x1b]10;rgb:%s/%s/%s\x1b\\" % ((fg,) * 3)),
        (b"\x1b]11;?\x1b\\", b"\x1b]11;rgb:%s/%s/%s\x1b\\" % ((bg,) * 3)),
        (b"\x1b]10;?\x07", b"\x1b]10;rgb:%s/%s/%s\x07" % ((fg,) * 3)),
        (b"\x1b]11;?\x07", b"\x1b]11;rgb:%s/%s/%s\x07" % ((bg,) * 3)),
        (b"\x1b[14t", b"\x1b[4;600;800t"),
        (b"\x1b[16t", b"\x1b[6;16;8t"),
        (b"\x1b[18t", b"\x1b[8;24;80t"),
    ]
    while True:
        first = None
        for query, response in replies:
            idx = buffer.find(query)
            if idx != -1 and (first is None or idx < first[0]):
                first = (idx, query, response)
        if first is None:
            return buffer
        _, query, response = first
        os.write(master_fd, response)
        buffer = buffer.replace(query, b"", 1)


def run_capture(seconds: float = 10.0) -> bytes:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 800, 600))
    env = dict(os.environ)
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    for k in (
        "JCODE_THEME",
        "TERM_PROGRAM",
        "TERM_PROGRAM_VERSION",
        "TMUX",
        "STY",
        "SSH_TTY",
        "SSH_CONNECTION",
        "SSH_CLIENT",
        "KITTY_WINDOW_ID",
        "GHOSTTY_RESOURCES_DIR",
        "WEZTERM_PANE",
        "ZELLIJ",
    ):
        env.pop(k, None)
    proc = subprocess.Popen(
        [JCODE],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        close_fds=True,
    )
    os.close(slave)
    out = b""
    buf = b""
    deadline = time.time() + seconds
    while time.time() < deadline:
        r, _, _ = select.select([master], [], [], 0.2)
        if master in r:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            buf += chunk
            buf = reply_queries(master, buf)
    try:
        os.write(master, b"\x03\x03")
        time.sleep(0.5)
    except OSError:
        pass
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
    os.close(master)
    return out


def bg_colors(raw: bytes) -> set[tuple[int, int, int]]:
    return {(int(r), int(g), int(b)) for r, g, b in SGR_BG_RGB.findall(raw)}


def main() -> int:
    print("capturing with black background reply (expect opaque theme)...")
    raw = run_capture()
    bgs = bg_colors(raw)
    print(f"distinct truecolor background colors emitted: {sorted(bgs)}")
    if not bgs:
        print("FAIL: TUI emitted no explicit background colors; terminal theme shows through")
        return 1
    print("PASS: jcode paints its theme background over the terminal's theme")
    return 0


if __name__ == "__main__":
    sys.exit(main())
