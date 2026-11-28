from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from black_adders import logitech_driver


class DriverDownloadTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "driver.exe"
        self.payload = b"verified installer fixture"
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(logitech_driver, "_SIZE", len(self.payload)))
        stack.enter_context(patch.object(logitech_driver, "_SHA256", sha256(self.payload).hexdigest()))

    def response(self, payload, url=None):
        response = BytesIO(payload)
        response.geturl = lambda: url or logitech_driver._URL
        return patch.object(logitech_driver, "urlopen", return_value=response)

    def test_download_requires_the_exact_vendor_payload(self):
        with self.response(self.payload) as request:
            logitech_driver._download(self.path)
        self.assertEqual(self.path.read_bytes(), self.payload)
        self.assertEqual(request.call_args.args[0].full_url, logitech_driver._URL)

    def test_changed_truncated_and_oversized_binaries_are_rejected(self):
        for payload in (bytes(len(self.payload)), self.payload[:-1], self.payload + b"extra"):
            with self.subTest(payload=payload), self.response(payload), self.assertRaises(OSError):
                logitech_driver._download(self.path)
            self.path.unlink(missing_ok=True)

    def test_a_redirect_to_a_different_download_is_rejected(self):
        with self.response(self.payload, "https://example.invalid/driver.exe"), self.assertRaises(OSError):
            logitech_driver._download(self.path)
