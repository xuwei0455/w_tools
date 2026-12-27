"""Install or remove the Codex token usage hook."""

import argparse
import json
import os
from pathlib import Path
import shlex


USER_COMMAND = 'python3 "${CODEX_HOME:-$HOME/.codex}/w_tools/turn_tokens.py" --hook'
PROJECT_COMMAND = (
    'python3 "$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.codex/w_tools/turn_tokens.py" --hook'
)


def main():
    parser = argparse.ArgumentParser(description="Manage the Codex token usage hook.")
    parser.add_argument("project", nargs="?", type=Path,
                        help="project root (default: user-level Codex configuration)")
    parser.add_argument("--uninstall", action="store_true", help="remove the hook")
    args = parser.parse_args()
    if args.project is None:
        directory = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
        command = USER_COMMAND
    else:
        project = args.project.resolve()
        if not project.is_dir():
            parser.error("project directory does not exist")
        directory = project / ".codex"
        command = PROJECT_COMMAND

    config = directory / "hooks.json"
    script = directory / "w_tools" / "turn_tokens.py"
    source = Path(__file__).with_name("hooks") / "turn_tokens.py"
    previous_command = f"python3 {shlex.quote(str(script))} --hook"
    try:
        data = json.loads(config.read_text("utf-8")) if config.exists() else {}
        groups = data.setdefault("hooks", {}).setdefault("Stop", [])
        installed = False
        for group in groups[:]:
            handlers = group["hooks"]
            for handler in handlers[:]:
                if handler.get("command") in (command, previous_command):
                    installed = True
                    handlers.remove(handler)
                elif args.project is not None and "turn_tokens.py" in handler.get("command", ""):
                    parts = shlex.split(handler["command"])
                    if (len(parts) == 3 and parts[0] == "python3" and parts[2] == "--hook"
                            and (project / parts[1]).resolve() == project / ".tmp/turn_tokens.py"):
                        handlers.remove(handler)
            if not handlers:
                groups.remove(group)

        if args.uninstall:
            if not installed:
                print("w_tools is not installed in this configuration.")
                return
            if not groups:
                del data["hooks"]["Stop"]
        else:
            if script.exists() and not installed:
                parser.error(f"file already exists: {script}")
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_bytes(source.read_bytes())
            groups.append({"hooks": [{
                "type": "command",
                "command": command,
                "statusMessage": "Summarizing token usage for this turn",
                "timeout": 5,
            }]})

        try:
            config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        except OSError:
            if not args.uninstall and not installed:
                script.unlink(missing_ok=True)
            raise
        if args.uninstall:
            script.unlink(missing_ok=True)
            print("Removed the w_tools hook.")
        else:
            print("Installed w_tools. Use /hooks in Codex to review and trust the Stop hook.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
