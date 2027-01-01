"""The backend reads its settings when it is imported; a test must never touch the data of a real one."""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="hc-test-")
