"""Looks at a rendered video the way a viewer does: from one frame to the next.

    python -m shorts.inspect <video> [<sheet.png>]     exit code 1 if it must not be shown

A single frame can be perfect in a broken video, so nothing here judges one. `faults` finds
- old pictures: a frame that shows an earlier moment again, though the picture has moved on;
- hitches: a frame that hardly moves, and the next one jumps to catch up. Without the jump it is
  the player who stopped turning for a moment.
`sheet` puts consecutive frames around the worst spot side by side in one big picture.
"""

from __future__ import annotations

import subprocess
import sys

W, H = 160, 90
BACK = 14  # an old picture came from up to this many frames earlier
MOVING = 1.0  # mean difference (0-255) from which a picture counts as moving
MAX_HITCHES_PER_S = 0.5


def frames(path: str) -> list[bytes]:
    """The video as small grey pictures."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return [raw[i : i + W * H] for i in range(0, len(raw), W * H)]


def difference(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def faults(pics: list) -> tuple[list[int], list[int]]:
    """(old pictures, hitches) as frame numbers."""
    step = [0.0] + [difference(a, b) for a, b in zip(pics, pics[1:], strict=False)]
    old, hitches = [], []
    for i in range(2, len(pics)):
        if step[i] > MOVING:
            nearest = min(difference(pics[i], pics[k]) for k in range(max(0, i - BACK), i - 1))
            if nearest < 0.4 * step[i]:
                old.append(i)
                continue
        around = sorted(step[max(1, i - 6) : i] + step[i + 1 : i + 7])
        usual = around[len(around) // 2]
        jump = step[i + 1] if i + 1 < len(pics) else 0
        if usual > MOVING and step[i] < 0.5 * usual and jump > 1.3 * usual:
            hitches.append(i)
    return old, hitches


def worst(marks: list[int], count: int, total: int) -> int:
    """Where to start a run of `count` frames that shows the most faults."""
    if not marks:
        return max(0, total // 2 - count // 2)
    start = max(marks, key=lambda m: sum(m - 2 <= x < m - 2 + count for x in marks)) - 2
    return max(0, min(start, total - count))


def sheet(path: str, start: int, out: str, columns: int = 6, rows: int = 4, width: int = 640) -> None:
    """Consecutive frames, left to right and top to bottom, in one picture."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", path, "-frames:v", "1", "-vf"]
        + [f"select=gte(n\\,{start}),scale={width}:-1,tile={columns}x{rows}:padding=6:color=white", out],
        check=True,
    )


def verdict(old: list[int], hitches: list[int], total: int, fps: float = 60.0) -> list[str]:
    out = []
    if old:
        out.append(f"{len(old)} of {total} frames show an earlier moment again (first at {old[0] / fps:.2f} s)")
    if len(hitches) > MAX_HITCHES_PER_S * total / fps:
        out.append(f"the motion hitches {len(hitches)} times in {total / fps:.0f} s")
    return out


def main() -> None:
    path = sys.argv[1]
    pics = frames(path)
    old, hitches = faults(pics)
    if len(sys.argv) > 2:
        sheet(path, worst(old or hitches, 24, len(pics)), sys.argv[2])
    wrong = verdict(old, hitches, len(pics))
    print("\n".join(f"{path}: {w}" for w in wrong) or f"{path}: {len(pics)} frames, all in order")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
