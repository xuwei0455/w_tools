"""Exercise the CLI, installed hook, and session log reader with isolated fixtures."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

import turn_tokens


ROOT = Path(__file__).resolve().parent


def event(kind, **payload):
    return json.dumps({"type": "event_msg", "payload": {"type": kind, **payload}}) + "\n"


def tokens(count, cached=0):
    usage = dict.fromkeys(turn_tokens.FIELDS, 0)
    usage.update(input_tokens=count, cached_input_tokens=cached, total_tokens=count)
    return event("token_count", info={"total_token_usage": usage, "last_token_usage": usage})


class ToolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name) / "project with spaces"
        self.project.mkdir()
        self.home = Path(directory.name) / "codex home"
        self.logs = self.home / "sessions/2026/01/01"
        self.logs.mkdir(parents=True)
        self.log = self.logs / "rollout-date-main.jsonl"
        self.log.write_text(event("task_started", turn_id="first") + tokens(10)
                            + event("task_complete", turn_id="first")
                            + event("task_started", turn_id="second") + tokens(20, 5))

    def run_tool(self, *args, payload=None, cwd=None):
        return self.run_command(sys.executable, *args, payload=payload, cwd=cwd)

    def run_command(self, *args, payload=None, cwd=None, no_color="", columns="24",
                    encoding="ascii", stdout=subprocess.PIPE):
        return subprocess.run(args, cwd=cwd or self.project,
                              env=dict(os.environ, CODEX_HOME=str(self.home),
                                       CODEX_THREAD_ID="main", PROJECT_CHAT="",
                                       NO_COLOR=no_color, COLUMNS=columns, PYTHONIOENCODING=encoding),
                              input=json.dumps(payload, ensure_ascii=False), encoding="utf-8",
                              stdout=stdout, stderr=subprocess.PIPE,
                              check=True)

    def test_latest_turn_and_explicit_turn(self):
        cli = ROOT / "turn_tokens.py"
        latest = self.run_tool(cli).stdout
        self.assertIn("Turn usage  20 tokens", latest)
        self.assertIn("(in progress)", latest)
        self.assertIn("25.0%", latest)
        self.assertIn("#" * 20, latest)
        self.assertNotIn("\x1b", latest)
        self.assertTrue(all(len(line) <= 24 for line in latest.splitlines()))
        first = self.run_tool(cli, "--session", "main", "--turn", "first").stdout
        self.assertEqual(first.splitlines()[0], "Turn usage  10 tokens")

    def test_cli_color_on_terminal_only(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        args = (sys.executable, ROOT / "turn_tokens.py")
        self.run_command(*args, stdout=slave, columns="80", encoding="utf-8")
        colored = os.read(master, 4096).decode().replace("\r\n", "\n")
        self.assertIn("\x1b[1;32m25.0%\x1b[0m", colored)
        self.assertIn("█" * 20, colored)
        plain = self.run_command(*args, columns="80", encoding="utf-8").stdout
        self.assertEqual(re.sub(r"\x1b\[[0-9;]+m", "", colored), plain)
        self.run_command(*args, stdout=slave, columns="80", encoding="utf-8", no_color="1")
        self.assertEqual(os.read(master, 4096).decode().replace("\r\n", "\n"), plain)

    def test_installed_hook_matches_completed_cli(self):
        self.run_tool(ROOT / "install.py")
        config = self.home / "hooks.json"
        handler = json.loads(config.read_text())["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(handler["statusMessage"], "Summarizing token usage for this turn")
        self.assertNotIn(str(self.home), handler["command"])
        self.assertFalse((self.project / ".codex/hooks.json").exists())
        args = ("sh", "-c", handler["command"])
        other = self.project.parent / "café"
        other.mkdir()
        payload = {"session_id": "main", "turn_id": "second", "cwd": str(other)}
        result = json.loads(self.run_command(*args, payload=payload, cwd=other, columns="80").stdout)
        self.assertIn("\x1b[1;36m20\x1b[0m", result["systemMessage"])
        self.assertIn("\x1b[36m" + "█" * 20, result["systemMessage"])
        plain = self.run_command(*args, payload=payload, cwd=other, no_color="1", columns="80")
        self.assertEqual(json.loads(plain.stdout)["systemMessage"],
                         re.sub(r"\x1b\[[0-9;]+m", "", result["systemMessage"]))
        with self.log.open("a") as log:
            log.write(event("task_complete", turn_id="second"))
        completed = self.run_command(sys.executable, ROOT / "turn_tokens.py",
                                     columns="80", encoding="utf-8").stdout.rstrip()
        self.assertEqual(json.loads(plain.stdout), {"systemMessage": completed})
        skipped = self.run_command(*args, payload={"stop_hook_active": True})
        self.assertEqual(json.loads(skipped.stdout), {})

    def test_install_update_uninstall_preserves_other_hooks(self):
        config = self.home / "hooks.json"
        original = {"hooks": {"Stop": [{"hooks": [{"command": "other"}]}]}}
        config.write_text(json.dumps(original))
        for _ in range(2):
            self.run_tool(ROOT / "install.py")
        self.assertEqual(len(json.loads(config.read_text())["hooks"]["Stop"]), 2)
        self.run_tool(ROOT / "install.py", "--uninstall")
        self.assertEqual(json.loads(config.read_text()), original)
        self.assertFalse((config.parent / "w_tools/turn_tokens.py").exists())

    def test_project_upgrade_and_uninstall_preserves_other_hooks(self):
        config = self.project / ".codex/hooks.json"
        script = config.parent / "w_tools/turn_tokens.py"
        script.parent.mkdir(parents=True)
        script.write_text("old script")
        previous = {"command": f"python3 {shlex.quote(str(script.resolve()))} --hook"}
        other = {"command": "other"}
        config.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [previous, other]}]}}))
        self.run_tool(ROOT / "install.py", self.project)
        groups = json.loads(config.read_text())["hooks"]["Stop"]
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["hooks"], [other])
        command = groups[1]["hooks"][0]["command"]
        self.assertNotIn(str(self.project), command)
        result = self.run_command("sh", "-c", command, payload={"session_id": "main"})
        self.assertIn("\x1b[1;36m20\x1b[0m", json.loads(result.stdout)["systemMessage"])
        self.run_tool(ROOT / "install.py", self.project, "--uninstall")
        self.assertEqual(json.loads(config.read_text())["hooks"]["Stop"], [{"hooks": [other]}])
        self.assertFalse(script.exists())
        self.assertFalse((self.home / "hooks.json").exists())

    def test_forked_logs_ignore_inherited_counts_and_merge_agents(self):
        for index in range(2):
            meta = {"type": "session_meta", "payload": {
                "id": str(index), "source": {"subagent": {}}, "agent_nickname": "Reviewer"}}
            child = self.logs / f"rollout-child-{index}.jsonl"
            child.write_text(json.dumps(meta) + "\n" + self.log.read_text()
                             + event("task_started", turn_id="child", root_turn_id="second")
                             + tokens(3) + event("turn_aborted", turn_id="child"))
        main, agents, running = turn_tokens.collect(self.log, at_stop=True)
        self.assertEqual(main["total_tokens"], 20)
        self.assertEqual(agents["Reviewer"]["total_tokens"], 6)
        self.assertFalse(running)

    def test_non_ascii_agent_on_ascii_stdout(self):
        meta = {"type": "session_meta", "payload": {
            "id": "child", "source": {"subagent": {}}, "agent_nickname": "Ren\u00e9"}}
        child = self.logs / "rollout-date-child.jsonl"
        child.write_text(json.dumps(meta) + "\n"
                         + event("task_started", turn_id="child", root_turn_id="second")
                         + tokens(5))
        cli = ROOT / "turn_tokens.py"
        plain = self.run_tool(cli).stdout
        self.assertIn("Ren?", plain)
        self.assertIn("20.0%", plain)
        hook = self.run_tool(cli, "--hook", payload={"session_id": "main"})
        self.assertIn("Ren\u00e9", json.loads(hook.stdout)["systemMessage"])

    def test_duplicate_counts_and_incomplete_tail(self):
        with self.log.open("a") as log:
            log.write(tokens(20, 5) + tokens(4) + '{"type":"token_count"')
        main, _, running = turn_tokens.collect(self.log)
        self.assertEqual(main["total_tokens"], 24)
        self.assertTrue(running)
        with self.assertRaisesRegex(ValueError, "running"):
            turn_tokens.collect(self.log, completed=True)

    def test_invalid_usage_and_missing_session(self):
        with self.log.open("a") as log:
            log.write(tokens(2, 3))
        with self.assertRaisesRegex(ValueError, "Invalid token counts"):
            turn_tokens.collect(self.log)
        result = self.run_tool(ROOT / "turn_tokens.py", "--hook", payload={"session_id": "missing"})
        self.assertIn("unavailable", json.loads(result.stdout)["systemMessage"])
