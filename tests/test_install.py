import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from siftmemo.install import install
from siftmemo.journal import initialize


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = temp / "test workspace"
        self.root.mkdir()
        self.skill = self.root / ".agents/skills/siftmemo"
        self.bundle = self.skill / "scripts/siftmemo.pyz"
        self.guide = self.root / "AGENTS.md"
        self.package = temp / "siftmemo"
        template = self.package / "skills/siftmemo"
        (template / "agents").mkdir(parents=True)
        (template / "SKILL.md").write_bytes(b"skill\n")
        (template / "agents/openai.yaml").write_bytes(b"interface: {}\n")
        (template / "scripts").mkdir()
        (template / "scripts/siftmemo.pyz").write_bytes(b"old archive")
        (self.package / "private.json").write_bytes(b"private")
        (self.package / "__init__.py").touch()
        (self.package / "__main__.py").write_bytes(
            b"from .cli import main\nraise SystemExit(main())\n"
        )
        (self.package / "cli.py").write_bytes(
            b"import sys\nfrom .engine import run\ndef main():\n    run(sys.argv[1:])\n"
        )
        (self.package / "engine.py").write_bytes(b"def run(args):\n    print(*args)\n")
        self.enterContext(patch("siftmemo.install.resources.files", return_value=self.package))

    def test_standalone_runner_uses_only_package_code_and_templates(self):
        install(self.root)
        self.assertFalse(self.guide.exists())
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), b"skill\n")
        self.assertEqual((self.skill / "agents/openai.yaml").read_bytes(), b"interface: {}\n")
        with ZipFile(self.bundle) as archive:
            self.assertFalse(any(name.endswith((".pyz", ".json")) for name in archive.namelist()))
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                self.bundle.relative_to(self.root),
                "recall",
                "--task",
                "test",
            ],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.stdout.strip(), "recall --task test")

    def test_installed_runner_can_rebuild_itself_without_nesting(self):
        source = Path(__file__).resolve().parents[1] / "siftmemo/install.py"
        (self.package / "install.py").write_bytes(source.read_bytes())
        (self.package / "cli.py").write_bytes(
            b"from .install import install\nfrom pathlib import Path\ndef main(): install(Path.cwd())\n"
        )
        install(self.root)
        other = self.root.parent / "other"
        other.mkdir()
        subprocess.run([sys.executable, "-I", "-S", self.bundle], cwd=other, check=True)
        self.assertEqual(
            (other / self.bundle.relative_to(self.root)).read_bytes(), self.bundle.read_bytes()
        )

    def test_source_links_cannot_add_external_files_to_the_runner(self):
        private = self.package.parent / "private"
        private.write_bytes(b"private data")
        (self.package / "linked.py").symlink_to(private)
        with self.assertRaises(ValueError):
            install(self.root)
        self.assertFalse(self.bundle.exists())

    def test_enable_recall_preserves_user_files_and_is_idempotent(self):
        original = b"# Existing rules\r\nPreserve my text"
        self.guide.write_bytes(original)
        self.skill.mkdir(parents=True)
        unrelated = self.skill / "notes.txt"
        unrelated.write_bytes(b"notes")
        install(self.root)
        self.assertEqual(self.guide.read_bytes(), original)
        install(self.root, auto_recall=True)
        first = self.guide.read_bytes()
        self.assertTrue(first.startswith(original + b"\r\n"))
        for term in (
            "$siftmemo",
            "siftmemo.pyz recall --task",
            "密钥",
            "不采用",
            "outcome",
            "小红书",
            "X",
            "分享文案",
            "已授权浏览器",
            "翻译",
            "总结",
            "不记录",
        ):
            self.assertIn(term, first.decode())
        install(self.root, auto_recall=True)
        self.assertEqual(self.guide.read_bytes(), first)
        self.assertEqual(unrelated.read_bytes(), b"notes")

    def old_install(self, *, recall=True, private=True):
        if private:
            initialize(self.root)
        self.guide.write_bytes(b"# Keep these rules\r\n")
        install(self.root, auto_recall=recall)
        if recall:
            original = self.guide.read_bytes().splitlines(keepends=True)
            self.guide.write_bytes(
                b"".join(line for line in original if "小红书".encode() not in line) + b"\n# Tail\n"
            )
        (self.package / "skills/siftmemo/SKILL.md").write_bytes(b"updated skill\n")
        (self.package / "skills/siftmemo/agents/openai.yaml").write_bytes(b"interface:\n")
        return {
            p.relative_to(self.root): p.read_bytes()
            for p in (
                self.guide,
                self.bundle,
                self.skill / "SKILL.md",
                self.skill / "agents/openai.yaml",
            )
        }

    def test_upgrade_preserves_previous_assets_and_upgrades_only_standard_block(self):
        previous = self.old_install()
        with self.assertRaises(ValueError):
            install(self.root)
        self.assertEqual(self.guide.read_bytes(), previous[Path("AGENTS.md")])
        install(self.root, upgrade=True)
        private = self.root / ".siftmemo"
        (backup,) = private.glob("backup-*")
        for name, data in previous.items():
            self.assertEqual((backup / name).read_bytes(), data)
        self.assertNotEqual(self.bundle.read_bytes(), previous[self.bundle.relative_to(self.root)])
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), b"updated skill\n")
        self.assertEqual((self.skill / "agents/openai.yaml").read_bytes(), b"interface:\n")
        guide = self.guide.read_bytes()
        self.assertEqual(guide.count("小红书".encode()), 1)
        self.assertEqual(
            b"".join(
                line for line in guide.splitlines(keepends=True) if "小红书".encode() not in line
            ),
            previous[Path("AGENTS.md")],
        )
        install(self.root, upgrade=True)
        self.assertEqual(self.guide.read_bytes(), guide)
        self.assertEqual(list(private.glob("backup-*")), [backup])

    def test_upgrade_does_not_turn_manual_invocation_into_auto_recall(self):
        previous = self.old_install(recall=False)
        install(self.root, upgrade=True)
        self.assertEqual(self.guide.read_bytes(), previous[Path("AGENTS.md")])

    def test_customized_zipapp_is_not_overwritten(self):
        self.old_install()
        original = self.bundle.read_bytes()
        self.bundle.write_bytes(original + b"custom note")
        with self.assertRaises(ValueError):
            install(self.root, upgrade=True)
        self.assertEqual(self.bundle.read_bytes(), original + b"custom note")
        self.bundle.write_bytes(original)
        with ZipFile(self.bundle, "a") as archive:
            archive.writestr("siftmemo/local_extension.py", b"custom")
        changed = self.bundle.read_bytes()
        with self.assertRaises(ValueError):
            install(self.root, upgrade=True)
        self.assertEqual(self.bundle.read_bytes(), changed)

    def test_upgrade_requires_a_safe_backup_location_and_recognizable_install(self):
        previous = self.old_install(private=False)
        with self.assertRaises(ValueError):
            install(self.root, upgrade=True)
        initialize(self.root)
        for path in (
            self.guide,
            self.bundle,
            self.skill / "SKILL.md",
            self.skill / "agents/openai.yaml",
            self.root / ".siftmemo/.gitignore",
        ):
            with self.subTest(path):
                original = path.read_bytes()
                path.write_bytes(
                    original.replace(b"$siftmemo", b"custom") if path == self.guide else b"custom"
                )
                with self.assertRaises(ValueError):
                    install(self.root, upgrade=True)
                self.assertFalse(list((self.root / ".siftmemo").glob("backup-*")))
                path.write_bytes(original)
                for name, data in previous.items():
                    self.assertEqual((self.root / name).read_bytes(), data)

    def test_conflicts_are_checked_before_installing_other_files(self):
        self.bundle.parent.mkdir(parents=True)
        self.bundle.write_bytes(b"custom")
        with self.assertRaises(ValueError):
            install(self.root, auto_recall=True)
        self.assertEqual(self.bundle.read_bytes(), b"custom")
        self.assertFalse(self.guide.exists())
        self.assertFalse((self.skill / "SKILL.md").exists())

    def test_user_edited_instruction_is_not_replaced_or_duplicated(self):
        install(self.root, auto_recall=True)
        changed = self.guide.read_bytes().replace(b"$siftmemo", b"custom")
        self.guide.write_bytes(changed)
        with self.assertRaises(ValueError):
            install(self.root, auto_recall=True)
        self.assertEqual(self.guide.read_bytes(), changed)

    def test_linked_directories_and_files_are_refused(self):
        outside = self.root.parent / "elsewhere"
        outside.mkdir()
        alias = self.root.parent / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            install(alias, auto_recall=True)
        for link in (
            self.root / ".agents",
            self.skill,
            self.bundle.parent,
            self.bundle,
            self.guide,
        ):
            with self.subTest(link=link):
                link.parent.mkdir(parents=True, exist_ok=True)
                directory = link not in (self.guide, self.bundle)
                link.symlink_to(
                    outside if directory else outside / "missing", target_is_directory=directory
                )
                with self.assertRaises(ValueError):
                    install(self.root, auto_recall=True)
                link.unlink()
                self.assertEqual(list(outside.iterdir()), [])
                self.assertFalse((self.skill / "SKILL.md").exists())

    def test_linked_user_instructions_are_not_appended_to(self):
        outside = self.root.parent / "elsewhere"
        outside.write_bytes(b"user text")
        self.guide.hardlink_to(outside)
        with self.assertRaises(ValueError):
            install(self.root, auto_recall=True)
        self.assertEqual(outside.read_bytes(), b"user text")
