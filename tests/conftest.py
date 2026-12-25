# Task 2 removes this: delta.py imports fcntl, which Windows lacks.
import importlib.util

collect_ignore = [] if importlib.util.find_spec("fcntl") else [
    "test_collectors.py", "test_delta.py", "test_drawer_ui.py", "test_export.py", "test_smoke.py"
]
