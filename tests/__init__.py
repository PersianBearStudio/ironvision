"""Test package for IronVision.

Redirects the user-data directory to a temporary folder so tests never touch
the real calibration file, and sets the environment before anything else is
imported.
"""

import os
import tempfile

os.environ.setdefault("IRONVISION_HOME", tempfile.mkdtemp(prefix="ironvision-tests-"))
os.environ.setdefault("GLOG_minloglevel", "3")
