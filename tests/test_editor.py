"""The registry file, changed one entry at a time: comments stay, and a doubt changes nothing."""
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from accounts import editor, registry
from tests.helpers import WithHome

ROOT = Path(__file__).resolve().parent.parent
TEXT = """\
# my accounts
[connection."fal/a"]  # images
provider = "fal"

[project.blog]  # the blog
images = "fal/a"  # covers

# the shop, not started
[project.shop]
"""


class Text(unittest.TestCase):
    def test_a_connection_is_added_and_the_rest_stays(self) -> None:
        text = editor.with_connection(TEXT, "meta/blog", "meta", {"app_id": "123", "permissions": ["instagram_basic", "x"]})
        self.assertTrue(text.startswith(TEXT))
        self.assertTrue(text.endswith('\n\n[connection."meta/blog"]\nprovider = "meta"\napp_id = "123"\npermissions = ["instagram_basic", "x"]\n'))

    def test_special_characters_of_a_field(self) -> None:
        for value in ('quote " and \\ backslash', "é 日本 🎬", "a # b", "tab\there"):
            text = editor.with_connection(TEXT, "gmail/a", "gmail", {"address": value})
            self.assertEqual(registry.parse(text)[1]["connection"]["gmail/a"]["address"], value)

    def test_a_usage_goes_in_the_table_of_its_project(self) -> None:
        text = editor.with_usage(TEXT, "blog", "covers", "fal/a")
        self.assertEqual(text, TEXT.replace('# covers\n', '# covers\ncovers = "fal/a"\n'))
        text = editor.with_usage(TEXT, "shop", "images", "fal/a")
        self.assertEqual(text, TEXT + 'images = "fal/a"\n')

    def test_a_new_project_gets_its_table(self) -> None:
        self.assertEqual(editor.with_usage(TEXT, "podcast", "images", "fal/a"), TEXT + '\n[project.podcast]\nimages = "fal/a"\n')

    def test_a_project_name_is_not_taken_for_another(self) -> None:
        text = editor.with_usage(TEXT + "\n[project.blog-two]\n", "blog-two", "images", "fal/a")
        self.assertEqual(set(registry.parse(text)[0].projects["blog"]), {"images"})
        self.assertEqual(set(registry.parse(text)[0].projects["blog-two"]), {"images"})

    def test_a_layout_the_tool_does_not_know_is_left_alone(self) -> None:
        start = '[connection."fal/a"]\nprovider = "fal"\n[project]\n'
        with self.assertRaisesRegex(editor.CannotEdit, "by hand"):
            editor.with_usage(start + "blog = {}\n", "blog", "images", "fal/a")
        with self.assertRaisesRegex(editor.CannotEdit, "by hand"):
            editor.with_usage(start + "blog.images = \"fal/a\"\n", "blog", "covers", "fal/a")

    def test_what_breaks_a_rule_is_refused(self) -> None:
        for change in (lambda: editor.with_connection(TEXT, "fal/a", "fal", {}),  # already there
                       lambda: editor.with_connection(TEXT, "gmail/a", "gmail", {}),  # its address is required
                       lambda: editor.with_connection(TEXT, "gmail/a", "gmail", {"address": "abcd efgh ijkl mnop"}),
                       lambda: editor.with_usage(TEXT, "blog", "mail", "gmail/absent")):
            with self.assertRaises(registry.InvalidRegistry):
                change()


class File(WithHome):
    def mode(self, path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    def test_first_write_creates_a_private_folder_and_file(self) -> None:
        with editor.locked(self.registry_file) as path:
            editor.save(path, editor.with_connection(editor.read(path), "fal/a", "fal", {}))
        self.assertEqual((self.mode(self.registry_file.parent), self.mode(self.registry_file)), (0o700, 0o600))
        self.assertTrue(self.registry_file.read_text().startswith("# Registry of the command"))
        self.assertIn("fal/a", registry.load().connections)

    def test_the_version_before_is_kept(self) -> None:
        self.registry(TEXT)
        self.registry_file.chmod(0o644)
        with editor.locked(self.registry_file) as path:
            editor.save(path, "new\n")
        backup = self.registry_file.with_name("registry.toml.bak")
        self.assertEqual((backup.read_text(), self.registry_file.read_text()), (TEXT, "new\n"))
        self.assertEqual((self.mode(backup), self.mode(self.registry_file)), (0o600, 0o600))

    def test_a_failed_write_leaves_the_file_as_it_was(self) -> None:
        self.registry(TEXT)
        with mock.patch("os.replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            editor.save(self.registry_file, "new\n")
        self.assertEqual(self.registry_file.read_text(), TEXT)
        self.assertEqual([p.name for p in self.registry_file.parent.iterdir()], ["registry.toml"])

    def test_a_link_stays_a_link(self) -> None:
        real = self.home / "dotfiles.toml"
        real.write_text(TEXT)
        self.registry_file.parent.mkdir(parents=True)
        self.registry_file.symlink_to(real)
        with editor.locked(self.registry_file) as path:
            editor.save(path, "new\n")
        self.assertTrue(self.registry_file.is_symlink())
        self.assertEqual(real.read_text(), "new\n")

    def test_several_writes_at_the_same_time_all_arrive(self) -> None:
        self.registry(TEXT)
        running = [subprocess.Popen([sys.executable, str(ROOT / "bin" / "accounts"), "use", "podcast", f"usage-{n}", "fal/a"],
                                    stdout=subprocess.DEVNULL) for n in range(8)]
        self.assertEqual([p.wait(timeout=30) for p in running], [0] * 8)
        self.assertEqual(set(registry.load().projects["podcast"]), {f"usage-{n}" for n in range(8)})
