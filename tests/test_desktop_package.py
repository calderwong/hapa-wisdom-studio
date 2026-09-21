from __future__ import annotations

import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import warnings
import zipfile
from pathlib import Path

from hapa_wisdom_studio.desktop_package import (
    BUNDLE_MANIFEST,
    DesktopPackageError,
    RELEASE_EVIDENCE_FILES,
    build_release_bundle,
    verify_release_bundle,
)
from hapa_wisdom_studio.m6_status import m6_status_document
from hapa_wisdom_studio.public_docs import PUBLIC_DOCUMENTS, list_public_docs, read_public_doc


ROOT = Path(__file__).resolve().parents[1]
SECRET = "desktop-package-secret-that-must-not-leak-0123456789"
ENV_SECRET = "inherited-environment-secret-must-be-ignored-0123456789"


class DesktopReleasePackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.output = Path(cls.temp.name) / "dist"
        cls.build = build_release_bundle(
            cls.output,
            source_root=ROOT,
            version="0.1.0-test",
            created_at="2026-07-13T00:00:00Z",
        )
        cls.artifact = Path(cls.build["artifact"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def test_single_artifact_contains_verified_web_code_schemas_and_no_private_state(self) -> None:
        with self.assertRaises(DesktopPackageError) as caught:
            verify_release_bundle(self.artifact)
        self.assertEqual("bundle_signature_untrusted", caught.exception.code)

        bundle = verify_release_bundle(self.artifact, allow_unsigned_local=True)
        manifest = bundle.manifest
        names = {item["path"] for item in manifest["files"]}
        expected_web = {
            f"payload/app/web/{path.relative_to(ROOT / 'web').as_posix()}"
            for path in (ROOT / "web").rglob("*")
            if path.is_file()
        }
        self.assertEqual(expected_web, set(manifest["webBundle"]["files"]))
        self.assertTrue(expected_web.issubset(names))
        self.assertIn("payload/app/hapa_wisdom_studio/desktop_lifecycle.py", names)
        self.assertIn("payload/app/hapa_wisdom_studio/rewrite_review.py", names)
        self.assertIn("payload/app/hapa_wisdom_studio/partial_merge_acceptance.py", names)
        self.assertIn("payload/schemas/desktop-release-bundle.schema.json", names)
        self.assertIn("payload/schemas/rewrite-review-aggregate.schema.json", names)
        for schema_name in (
            "partial-merge-acceptance-request.schema.json",
            "partial-merge-materialization.schema.json",
            "partial-merge-acceptance.schema.json",
            "partial-merge-acceptance-aggregate.schema.json",
            "partial-merge-acceptance-replay.schema.json",
            "partial-merge-acceptance-recovery.schema.json",
            "partial-merge-derived-sentinel-command.schema.json",
            "partial-merge-derived-sentinel-revision.schema.json",
            "partial-merge-derived-sentinel-template.schema.json",
            "partial-merge-derived-sentinel-replay.schema.json",
            "partial-merge-acceptance-v2.schema.json",
            "partial-merge-acceptance-aggregate-v2.schema.json",
            "partial-merge-acceptance-replay-v2.schema.json",
            "partial-merge-acceptance-recovery-v2.schema.json",
            "partial-merge-acceptance-orphan-disposition-request.schema.json",
            "partial-merge-acceptance-orphan-disposition.schema.json",
            "partial-merge-acceptance-orphan-scan.schema.json",
        ):
            self.assertIn(f"payload/schemas/{schema_name}", names)
        self.assertIn("payload/app/web/mode-studio.js", names)
        self.assertIn("payload/app/web/mode-studio.css", names)
        self.assertIn("runtime/service_runner.py", names)
        self.assertIn("runtime/control_runner.py", names)
        self.assertIn("control/Hapa Wisdom Studio.command", names)
        for relative_path in RELEASE_EVIDENCE_FILES:
            self.assertIn(f"payload/app/{relative_path}", names)
        for document in PUBLIC_DOCUMENTS:
            packaged_path = (
                "payload/README.md"
                if document.source_path == "README.md"
                else f"payload/app/{document.source_path}"
            )
            self.assertIn(packaged_path, names)
        self.assertTrue(manifest["webBundle"]["allLocalReferencesPresent"])
        self.assertEqual("node-check-passed", manifest["webBundle"]["javascriptSyntax"])
        self.assertEqual("unsigned-local", manifest["signature"]["state"])
        self.assertFalse(manifest["signature"]["codeSigned"])
        self.assertFalse(manifest["signature"]["notarized"])
        self.assertFalse(manifest["storageBoundary"]["databaseIncluded"])
        self.assertFalse(manifest["storageBoundary"]["tokenIncluded"])
        self.assertFalse(manifest["storageBoundary"]["manuscriptsIncluded"])
        lowered = "\n".join(names).lower()
        self.assertNotIn("tests/", lowered)
        self.assertNotIn("boba-tea-strum-set", lowered)
        self.assertNotIn("node.token", lowered)
        self.assertNotIn(".sqlite", lowered)

    def test_extracted_release_preserves_m6_evidence_verification(self) -> None:
        bundle = verify_release_bundle(self.artifact, allow_unsigned_local=True)
        with tempfile.TemporaryDirectory() as directory:
            release = bundle.extract_release(Path(directory) / bundle.release_id)
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(release / "app")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json; "
                        "from hapa_wisdom_studio.m6_status import m6_status_document; "
                        "print(json.dumps(m6_status_document()))"
                    ),
                ],
                cwd=release,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            deployed = json.loads(completed.stdout)
        source = m6_status_document()
        self.assertTrue(deployed["summary"]["allEvidenceDigestsMatch"])
        self.assertEqual(source["projectionDigest"], deployed["projectionDigest"])

    def test_extracted_release_reads_the_same_public_doc_allowlist(self) -> None:
        bundle = verify_release_bundle(self.artifact, allow_unsigned_local=True)
        with tempfile.TemporaryDirectory() as directory:
            release = bundle.extract_release(Path(directory) / bundle.release_id)
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(release / "app")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json; "
                        "from hapa_wisdom_studio.public_docs import list_public_docs, read_public_doc; "
                        "index = list_public_docs(); "
                        "print(json.dumps({'ids': [item['documentId'] for item in index['documents']], "
                        "'default': read_public_doc(index['defaultDocumentId'])['sha256']}))"
                    ),
                ],
                cwd=release,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            deployed = json.loads(completed.stdout)
        source_index = list_public_docs()
        self.assertEqual(
            [item["documentId"] for item in source_index["documents"]],
            deployed["ids"],
        )
        self.assertEqual(
            read_public_doc(source_index["defaultDocumentId"])["sha256"],
            deployed["default"],
        )

    def test_build_is_reproducible_for_fixed_inputs_and_timestamp(self) -> None:
        first_digest = self.build["artifactDigest"]
        rebuilt = build_release_bundle(
            self.output,
            source_root=ROOT,
            version="0.1.0-test",
            created_at="2026-07-13T00:00:00Z",
        )
        self.assertEqual(first_digest, rebuilt["artifactDigest"])
        self.assertEqual(self.build["manifest"]["releaseId"], rebuilt["manifest"]["releaseId"])

    def test_tamper_duplicate_and_path_traversal_fail_closed(self) -> None:
        tampered = self.output / "tampered.hwsbundle"
        with zipfile.ZipFile(self.artifact, "r") as source, zipfile.ZipFile(
            tampered, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            for info in source.infolist():
                content = source.read(info.filename)
                if info.filename == "payload/app/web/index.html":
                    content += b"\n<!-- tampered -->\n"
                target.writestr(info, content)
        with self.assertRaises(DesktopPackageError) as caught:
            verify_release_bundle(tampered, allow_unsigned_local=True)
        self.assertEqual("bundle_digest_mismatch", caught.exception.code)

        duplicate = self.output / "duplicate.hwsbundle"
        shutil.copyfile(self.artifact, duplicate)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(duplicate, "a") as archive:
                archive.writestr("payload/app/web/index.html", b"duplicate")
        with self.assertRaises(DesktopPackageError) as caught:
            verify_release_bundle(duplicate, allow_unsigned_local=True)
        self.assertEqual("bundle_duplicate_path", caught.exception.code)

        traversal = self.output / "traversal.hwsbundle"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../escape", b"no")
        with self.assertRaises(DesktopPackageError) as caught:
            verify_release_bundle(traversal, allow_unsigned_local=True)
        self.assertEqual("bundle_path_invalid", caught.exception.code)

        non_file = self.output / "non-file.hwsbundle"
        with zipfile.ZipFile(self.artifact, "r") as source, zipfile.ZipFile(
            non_file, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            for source_info in source.infolist():
                content = source.read(source_info.filename)
                info = zipfile.ZipInfo(source_info.filename, date_time=source_info.date_time)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = source_info.external_attr
                if source_info.filename == "payload/app/web/index.html":
                    info.external_attr = (stat.S_IFCHR | 0o600) << 16
                target.writestr(info, content)
        with self.assertRaises(DesktopPackageError) as caught:
            verify_release_bundle(non_file, allow_unsigned_local=True)
        self.assertEqual("bundle_entry_invalid", caught.exception.code)

    def test_extracted_service_runner_serves_the_bundled_web_without_secret_exposure(self) -> None:
        bundle = verify_release_bundle(self.artifact, allow_unsigned_local=True)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release = bundle.extract_release(root / bundle.release_id)
            current = root / "current"
            current.symlink_to(release)
            data = root / "data"
            logs = root / "logs"
            backups = data / "backups"
            data.mkdir()
            logs.mkdir()
            token = data / "node.token"
            token.write_text(SECRET + "\n", encoding="utf-8")
            os.chmod(token, 0o600)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            config = {
                "schemaVersion": "hapa.wisdom-studio.desktop-service-config.v1",
                "label": "ai.hapa.wisdom-studio",
                "host": "127.0.0.1",
                "port": port,
                "dataPath": str(data),
                "databasePath": str(data / "wisdom-studio.sqlite3"),
                "backupPath": str(backups),
                "tokenFile": str(token),
                "currentReleasePath": str(current),
                "releaseId": bundle.release_id,
                "pythonExecutable": sys.executable,
                "storyboardTimeoutSeconds": 300,
                "logPath": str(logs),
                "createdAt": "2026-07-13T00:00:00Z",
                "updatedAt": "2026-07-13T00:00:00Z",
            }
            config_path = root / "service.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            os.chmod(config_path, 0o600)
            runner = root / "service_runner.py"
            runner.write_bytes(bundle.read("runtime/service_runner.py"))
            os.chmod(runner, 0o700)
            arguments = [sys.executable, str(runner), "--config", str(config_path)]
            self.assertNotIn(SECRET, " ".join(arguments))
            environment = dict(os.environ)
            environment["HAPA_WISDOM_STUDIO_TOKEN"] = ENV_SECRET
            process = subprocess.Popen(
                arguments,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=environment,
            )
            output = ""
            errors = ""
            try:
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/health", timeout=0.25
                        ) as response:
                            health = json.load(response)
                        break
                    except Exception:
                        time.sleep(0.05)
                else:
                    self.fail("installed service runner did not become healthy")
                self.assertEqual("hapa-wisdom-studio", health["nodeId"])
                self.assertEqual(300, health["runtimeSettings"]["storyboardTimeoutSeconds"])
                self.assertFalse(health["runtimeSettings"]["credentialValue"])
                authenticated = urllib.request.Request(
                    f"http://127.0.0.1:{port}/capabilities",
                    headers={"Authorization": f"Bearer {SECRET}"},
                )
                with urllib.request.urlopen(authenticated, timeout=2) as response:
                    capabilities = json.load(response)
                self.assertEqual("hapa-wisdom-studio", capabilities["nodeId"])
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as response:
                    html = response.read()
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/ai-jobs.js", timeout=2
                ) as response:
                    jobs_javascript = response.read()
                self.assertEqual((ROOT / "web" / "index.html").read_bytes(), html)
                self.assertEqual((ROOT / "web" / "ai-jobs.js").read_bytes(), jobs_javascript)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                output, errors = process.communicate()
            self.assertNotIn(SECRET, output)
            self.assertNotIn(SECRET, errors)
            self.assertNotIn(ENV_SECRET, output + errors)

            packaged_index = release / "app" / "web" / "index.html"
            packaged_index.chmod(0o600)
            packaged_index.write_bytes(b"tampered after installation")
            rejected = subprocess.run(
                arguments,
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertNotEqual(0, rejected.returncode)
            self.assertIn("integrity check failed", rejected.stderr)
            self.assertNotIn(SECRET, rejected.stdout + rejected.stderr)

    def test_new_desktop_schemas_are_valid_json(self) -> None:
        for name in (
            "desktop-release-bundle.schema.json",
            "desktop-service-config.schema.json",
            "desktop-service-status.schema.json",
            "desktop-backup.schema.json",
        ):
            document = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(document["additionalProperties"])

    def test_hapa_manifest_registers_the_complete_desktop_lifecycle_boundary(self) -> None:
        node = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        plane = node["desktopLifecyclePlane"]
        self.assertEqual(">=3.9", node["runtime"]["python"])
        self.assertEqual(300, node["runtime"]["storyboardTimeoutSeconds"])
        self.assertEqual(300, plane["service"]["storyboardTimeoutSeconds"])
        self.assertEqual("unsigned-local", plane["artifact"]["signatureState"].split(";")[0])
        self.assertIn("never restores or rewinds data automatically", plane["upgradeBoundary"])
        for interface in (
            "desktopReleaseBundleSchema",
            "desktopServiceConfigSchema",
            "desktopServiceStatusSchema",
            "desktopBackupSchema",
            "desktopCli",
        ):
            self.assertIn(interface, node["interfaces"])
        for capability in (
            "single-artifact-desktop-release",
            "bundled-tested-web-assets",
            "restart-safe-launchagent-lifecycle",
            "health-gated-upgrade-and-rollback",
            "credential-free-service-process-arguments",
            "explicit-port-conflict-repair",
        ):
            self.assertIn(capability, node["capabilities"])
        self.assertNotIn("node.token", json.dumps(plane))


if __name__ == "__main__":
    unittest.main()
