"""Run every test_* function in tests/ without needing pytest:  python -I tests/run.py [-k substring] [-f file.py]
Files run in parallel processes (one per CPU); -f runs one file in this process."""
import importlib.util
import os
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
pat = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else ""
only = sys.argv[sys.argv.index("-f") + 1] if "-f" in sys.argv else ""
failed = passed = 0
if not only:
    files = sorted(fn for fn in os.listdir(HERE) if fn.startswith("test_") and fn.endswith(".py"))
    go = lambda fn: subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "-f", fn] + (["-k", pat] if pat else []),
                                   capture_output=True, text=True)
    with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
        for fn, r in zip(files, ex.map(go, files)):
            body, _, tail = r.stdout.rstrip().rpartition("\n")
            print(body)
            try:
                p, f = (int(x.split()[0]) for x in tail.split(", "))
            except (ValueError, IndexError):                    # the file crashed before its summary line
                p, f = 0, 1
                print(f"FAIL {fn} did not finish\n{tail}\n{r.stderr[-1500:]}")
            passed, failed = passed + p, failed + f
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
for fn in sorted(os.listdir(HERE)):
    if not (fn.startswith("test_") and fn.endswith(".py")) or fn != only:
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
