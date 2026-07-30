"""Log session listing and bounded log reading."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class LogSession:
    rel: str
    path: Path
    modified: datetime
    size: int
    line_estimate: int


def list_log_sessions(logs_dir: Path | str = "logs", *, limit: int = 40) -> list[LogSession]:
    root = Path(logs_dir)
    root.mkdir(exist_ok=True)
    sessions: list[LogSession] = []
    for path in root.rglob("run.log"):
        try:
            stat = path.stat()
        except OSError:
            continue
        # Rough line estimate from size (avoids reading every file).
        estimate = max(1, int(stat.st_size / 80))
        sessions.append(
            LogSession(
                rel=str(path.relative_to(root)),
                path=path,
                modified=datetime.fromtimestamp(stat.st_mtime),
                size=stat.st_size,
                line_estimate=estimate,
            )
        )
    sessions.sort(key=lambda item: item.modified, reverse=True)
    return sessions[: max(1, limit)]


def read_log_tail(path: Path | str, *, max_bytes: int = 256_000, max_lines: int = 2_500) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return "Файл не найден"
    size = file_path.stat().st_size
    with file_path.open("rb") as handle:
        if size > max_bytes:
            handle.seek(size - max_bytes)
            raw = handle.read()
            text = raw.decode("utf-8", errors="replace")
            # Drop partial first line after seek.
            newline = text.find("\n")
            if newline != -1:
                text = text[newline + 1 :]
            header = f"… показан хвост файла ({max_bytes // 1024} КБ из {size / 1024:.1f} КБ) …\n\n"
            text = header + text
        else:
            text = handle.read().decode("utf-8", errors="replace")
    lines = text.splitlines(True)
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines
        lines = [f"… пропущено {omitted} строк …\n"] + lines[-max_lines:]
    return "".join(lines)
