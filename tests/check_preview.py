"""Run the preview compatibility suite, treating missing coverage as a failure."""

import unittest

import test_preview_browser
import test_preview_replay


if __name__ == "__main__":
    suite = unittest.TestSuite()
    for module in (test_preview_browser, test_preview_replay):
        checks = unittest.defaultTestLoader.loadTestsFromModule(module)
        if not checks.countTestCases():
            raise SystemExit(f"No checks found in {module.__name__}")
        suite.addTests(checks)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.skipped:
        raise SystemExit("Preview verification requires Playwright, Chrome and Playwright FFmpeg")
    raise SystemExit(0 if result.wasSuccessful() else 1)
