"""
ui.py — уютный визуальный слой: ASCII-рамки, вспомогательный рендер.
"""

BOX_WIDTH = 34


def box(title: str, lines: list[str]) -> str:
    top = "╭" + "─" * BOX_WIDTH + "╮"
    bottom = "╰" + "─" * BOX_WIDTH + "╯"
    header = f"│ <b>{title}</b>"
    body = "\n".join(lines)
    return f"{top}\n{header}\n│\n{body}\n{bottom}"


def progress_bar(current: float, total: float, length: int = 10) -> str:
    total = max(total, 1)
    filled = min(length, round(length * current / total))
    return "▓" * filled + "░" * (length - filled)
