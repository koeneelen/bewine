import multiprocessing
import re
from pathlib import Path

from bewine.delta import _delta_write_lock, brussels_today


def _append_lines(kind_dir: str, tag: str) -> None:
    out = Path(kind_dir) / "out.txt"
    for i in range(200):
        with _delta_write_lock(Path(kind_dir)):
            with out.open("a", encoding="utf-8") as fh:
                fh.write(f"{tag}-")
                fh.flush()
                fh.write(f"{i}\n")


def test_lock_serializes_two_processes(tmp_path: Path) -> None:
    kind = tmp_path / "listings"
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_append_lines, args=(str(kind), t)) for t in ("a", "b")]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    lines = (kind / "out.txt").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400
    assert all(re.fullmatch(r"[ab]-\d+", ln) for ln in lines)


def test_brussels_today_format() -> None:
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", brussels_today())
