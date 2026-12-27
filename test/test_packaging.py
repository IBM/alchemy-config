#*****************************************************************#
# (C) Copyright IBM Corporation 2020.                             #
#                                                                 #
# The source code for this program is not published or otherwise  #
# divested of its trade secrets, irrespective of what has been    #
# deposited with the U.S. Copyright Office.                       #
#*****************************************************************#
'''Test that the package can be built from sources without VCS metadata.
'''

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYPROJECT_PATH = os.path.join(REPO_ROOT, "pyproject.toml")

BUILD_WHEEL_SCRIPT = (
    "import sys\n"
    "from hatchling.build import build_wheel\n"
    "print(build_wheel(sys.argv[1]))\n"
)


def _hatch_version_config():
    '''Return the key/value pairs declared in the [tool.hatch.version] table.
    '''
    try:
        import tomllib
    except ImportError:  # pragma: no cover -- Python < 3.11 without tomli
        tomllib = None

    with open(PYPROJECT_PATH, "r", encoding="utf8") as pyproject_handle:
        pyproject_text = pyproject_handle.read()

    if tomllib is not None:
        pyproject = tomllib.loads(pyproject_text)
        return pyproject["tool"]["hatch"]["version"]

    # Minimal fallback for Python versions without tomllib: the table only
    # contains simple string options.
    values = {}
    in_version_table = False
    for raw_line in pyproject_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_version_table = line == "[tool.hatch.version]"
            continue
        if in_version_table and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _build_backend_available():
    '''Check whether the hatchling/hatch-vcs build backend can be imported.
    '''
    try:
        import hatch_vcs  # noqa: F401
        import hatchling  # noqa: F401
    except ImportError:
        return False
    return True


def _clean_build_env():
    '''Copy the environment without any version-pretend overrides.
    '''
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("SETUPTOOLS_SCM_", "VCS_VERSIONING_")):
            del env[key]
    return env


def _copy_project(destination):
    '''Copy the files needed to build a wheel into destination (without .git).
    '''
    for filename in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(
            os.path.join(REPO_ROOT, filename), os.path.join(destination, filename))
    shutil.copytree(
        os.path.join(REPO_ROOT, "aconfig"),
        os.path.join(destination, "aconfig"),
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def _build_wheel(source_dir, out_dir):
    '''Build a wheel from source_dir with the declared build backend.
    '''
    result = subprocess.run(
        [sys.executable, "-c", BUILD_WHEEL_SCRIPT, out_dir],
        cwd=source_dir,
        env=_clean_build_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            "Building a wheel from <{0}> failed:\n{1}".format(source_dir, result.stdout))
    return result.stdout.strip().splitlines()[-1]


def _wheel_version(wheel_path):
    '''Read the Version field from a wheel's METADATA.
    '''
    with zipfile.ZipFile(wheel_path) as wheel:
        metadata_name = [
            name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")
        ][0]
        metadata = wheel.read(metadata_name).decode("utf8")
    for line in metadata.splitlines():
        if line.startswith("Version: "):
            return line[len("Version: "):].strip()
    raise AssertionError("No Version field found in {0}".format(wheel_path))


# Unit tests #######################################################################################

class TestPackaging(unittest.TestCase):
    '''Test the version fallback used when building without git metadata.
    '''
    def test_fallback_version_configured(self):
        '''A default version is configured for sources without VCS metadata.
        '''
        version_config = _hatch_version_config()
        self.assertEqual(version_config.get("source"), "vcs")
        self.assertEqual(version_config.get("fallback-version"), "0.0.0")

    @unittest.skipUnless(
        _build_backend_available(), "hatchling/hatch-vcs build backend is not installed")
    def test_build_without_git_metadata_uses_default_version(self):
        '''Building from a source tree without .git uses the fallback version.
        '''
        with tempfile.TemporaryDirectory() as temp_dir:
            source_dir = os.path.join(temp_dir, "source")
            out_dir = os.path.join(temp_dir, "dist")
            os.makedirs(source_dir)
            os.makedirs(out_dir)
            _copy_project(source_dir)
            self.assertFalse(os.path.exists(os.path.join(source_dir, ".git")))

            wheel_name = _build_wheel(source_dir, out_dir)
            self.assertIn("-0.0.0-", wheel_name)
            self.assertEqual(
                _wheel_version(os.path.join(out_dir, wheel_name)), "0.0.0")

    @unittest.skipUnless(
        _build_backend_available() and shutil.which("git"),
        "hatchling/hatch-vcs build backend or git is not installed")
    def test_build_with_git_metadata_uses_vcs_version(self):
        '''Building from a git checkout still derives the version from tags.
        '''
        git = [
            "git",
            "-c", "user.name=aconfig-test",
            "-c", "user.email=aconfig-test@example.com",
            "-c", "commit.gpgsign=false",
            "-c", "tag.gpgsign=false",
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            source_dir = os.path.join(temp_dir, "source")
            out_dir = os.path.join(temp_dir, "dist")
            os.makedirs(source_dir)
            os.makedirs(out_dir)
            _copy_project(source_dir)
            for command in (
                ["init", "-q"],
                ["add", "."],
                ["commit", "-q", "-m", "initial"],
                ["tag", "9.9.9"],
            ):
                subprocess.run(
                    git + command,
                    cwd=source_dir,
                    env=_clean_build_env(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    universal_newlines=True,
                    check=True,
                )

            wheel_name = _build_wheel(source_dir, out_dir)
            self.assertEqual(
                _wheel_version(os.path.join(out_dir, wheel_name)), "9.9.9")
