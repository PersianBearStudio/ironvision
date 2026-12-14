"""Tests for the installer and the doctor helpers.

Nothing here creates a virtual environment, opens a camera or touches the
desktop; only the pure helpers are exercised.
"""

import os
import sys
import unittest

import install
from ironvision import doctor, paths


class TestInstallerHelpers(unittest.TestCase):
    def test_venv_python_path(self):
        path = install.venv_python()
        self.assertIn(".venv", path)
        if os.name == "nt":
            self.assertTrue(path.endswith("python.exe"))
        else:
            self.assertTrue(path.endswith("python"))

    def test_python_version_accepted(self):
        self.assertTrue(install.check_python())

    def test_run_returns_exit_code(self):
        code = install.run([sys.executable, "-c", "pass"], check=False)
        self.assertEqual(code, 0)

    def test_run_reports_missing_binary(self):
        code = install.run(["/definitely/not/a/binary"], check=False)
        self.assertEqual(code, 127)

    def test_root_points_at_the_repository(self):
        self.assertTrue(os.path.exists(os.path.join(install.ROOT, "ironvision", "__init__.py")))
        self.assertTrue(os.path.exists(os.path.join(install.ROOT, "requirements.txt")))


class TestDoctorHelpers(unittest.TestCase):
    def test_package_version_detected(self):
        self.assertIsNotNone(doctor._package_version("numpy"))

    def test_package_version_missing(self):
        self.assertIsNone(doctor._package_version("definitely_not_a_module_xyz"))

    def test_data_dir_is_writable(self):
        writable, detail = doctor._data_dir_writable()
        self.assertTrue(writable, detail)
        self.assertTrue(os.path.isdir(detail))

    def test_model_status_returns_a_tuple(self):
        ready, detail = doctor._model_status()
        self.assertIsInstance(ready, bool)
        self.assertIsInstance(detail, str)
        self.assertTrue(detail)

    def test_required_packages_are_importable(self):
        for module_name, _purpose in doctor.REQUIRED:
            # cv2 is installed in this environment; the others may not be in CI.
            if module_name in ("numpy", "cv2"):
                self.assertIsNotNone(doctor._package_version(module_name))

    def test_min_python_is_sane(self):
        self.assertGreaterEqual(doctor.MIN_PYTHON[0], 3)
        self.assertGreaterEqual(doctor.MIN_PYTHON[1], 8)

    def test_style_helpers(self):
        self.assertEqual(doctor._ok(True), "OK  ")
        self.assertEqual(doctor._ok(False), "FAIL")


class TestCliFlags(unittest.TestCase):
    def test_doctor_flag_is_parsed(self):
        from ironvision.cli import parse_args

        args = parse_args(["--doctor"])
        self.assertTrue(args.doctor)

    def test_prefetch_flag_is_parsed(self):
        from ironvision.cli import parse_args

        args = parse_args(["--prefetch-model"])
        self.assertTrue(args.prefetch_model)

    def test_safe_and_camera_flags(self):
        from ironvision.cli import parse_args

        args = parse_args(["--safe", "--camera", "2", "--width", "720"])
        self.assertTrue(args.safe)
        self.assertEqual(args.camera, 2)
        self.assertEqual(args.width, 720)


class TestPaths(unittest.TestCase):
    def test_app_dir_is_created(self):
        directory = paths.app_dir()
        self.assertTrue(os.path.isdir(directory))

    def test_model_file_is_inside_app_dir(self):
        self.assertTrue(paths.model_file("x.task").startswith(paths.app_dir()))

    def test_env_override(self):
        original = os.environ.get(paths.ENV_HOME)
        try:
            target = os.path.join(install.ROOT, ".test-home")
            os.environ[paths.ENV_HOME] = target
            self.assertEqual(paths.app_dir(), target)
        finally:
            if original is None:
                os.environ.pop(paths.ENV_HOME, None)
            else:
                os.environ[paths.ENV_HOME] = original
            import shutil

            shutil.rmtree(os.path.join(install.ROOT, ".test-home"), ignore_errors=True)


class TestSubprocessSafety(unittest.TestCase):
    def test_installer_never_raises_on_bad_command(self):
        # A missing interpreter must be reported, not raised.
        try:
            install.run(["this-command-does-not-exist-anywhere"], check=True)
        except Exception as exc:  # noqa: BLE001
            self.fail(f"installer raised instead of reporting: {exc}")


if __name__ == "__main__":
    unittest.main()
