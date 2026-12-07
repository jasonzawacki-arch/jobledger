"""The installable PWA manifest against the files build.mjs copies next to it.

Every image the manifest names (icons, screenshots, shortcut icons) must exist in the built
output, with the declared size and type; a missing file leaves the install card blank. The
scope-related fields must keep the app inside its own directory, and each shortcut URL must
land inside that scope.

The checks read the built output (`npm run build`), the same as tests/test_size_budget.py."""
import json, shutil, struct, tempfile, unittest, urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The two installable directories build.mjs fills with the manifest and its assets.
INSTALLABLE_DIRS = ["dist", "dist/app"]
MANIFEST = "manifest.webmanifest"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# A fixed base so relative URLs resolve the way a browser resolves them against the manifest.
BASE = "https://example.invalid/app/" + MANIFEST
MISSING_BUILD = "manifest test needs the built output; run `npm run build`"


def png_dimensions(data):
    """(width, height) from a PNG's IHDR chunk, or None when the bytes are not a PNG."""
    if data[:8] != PNG_SIGNATURE or len(data) < 24:
        return None
    return struct.unpack(">II", data[16:24])


def asset_refs(manifest):
    """Every (label, entry) for an image the manifest declares: icons, screenshots, shortcut icons."""
    refs = [(f"icons[{i}]", e) for i, e in enumerate(manifest.get("icons", []))]
    refs += [(f"screenshots[{i}]", e) for i, e in enumerate(manifest.get("screenshots", []))]
    for i, shortcut in enumerate(manifest.get("shortcuts", [])):
        refs += [(f"shortcuts[{i}].icons[{j}]", e) for j, e in enumerate(shortcut.get("icons", []))]
    return refs


def asset_problems(install_dir, manifest):
    """One message per declared image that is missing, is not the declared type, or is not the
    declared size. Messages name the file's full path so a failure points at what is missing."""
    problems = []
    for label, entry in asset_refs(manifest):
        src = entry.get("src", "")
        path = Path(install_dir) / src
        if not src or not path.is_file():
            problems.append(f"{label}: missing file {path} (declared src {src!r})")
            continue
        data = path.read_bytes()
        if entry.get("type") != "image/png" or png_dimensions(data) is None:
            problems.append(f"{label}: {path} is not a PNG as declared (type {entry.get('type')!r})")
            continue
        width, height = png_dimensions(data)
        if entry.get("sizes") != f"{width}x{height}":
            problems.append(f"{label}: {path} is {width}x{height} but declared sizes {entry.get('sizes')!r}")
    return problems


def scope_problems(manifest):
    """start_url, scope and id must be './', and every shortcut URL must sit inside the scope."""
    problems = []
    for field in ("start_url", "scope", "id"):
        if manifest.get(field) != "./":
            problems.append(f"{field} is {manifest.get(field)!r}, expected './'")
    scope = urllib.parse.urljoin(BASE, manifest.get("scope", "./"))
    for i, shortcut in enumerate(manifest.get("shortcuts", [])):
        url = urllib.parse.urljoin(BASE, shortcut.get("url", ""))
        if not url.startswith(scope):
            problems.append(f"shortcuts[{i}] url {shortcut.get('url')!r} resolves to {url}, outside scope {scope}")
    return problems


def read_manifest(install_dir):
    path = Path(install_dir) / MANIFEST
    if not path.is_file():
        raise FileNotFoundError(MISSING_BUILD + f" ({path} is missing)")
    return json.loads(path.read_text("utf-8"))


class BuiltManifestTest(unittest.TestCase):
    def setUp(self):
        for rel in INSTALLABLE_DIRS:
            if not (ROOT / rel / MANIFEST).is_file():
                self.fail(f"{MISSING_BUILD} ({rel}/{MANIFEST} is missing)")

    def test_declared_asset_lists_are_not_empty(self):
        for rel in INSTALLABLE_DIRS:
            manifest = read_manifest(ROOT / rel)
            for key in ("icons", "screenshots", "shortcuts"):
                self.assertTrue(manifest.get(key), f"{rel}/{MANIFEST} declares no {key}")

    def test_every_declared_image_exists_with_declared_size_and_type(self):
        for rel in INSTALLABLE_DIRS:
            with self.subTest(install_dir=rel):
                manifest = read_manifest(ROOT / rel)
                self.assertEqual([], asset_problems(ROOT / rel, manifest))

    def test_scope_fields_and_shortcut_urls_stay_in_scope(self):
        for rel in INSTALLABLE_DIRS:
            with self.subTest(install_dir=rel):
                self.assertEqual([], scope_problems(read_manifest(ROOT / rel)))


class MissingAssetFixtureTest(unittest.TestCase):
    """Runs the same checks on a copied install tree so a missing file is shown to fail, and
    the failure names the missing path. Uses a temp directory; the repo's dist is never changed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jl-manifest-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        src = ROOT / "src" / "pwa"
        docs = ROOT / "docs"
        for name in ("icon-192.png", "icon-512.png", "icon-maskable-512.png"):
            shutil.copyfile(src / name, self.tmp / name)
        (self.tmp / "screenshots").mkdir()
        shutil.copyfile(docs / "pulse-phone.png", self.tmp / "screenshots" / "pulse-phone.png")
        shutil.copyfile(docs / "board-light.png", self.tmp / "screenshots" / "board-light.png")
        shutil.copyfile(src / MANIFEST, self.tmp / MANIFEST)
        self.manifest = json.loads((self.tmp / MANIFEST).read_text("utf-8"))

    def test_intact_fixture_passes(self):
        self.assertEqual([], asset_problems(self.tmp, self.manifest))
        self.assertEqual([], scope_problems(self.manifest))

    def test_missing_screenshot_is_named_in_the_problem(self):
        (self.tmp / "screenshots" / "board-light.png").unlink()
        problems = asset_problems(self.tmp, self.manifest)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("screenshots[1]", problems[0])
        self.assertIn(str(self.tmp / "screenshots" / "board-light.png"), problems[0])

    def test_missing_shortcut_icon_is_named_in_the_problem(self):
        # Shortcut icons reuse icon-192.png; removing it fails both the icon and shortcut checks.
        (self.tmp / "icon-192.png").unlink()
        problems = asset_problems(self.tmp, self.manifest)
        self.assertTrue(any("icons[0]" in p and "icon-192.png" in p for p in problems), problems)
        self.assertTrue(any("shortcuts[0].icons[0]" in p and "icon-192.png" in p for p in problems), problems)

    def test_declared_size_that_does_not_match_the_file_fails(self):
        self.manifest["icons"][1]["sizes"] = "256x256"
        problems = asset_problems(self.tmp, self.manifest)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("icons[1]", problems[0])

    def test_scope_field_and_shortcut_outside_scope_fail(self):
        self.manifest["start_url"] = "/"
        self.manifest["shortcuts"][0]["url"] = "/elsewhere?add=1"
        problems = scope_problems(self.manifest)
        self.assertTrue(any("start_url" in p for p in problems), problems)
        self.assertTrue(any("shortcuts[0]" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
