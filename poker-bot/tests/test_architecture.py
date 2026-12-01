"""Package boundaries and entry points stay explicit during module extraction."""

import ast
import importlib
import importlib.util
import io
import runpy
import sys
import tokenize
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]


class TestArchitecture(unittest.TestCase):
    def test_package_exists(self):
        self.assertIsNotNone(importlib.util.find_spec("pokerbot"))

    def test_poker_logic_has_no_runtime_or_io_dependencies(self):
        folder = PROJECT / "pokerbot" / "poker"
        self.assertTrue(folder.is_dir())
        for path in folder.glob("*.py"):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    names = []
                for name in names:
                    self.assertFalse(
                        name.startswith(
                            ("pokerbot.adapters", "pokerbot.engine", "pokerbot.cli")
                        ),
                        (path, name),
                    )
                    self.assertNotIn(
                        name.split(".")[0],
                        ("subprocess", "os", "pathlib", "socket"),
                        (path, name),
                    )
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("open", "print", "input"), path)

    def test_legacy_entry_points_only_launch_the_package(self):
        for name in ("bot", "history", "stats", "label"):
            path = PROJECT / f"{name}.py"
            tree = ast.parse(path.read_text())
            self.assertLessEqual(len(path.read_text().splitlines()), 15, path)
            self.assertFalse(
                any(
                    isinstance(node, (ast.FunctionDef, ast.ClassDef))
                    for node in tree.body
                ),
                path,
            )

    def test_package_imports_are_acyclic_and_follow_layer_boundaries(self):
        modules = {}
        for path in (PROJECT / "pokerbot").rglob("*.py"):
            parts = list(path.relative_to(PROJECT).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            modules[".".join(parts)] = path
        graph = {}
        for name, path in modules.items():
            package = name if path.stem == "__init__" else name.rpartition(".")[0]
            dependencies = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    dependencies.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    base = node.module or ""
                    if node.level:
                        base = importlib.util.resolve_name(
                            "." * node.level + base, package
                        )
                    for alias in node.names:
                        candidate = base + "." + alias.name
                        dependencies.add(candidate if candidate in modules else base)
            graph[name] = dependencies & modules.keys()
            if name.startswith("pokerbot.poker."):
                allowed = ("pokerbot.poker.",)
            elif name.startswith("pokerbot.adapters."):
                allowed = ("pokerbot.adapters.", "pokerbot.poker.", "pokerbot.settings")
            elif name.startswith("pokerbot.engine."):
                allowed = (
                    "pokerbot.engine.",
                    "pokerbot.adapters.",
                    "pokerbot.poker.",
                    "pokerbot.settings",
                )
            else:
                continue
            for dependency in graph[name]:
                self.assertTrue(dependency.startswith(allowed), (name, dependency))

        visited = set()

        def visit(name, trail):
            self.assertNotIn(name, trail, " -> ".join(trail + [name]))
            if name in visited:
                return
            for dependency in graph.get(name, ()):
                visit(dependency, trail + [name])
            visited.add(name)

        for name in graph:
            visit(name, [])

    def test_strategy_modules_import_only_downwards(self):
        """strategy -> preflop/facing_bet -> limits, hand_eval (strategy split 2026-12-02)."""
        forbidden = {
            "preflop": {"strategy"},
            "facing_bet": {"strategy", "preflop"},
            "limits": {"strategy", "preflop", "facing_bet"},
            "hand_eval": {"strategy", "preflop", "facing_bet", "limits"},
        }
        for module, banned in forbidden.items():
            path = PROJECT / "pokerbot" / "poker" / f"{module}.py"
            imported = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom) and node.module == "pokerbot.poker":
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and (
                    node.module or ""
                ).startswith("pokerbot.poker."):
                    imported.add(node.module.rpartition(".")[2])
                elif isinstance(node, ast.Import):
                    imported.update(
                        alias.name.rpartition(".")[2]
                        for alias in node.names
                        if alias.name.startswith("pokerbot.poker.")
                    )
            with self.subTest(module=module):
                self.assertFalse(imported & banned, (module, sorted(imported & banned)))

    def test_code_has_no_comments(self):
        """No comments inside the code (user 2026-12-02): docstrings and docs/ explain instead."""
        skip = {".venv", ".git", ".claude", ".agents", "debug"}
        found = []
        for path in sorted(PROJECT.rglob("*.py")):
            if skip & set(path.relative_to(PROJECT).parts):
                continue
            source = path.read_text(encoding="utf-8")
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.COMMENT:
                    found.append(f"{path.relative_to(PROJECT)}:{token.start[0]}")
        for line_no, line in enumerate(
            (PROJECT / "ocr.swift").read_text(encoding="utf-8").splitlines(), 1
        ):
            if line.lstrip().startswith("//"):
                found.append(f"ocr.swift:{line_no}")
        self.assertEqual(found, [], f"{len(found)} comments, first: {found[:5]}")

    def test_external_processes_are_confined_to_android_adapter(self):
        for path in (PROJECT / "pokerbot").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "subprocess"
                ):
                    self.assertEqual(path, PROJECT / "pokerbot/adapters/android.py")

    def test_adapters_do_not_import_the_game_loop(self):
        for path in (PROJECT / "pokerbot/adapters").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    names = []
                for name in names:
                    self.assertFalse(
                        name.startswith(
                            ("pokerbot.engine", "pokerbot.main", "pokerbot.cli")
                        ),
                        (path, name),
                    )

    def test_data_paths_stay_in_the_original_project_directory(self):
        from pokerbot import settings
        from pokerbot.adapters import journal, storage
        from pokerbot.adapters.vision import cards, image, table

        expected = {
            "HERE": PROJECT,
            "TEMPLATES": PROJECT / "templates.json",
            "BADGE_TEMPLATES": PROJECT / "badge_templates.json",
            "OCR_BIN": PROJECT / "ocr",
            "SHOT_PNG": PROJECT / "debug/last.png",
            "LOG": PROJECT / "bot.log",
            "UNKNOWN": PROJECT / "debug/unknown.json",
            "PLAYERS_PATH": PROJECT / "players.json",
            "HANDS_PATH": PROJECT / "hands.csv",
            "HISTORY_PATH": PROJECT / "history.jsonl",
            "HISTORY_DRY_PATH": PROJECT / "debug/history-dry-run.jsonl",
        }
        for name, value in expected.items():
            self.assertEqual(Path(getattr(settings, name)), value)
        self.assertEqual(cards.TEMPLATES, settings.TEMPLATES)
        self.assertEqual(table.BADGE_TEMPLATES, settings.BADGE_TEMPLATES)
        self.assertEqual(image.SHOT_PNG, settings.SHOT_PNG)
        self.assertEqual(storage.PLAYERS_PATH, settings.PLAYERS_PATH)
        self.assertEqual(storage.HANDS, settings.HANDS_PATH)
        self.assertEqual(journal.PATH, settings.HISTORY_PATH)
        self.assertEqual(journal.DRY_PATH, settings.HISTORY_DRY_PATH)

    def test_imports_do_not_touch_files_or_launch_processes(self):
        with (
            mock.patch(
                "builtins.open", side_effect=AssertionError("Import opened a data file")
            ),
            mock.patch(
                "subprocess.run",
                side_effect=AssertionError("Import launched a process"),
            ),
            mock.patch(
                "subprocess.Popen",
                side_effect=AssertionError("Import started a process"),
            ),
        ):
            for path in (PROJECT / "pokerbot").rglob("*.py"):
                name = "architecture_import_probe_" + path.stem
                spec = importlib.util.spec_from_file_location(name, path)
                module = importlib.util.module_from_spec(spec)
                with mock.patch.dict(sys.modules, {name: module}):
                    spec.loader.exec_module(module)

    def test_launchers_forward_to_the_canonical_main(self):
        modules = {
            "bot": "pokerbot.main",
            "history": "pokerbot.cli.history",
            "stats": "pokerbot.cli.stats",
            "label": "pokerbot.cli.label",
        }
        for script, name in modules.items():
            module = importlib.import_module(name)
            with mock.patch.object(module, "main", return_value=0) as main:
                if script == "bot":
                    with self.assertRaises(SystemExit) as stopped:
                        runpy.run_path(
                            str(PROJECT / f"{script}.py"), run_name="__main__"
                        )
                    self.assertEqual(stopped.exception.code, 0)
                else:
                    runpy.run_path(str(PROJECT / f"{script}.py"), run_name="__main__")
            main.assert_called_once_with()

    def test_help_never_loads_runtime_files_or_contacts_the_phone(self):
        for script in ("bot", "history"):
            with (
                mock.patch.object(sys, "argv", [f"{script}.py", "--help"]),
                mock.patch(
                    "builtins.open",
                    side_effect=AssertionError("Help opened a data file"),
                ),
                mock.patch(
                    "subprocess.run",
                    side_effect=AssertionError("Help contacted the phone"),
                ),
                redirect_stdout(io.StringIO()) as output,
                self.assertRaises(SystemExit) as stopped,
            ):
                runpy.run_path(str(PROJECT / f"{script}.py"), run_name="__main__")
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn("--help", output.getvalue())

    def test_only_command_launchers_remain_at_project_root(self):
        self.assertEqual(
            {path.name for path in PROJECT.glob("*.py")},
            {"bot.py", "history.py", "stats.py", "label.py"},
        )

    def test_package_syntax_remains_compatible_with_python39(self):
        for path in (PROJECT / "pokerbot").rglob("*.py"):
            ast.parse(path.read_text(), filename=str(path), feature_version=9)


if __name__ == "__main__":
    unittest.main()
