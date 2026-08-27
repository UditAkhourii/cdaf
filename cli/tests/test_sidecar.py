"""Core library tests: parse/serialize round-trip, freshness, malformed rejection.

Run from the cli/ directory: python -m unittest discover tests or pytest
"""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from cdaf import Sidecar, check_freshness, hash_file, load, parse, save, sidecar_path_for
from cdaf.sidecar import SidecarError, dumps, segment_lines

BODY = """## Summary
A synthetic test clip.

## Segments
[00:00.0-00:01.0] First half of the test pattern.
[00:01.0-00:02.0] Second half; no scene change.

## Transcript
(no speech)

## On-screen Text
(none)

## Tags
test pattern, synthetic
"""


class TestSidecarCore(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.video = self.tmp_path / "clip.mp4"
        self.video.write_bytes(b"\x00\x01\x02fake-video-bytes" * 100)
        self.sc = Sidecar(
            header={
                "video": self.video.name,
                "sha256": hash_file(self.video),
                "bytes": str(self.video.stat().st_size),
                "generator": "test",
                "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            body=BODY,
        )
        self.sidecar = sidecar_path_for(self.video)
        save(self.sc, self.sidecar)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_round_trip(self):
        sc = load(self.sidecar)
        self.assertEqual(parse(dumps(sc)).header, sc.header)
        self.assertEqual(parse(dumps(sc)).body.strip(), sc.body.strip())
        self.assertEqual(len(segment_lines(sc)), 2)

    def test_fresh(self):
        sc = load(self.sidecar)
        self.assertEqual(check_freshness(self.video, sc), "fresh")
        self.assertEqual(check_freshness(self.video, sc, fast=True), "fresh")

    def test_stale_on_size_change(self):
        self.video.write_bytes(self.video.read_bytes() + b"more")
        sc = load(self.sidecar)
        self.assertEqual(check_freshness(self.video, sc, fast=True), "stale")
        self.assertEqual(check_freshness(self.video, sc), "stale")

    def test_same_size_corruption_needs_full_hash(self):
        data = bytearray(self.video.read_bytes())
        data[10] ^= 0xFF
        self.video.write_bytes(bytes(data))
        sc = load(self.sidecar)
        self.assertEqual(check_freshness(self.video, sc, fast=True), "fresh")  # fast check is fooled
        self.assertEqual(check_freshness(self.video, sc), "stale")  # hash is not

    def test_crlf_tolerated(self):
        crlf = self.sidecar.read_text(encoding="utf-8").replace("\n", "\r\n")
        self.assertEqual(parse(crlf).video, "clip.mp4")

    def test_malformed_rejected(self):
        text = self.sidecar.read_text(encoding="utf-8")
        mutations = [
            lambda t: "not a cdaf file",
            lambda t: t.replace("CDAF/1.0", "CDAF/2.0"),
            lambda t: t.replace("sha256: ", "sha256: zz"),
            lambda t: t.replace("## Segments", "## Nope"),
            lambda t: "\n".join(l for l in t.split("\n") if not l.startswith("generator")),
        ]
        for mutate in mutations:
            with self.assertRaises(SidecarError):
                parse(mutate(text))


if __name__ == "__main__":
    unittest.main()

