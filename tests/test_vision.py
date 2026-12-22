import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

READER = Path(__file__).resolve().parents[1] / "skills/parallel-mobile-testing/scripts/ReadMirror.swift"

# Render synthetic text locally. No recorded device screenshots are required.
FIXTURE = r"""
import AppKit
let image = NSImage(size: NSSize(width: 900, height: 800))
image.lockFocus()
NSColor.white.setFill()
NSRect(x: 0, y: 0, width: 900, height: 800).fill()
for (line, y) in [("Finish set 6 reps", 660), ("Finish set 16 reps", 460),
                  ("Finish set · 6 reps", 260), ("Finish set · 16 reps", 60)] {
    (line as NSString).draw(at: NSPoint(x: 30, y: y), withAttributes: [
        .font: NSFont.systemFont(ofSize: 66), .foregroundColor: NSColor.black
    ])
}
image.unlockFocus()
let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
FileHandle.standardOutput.write(bitmap.representation(using: .png, properties: [:])!)
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "requires macOS Vision and Swift")
class VisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.binary = Path(folder.name) / "read-mirror"
        subprocess.run(["swiftc", READER, "-o", cls.binary], timeout=180, check=True)
        cls.png = subprocess.run(["swift", "-"], input=FIXTURE.encode(), stdout=subprocess.PIPE,
                                 timeout=180, check=True).stdout

    def check(self, expected, status, region=(0, 0, 1, .25), image=None):
        run = subprocess.run([self.binary, *map(str, region), expected],
                             input=self.png if image is None else image,
                             capture_output=True, timeout=30)
        self.assertEqual(run.returncode, status)
        self.assertEqual(run.stdout, b"")
        self.assertNotIn(expected.encode(), run.stderr)

    def test_exact_line_and_crop(self):
        self.check(" FINISH   set 6 REPS ", 0)
        self.check("6 reps", 1)
        self.check("Finish set 16 reps", 1)
        self.check("Finish set 16 reps", 0, (0, .25, 1, .25))
        self.check("Finish set 6 reps", 1, (0, .25, 1, .25))

    def test_production_separator(self):
        six, sixteen = (0, .5, 1, .25), (0, .75, 1, .25)
        self.check("Finish set · 6 reps", 0, six)
        self.check("Finish set · 16 reps", 1, six)
        self.check("Finish set · 16 reps", 0, sixteen)
        self.check("Finish set · 6 reps", 1, sixteen)

    def test_invalid_input(self):
        for region in [(-.1, 0, .2, 1), (0, .7, 1, .4), (0, 0, 0, 1),
                       (0, 0, float("nan"), 1), (.111111, 0, .000001, 1)]:
            self.check("test", 2, region)
        self.check("  ", 2)
        self.check("test", 2, image=b"invalid")
