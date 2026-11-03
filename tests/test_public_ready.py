"""Guards for keeping the repo safe to publish: no personal data in tracked files."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS = {
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@(?!example\.com|[A-Za-z0-9.-]+\.example\b|users\.noreply\.github\.com|anthropic\.com)[A-Za-z0-9.-]+\.[a-z]{2,}"),
    "home-folder path": re.compile(r"/Users/[A-Za-z]|/home/(?!user\b)[a-z]"),
    "real-looking US SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "private key / token": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}"),
}
# Fixtures may contain the fake "Jane Doe" and X00000001 style values only.
ALLOWED = {"scripts/export-public.sh", "tests/test_public_ready.py"}


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True).stdout
    return [f for f in out.split("\0") if f]


class PublicReadyTests(unittest.TestCase):
    def test_no_personal_patterns_in_tracked_files(self):
        hits = []
        for name in tracked():
            if name in ALLOWED or name.startswith("docs/demo/") or name.endswith(".png"):
                continue
            try:
                text = (ROOT / name).read_text(errors="ignore")
            except OSError:
                continue
            for label, rx in PATTERNS.items():
                m = rx.search(text)
                if m:
                    hits.append(f"{name}: {label}: {m.group(0)[:40]}")
        self.assertEqual(hits, [])

    def test_private_folders_are_never_tracked(self):
        bad = [f for f in tracked() if f.startswith(("data/", "private/", "demo-data/")) or f.endswith((".db", ".sqlite", ".env"))]
        self.assertEqual(bad, [])

    def test_gitignore_covers_private_data(self):
        text = (ROOT / ".gitignore").read_text()
        for line in ("data/", "private/", "*.db", ".env"):
            self.assertIn(line, text)


if __name__ == "__main__":
    unittest.main()
