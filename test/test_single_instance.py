import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


_ROOT = Path(__file__).resolve().parents[1]
_WORKER = """
import sys
from black_adders.single_instance import open_instance

instance = open_instance(sys.argv[1])
if instance is None:
    print('duplicate', flush=True)
    raise SystemExit(0)
try:
    print('primary', flush=True)
    if sys.argv[2] == 'wait':
        for line in sys.stdin:
            if line.strip() == 'poll':
                print(instance.take_activation_request(), flush=True)
finally:
    instance.close()
"""


@unittest.skipUnless(sys.platform == "win32" or sys.platform.startswith("linux"), "desktop platform")
class SingleInstanceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state_directory = Path(directory.name) / "data"
        self.environment = {**os.environ, "XDG_RUNTIME_DIR": directory.name, "XDG_SESSION_ID": "test-session"}

    def command(self, mode, state_directory=None):
        return [sys.executable, "-B", "-c", _WORKER, str(state_directory or self.state_directory), mode]

    def start(self):
        process = subprocess.Popen(self.command("wait"), cwd=_ROOT, env=self.environment,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True)

        def finish():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)

        self.addCleanup(finish)
        return process

    def claim(self, *, environment=None, state_directory=None):
        result = subprocess.run(self.command("exit", state_directory), cwd=_ROOT,
                                env=environment or self.environment, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def poll(self, process):
        process.stdin.write("poll\n")
        process.stdin.flush()
        return process.stdout.readline().strip()

    def test_concurrent_launches_only_open_one_primary(self):
        first, second = self.start(), self.start()
        results = [process.stdout.readline().strip() for process in (first, second)]
        self.assertCountEqual(results, ["primary", "duplicate"])
        owner = (first, second)[results.index("primary")]
        self.assertEqual(self.poll(owner), "True")
        self.assertEqual(self.poll(owner), "False")

    def test_activation_coalesces_and_releases_after_unexpected_exit(self):
        owner = self.start()
        self.assertEqual(owner.stdout.readline().strip(), "primary")
        self.assertEqual(self.poll(owner), "False")
        self.assertEqual(self.claim(), "duplicate")
        self.assertEqual(self.claim(), "duplicate")
        self.assertEqual(self.poll(owner), "True")
        self.assertEqual(self.poll(owner), "False")
        owner.kill()
        owner.wait(timeout=5)
        self.assertEqual(self.claim(), "primary")

    def test_other_user_or_session_is_independent(self):
        owner = self.start()
        self.assertEqual(owner.stdout.readline().strip(), "primary")
        if sys.platform == "win32":
            self.assertEqual(self.claim(state_directory=self.state_directory / "other-user"), "primary")
        else:
            environment = {**self.environment, "XDG_SESSION_ID": "other-session"}
            self.assertEqual(self.claim(environment=environment), "primary")
        self.assertEqual(self.poll(owner), "False")
