"""Offline regression gate for Stock Research AI. Run: python run_tests.py."""
import io
import json
import socket
import sys
import time
import traceback
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent

def offline(*args, **kwargs):
    raise OSError("Live network access is disabled during regression tests. Use fixtures.")

def test_files():
    # Keep the gate scoped to application code, not virtual environments.
    files = list(ROOT.glob("*.py"))
    if (ROOT / "tests").is_dir():
        files.extend((ROOT / "tests").rglob("*.py"))
    return sorted(set(files))

def main():
    started = time.monotonic()
    syntax_errors = []
    files = test_files()
    for file in files:
        try:
            compile(file.read_bytes(), str(file.relative_to(ROOT)), "exec")
        except (SyntaxError, OSError) as exc:
            syntax_errors.append({"file": str(file.relative_to(ROOT)), "error": str(exc)})
    report = {"python": sys.version.split()[0], "syntax_files": len(files),
              "syntax_errors": syntax_errors, "tests_run": 0, "passed": 0,
              "failures": [], "errors": [], "skipped": [], "expected_failures": [],
              "unexpected_successes": [], "passed_gate": False}
    output = io.StringIO()
    if not syntax_errors:
        try:
            # Tests cannot contact real feeds, paid APIs or brokerage services.
            with patch.object(socket.socket, "connect", offline), patch.object(socket.socket, "connect_ex", offline), patch("socket.getaddrinfo", offline):
                loader = unittest.TestLoader()
                suite = loader.discover(str(ROOT), pattern="test_*.py")
                test_dir = ROOT / "tests"
                if test_dir.is_dir() and not (test_dir / "__init__.py").exists():
                    suite.addTests(unittest.TestLoader().discover(str(test_dir), pattern="test_*.py", top_level_dir=str(test_dir)))
                runner = unittest.TextTestRunner(stream=output, verbosity=2)
                result = runner.run(suite)
            report.update(tests_run=result.testsRun,
                          passed=result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped)-len(result.expectedFailures)-len(result.unexpectedSuccesses),
                          failures=[{"test":str(t), "detail":d} for t,d in result.failures],
                          errors=[{"test":str(t), "detail":d} for t,d in result.errors],
                          skipped=[{"test":str(t), "reason":d} for t,d in result.skipped],
                          expected_failures=[str(t) for t,d in result.expectedFailures],
                          unexpected_successes=[str(t) for t in result.unexpectedSuccesses],
                          passed_gate=result.wasSuccessful() and result.testsRun>0 and not result.skipped and not result.expectedFailures)
        except Exception:
            report["errors"].append({"test":"test discovery or runner", "detail":traceback.format_exc()})
    report["elapsed_seconds"] = round(time.monotonic()-started, 3)
    print(output.getvalue(), end="")
    print(json.dumps(report, indent=2))
    return 0 if report["passed_gate"] else 1

if __name__ == "__main__":
    sys.exit(main())
