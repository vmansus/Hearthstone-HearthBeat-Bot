import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from src import cuda_runtime as cuda
from src.native_service import inference_server


class AccelerationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.dict(os.environ, EMBERARK_DATA_DIR=str(self.root), HB_LOCAL_AI_DEVICE="auto"))
        buf = io.BytesIO()
        with ZipFile(buf, "w") as archive:
            for name in cuda.REQUIRED:
                archive.writestr(name, b"library")
        self.body = buf.getvalue()
        self.enterContext(patch.multiple(cuda, SIZE=len(self.body), SHA256=hashlib.sha256(self.body).hexdigest()))
        self.enterContext(patch.object(cuda.shutil, "disk_usage", return_value=Mock(free=20*1024**3)))
        self.fetch = self.enterContext(patch.object(cuda, "urlopen"))
        self.report = Mock()

    def respond(self, start=0):
        result = io.BytesIO(self.body[start:])
        result.status = 206 if start else 200
        result.headers = {"Content-Range": f"bytes {start}-{cuda.SIZE-1}/{cuda.SIZE}"}
        self.fetch.return_value = result

    def test_resume_and_share_across_app_versions(self):
        self.respond(20)
        cuda.cache_root().mkdir()
        part = cuda.cache_root() / (cuda.NAME+".part")
        part.write_bytes(self.body[:20])
        first = cuda.prepare(self.report)
        self.assertEqual(self.fetch.call_args.args[0].get_header("Range"),"bytes=20-")
        self.assertFalse(part.exists())
        self.assertEqual(cuda.prepare(self.report), first)
        self.fetch.assert_called_once()
        with patch("src.native_service.Child") as child:
            child.return_value.expect.return_value = "1357"
            for version in ("one", "two"):
                folder = self.root / "packages" / version
                self.assertEqual(inference_server(folder, folder/"weights", "auto")[2],"cuda")
                self.assertIn(repr(str(first.resolve())),child.call_args.args[1][5])
                entry = child.call_args.args[1][5]
                self.assertIn("server.COALESCE_SEC=0.0; server.main()", entry)
                self.assertNotIn("--bf16", child.call_args.args[1])
            self.assertEqual(inference_server(folder, folder/"weights", "cpu")[2],"cpu")
            self.assertNotIn("-c",child.call_args.args[1])

    def test_invalid_hash_never_installed(self):
        self.respond()
        with patch.object(cuda, "SHA256", "0"*64), self.assertRaises(ValueError):
            cuda.prepare(self.report)
        self.assertIsNone(cuda.installed())
        self.assertFalse(list(cuda.cache_root().glob("*.part")))

    def test_resume_if_server_ignores_range(self):
        self.respond()
        cuda.cache_root().mkdir()
        (cuda.cache_root() / (cuda.NAME+".part")).write_bytes(b"broken")
        self.assertTrue(cuda.prepare(self.report).is_dir())

    def test_device_detection_and_cpu_override(self):
        with patch.object(cuda.subprocess, "check_output",return_value=b"NVIDIA GeForce RTX 3080, 610.88, 8.6") as check:
            self.assertIn("3080",cuda.gpu_name())
            with patch.dict(os.environ,HB_LOCAL_AI_DEVICE="cpu"):
                self.assertEqual(cuda.gpu_name(),"")
            check.assert_called_once()
            check.side_effect = FileNotFoundError()
            self.assertEqual(cuda.gpu_name(),"")

    def test_low_disk_avoids_download(self):
        with patch.object(cuda.shutil,"disk_usage",return_value=Mock(free=1)),self.assertRaises(OSError):
            cuda.prepare(self.report)
        self.fetch.assert_not_called()
