"""Run every test_* function in tests/ without needing pytest:  python -I tests/run.py [-k substring]"""
import importlib.util
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
pat = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else ""
failed = passed = 0
for fn in sorted(os.listdir(HERE)):
    if not (fn.startswith("test_") and fn.endswith(".py")):
        continue
    spec = importlib.util.spec_from_file_location(fn[:-3], os.path.join(HERE, fn))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in [n for n in dir(mod) if n.startswith("test_") and pat in n]:
        t = time.time()
        try:
            getattr(mod, name)()
            passed += 1
            print(f"PASS {fn}::{name} ({time.time()-t:.1f}s)")
        except Exception:
            failed += 1
            print(f"FAIL {fn}::{name}\n{traceback.format_exc(limit=3)}")
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
