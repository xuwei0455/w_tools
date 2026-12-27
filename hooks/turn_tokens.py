"""Group Codex token usage by root turn for the main agent and its subagents."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sys
from unicodedata import category, east_asian_width

FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
          "output_tokens", "reasoning_output_tokens", "total_tokens")


def session_path(thread_id):
    if not thread_id or not thread_id.replace("-", "").isalnum():
        raise ValueError("A valid session ID is required")
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    paths = list((home / "sessions").rglob(f"rollout-*-{thread_id}.jsonl"))
    if len(paths) != 1:
        raise ValueError("Expected exactly one session log")
    return paths[0]


def records(path):
    with path.open("rb") as log:
        for line in log:
            if not line.endswith(b"\n"):
                break
            if any(key in line for key in (b"session_meta", b"task_started", b"task_complete",
                                            b"turn_aborted", b"token_count")):
                record = json.loads(line)
                if record["type"] in ("session_meta", "event_msg"):
                    yield record["payload"]


def agent_name(meta):
    source = meta.get("source")
    if not isinstance(source, dict):
        return None
    agent = source.get("subagent", {})
    if not isinstance(agent, dict):
        return str(agent)
    spawn = agent.get("thread_spawn", {})
    return (meta.get("agent_nickname") or spawn.get("agent_nickname")
            or spawn.get("agent_path", "").split("/")[-1] or agent.get("other")
            or meta.get("agent_role") or "Subagent")


def read_usage(path, target, *, subagent_only=False):
    name = None
    active = None
    previous = None
    values = Counter()
    for event in records(path):
        kind = event.get("type")
        if "source" in event and "id" in event and name is None:
            name = agent_name(event)
        elif kind == "task_started":
            turn = event["turn_id"]
            current = event.get("root_turn_id") or turn
            # Forks can contain a copy of the original root turn.
            inherited = subagent_only and turn == target
            active = turn if current == target and not inherited else None
        elif kind in ("task_complete", "turn_aborted") and event.get("turn_id") == active:
            active = None
        elif kind == "token_count" and event.get("info"):
            info = event["info"]
            total = info["total_token_usage"]
            if active and total != previous:
                # Cumulative totals can reset on resume, so sum usage per call.
                last = info.get("last_token_usage")
                if last is None:
                    last = {field: total[field] - (previous or {}).get(field, 0)
                            for field in FIELDS}
                if any(last[field] < 0 for field in FIELDS) or (
                        last["cached_input_tokens"] > last["input_tokens"]):
                    raise ValueError("Invalid token counts in the session log")
                values.update({field: last[field] for field in FIELDS})
            previous = total
    return name, values, bool(active)


def collect(path, turn_id=None, *, completed=False, at_stop=False):
    if not turn_id:
        for event in records(path):
            if event.get("type") == "task_started":
                turn_id = event.get("root_turn_id") or event["turn_id"]
    if not turn_id:
        raise ValueError("Token counts for this turn have not been recorded yet")
    _, main, running = read_usage(path, turn_id)
    # At Stop, the main agent has replied. Subagents may still be running.
    if at_stop:
        running = False
    if not main:
        raise ValueError("Token counts for this turn have not been recorded yet")
    agents = {}
    # All levels share the root turn ID, including reused subagents and automatic reviews.
    for other in path.parents[3].rglob("rollout-*.jsonl"):
        if other == path:
            continue
        with other.open("rb") as log:
            if not any(turn_id.encode() in line for line in log):
                continue
        name, values, active = read_usage(other, turn_id, subagent_only=True)
        if name:
            running |= active
            if values:
                agents.setdefault(name, Counter()).update(values)
    if completed and running:
        raise ValueError("Some agents are still running")
    return main, agents, running


def format_tokens(count):
    unit = "token" if count == 1 else "tokens"
    return f"{count:,} {unit}"


def cell_width(char):
    if category(char) in ("Mn", "Me"):
        return 0
    return 2 if east_asian_width(char) in ("W", "F") else 1


def name_cell(name, encoding, columns):
    # Measure printable text before applying ANSI styles or adding padding.
    label = "".join(char if char.isprintable() else "?" for char in name)
    label = label.encode(encoding, "replace").decode(encoding)
    width = sum(map(cell_width, label))
    if not columns or width <= columns:
        return label, width
    suffix = "..." if columns >= 3 else "."
    width = len(suffix)
    for index, char in enumerate(label):
        size = cell_width(char)
        if width + size > columns:
            return label[:index] + suffix, width
        width += size


def summary(total, running, style, columns):
    inputs = total["input_tokens"]
    cached = total["cached_input_tokens"]
    hit_rate = cached / inputs if inputs else 0
    amount, unit = format_tokens(total["total_tokens"]).split()
    left = [
        ("Turn usage", amount, " " + unit),
        ("Input", f"{inputs:,}", ""),
        ("Output", f"{total['output_tokens']:,}", ""),
    ]
    if total["cache_write_input_tokens"]:
        left.append(("Cache writes", f"{total['cache_write_input_tokens']:,}", ""))
    right = [
        ("Cache hit", f"{hit_rate:.1%}", ""),
        ("Uncached", f"{inputs - cached:,}", ""),
        ("Reasoning", f"{total['reasoning_output_tokens']:,}", ""),
    ]

    def align(metrics, code):
        label_width = max(len(label) for label, _, _ in metrics)
        value_width = max(len(value) for _, value, _ in metrics)
        cells = []
        for index, (label, value, suffix) in enumerate(metrics):
            padding = " " * (value_width - len(value))
            number = style(value, code) if index == 0 else value
            text = f"{label:<{label_width}}  {padding}{number}{suffix}"
            cells.append((text, label_width + 2 + value_width + len(suffix)))
        return cells

    first = align(left, "1;36")
    second = align(right, "1;32")
    if running:
        text, width = first[0]
        status = " (in progress)"
        if columns and width + len(status) > columns:
            first.insert(1, (status.strip(), len(status) - 1))
        else:
            first[0] = (text + status, width + len(status))

    left_width = max(width for _, width in first)
    right_width = max(width for _, width in second)
    if columns and left_width + 2 + right_width > columns:
        return [text for text, _ in first + second]
    lines = []
    for (text, width), (extra, _) in zip(first, second):
        lines.append(text + " " * (left_width - width + 2) + extra)
    lines.extend(text for text, _ in first[len(second):])
    return lines


def agent_table(rows, tokens, style, columns, encoding):
    try:
        "█▍·".encode(encoding)
        fill, small, empty = "█", "▍", "·"
    except UnicodeEncodeError:
        fill, small, empty = "#", "#", "."

    bar_width = min(columns, 20) if columns else 20
    header = "Agent"
    cells = [(header, len(header), "Total", "Share", "Distribution")]
    for name, values in rows:
        label, width = name_cell(name, encoding, columns)
        count = values["total_tokens"]
        share = count / tokens if tokens else 0
        bar = fill * round(share * bar_width)
        if count and not bar:
            bar = small
        cells.append((label, width, f"{count:,}", f"{share:.1%}", bar))

    name_width = max(cell[1] for cell in cells)
    total_width = max(len(cell[2]) for cell in cells)
    share_width = max(len(cell[3]) for cell in cells)
    row_width = name_width + 2 + total_width + 2 + share_width
    codes = {0: "2", 1: "1;36"}
    lines = []
    for index, (label, width, count, percent, bar) in enumerate(cells):
        code = codes.get(index)
        label = style(label, code)
        numbers = (" " * (total_width - len(count)) + style(count, code)
                   + " " * (share_width - len(percent) + 2) + style(percent, code))
        if index == 0:
            chart = style(bar, "2")
        else:
            chart = style(bar, "36" if index == 1 else "34")
            chart += style(empty * (bar_width - len(bar)), "2")

        if columns and row_width > columns:
            lines.extend([label, numbers])
        else:
            lines.append(label + " " * (name_width - width + 2) + numbers)
        if columns and row_width + 2 + bar_width > columns:
            lines.append(chart)
        else:
            lines[-1] += "  " + chart
    return lines


def report(main, agents, running, *, color=True, columns=0, encoding="utf-8"):
    def style(text, code):
        return f"\033[{code}m{text}\033[0m" if color and code and text else text

    ranked = sorted(agents.items(), key=lambda item: (-item[1]["total_tokens"], item[0]))
    rows = [("Main agent", main), *ranked[:3]]
    if len(ranked) > 3:
        rows.append(("Other", sum((values for _, values in ranked[3:]), Counter())))
    total = sum((values for _, values in rows), Counter())
    lines = summary(total, running, style, columns)
    lines.append("")
    lines.extend(agent_table(rows, total["total_tokens"], style, columns, encoding))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Show Codex token usage for a root turn.")
    parser.add_argument("--hook", action="store_true",
                        help="Read a Stop event from stdin and return a JSON hook response.")
    parser.add_argument("--session", help="Session ID (defaults to the event or CODEX_THREAD_ID).")
    parser.add_argument("--turn", help="Root turn ID (defaults to the event or the latest turn).")
    args = parser.parse_args()
    event = {}
    try:
        event = json.load(sys.stdin.buffer) if args.hook else {}
        if args.hook and (event.get("stop_hook_active") or os.getenv("PROJECT_CHAT")):
            print("{}")
            return
        thread = args.session or event.get("session_id") or os.getenv("CODEX_THREAD_ID")
        path = session_path(thread)
        color = not os.getenv("NO_COLOR") and (args.hook or sys.stdout.isatty())
        columns = shutil.get_terminal_size(fallback=(0, 0)).columns
        encoding = "utf-8" if args.hook else sys.stdout.encoding or "utf-8"
        message = report(*collect(path, args.turn or event.get("turn_id"), at_stop=args.hook),
                         color=color, columns=columns, encoding=encoding)
    except (OSError, ValueError, KeyError, TypeError) as error:
        message = f"Token usage for this turn is unavailable ({error})"
    if not args.hook:
        try:
            print(message)
        except UnicodeEncodeError:
            encoding = sys.stdout.encoding
            print(message.encode(encoding, errors="backslashreplace").decode(encoding))
        return
    # The client displays systemMessage. A block response would trigger another model turn.
    print(json.dumps({"systemMessage": message}))


if __name__ == "__main__":
    main()
