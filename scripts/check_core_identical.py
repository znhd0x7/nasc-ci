"""Shows that nasc_ci/ runs the same code as znhd0x7/nasc-thesis app/nasc_ci/ at commit a79448a.

Only comments and docstrings were changed in the copied files (equation numbers of paper v6b), so
their syntax trees without docstrings must be identical. New files (summary.py, action.py) are listed
as new. Usage:  python scripts/check_core_identical.py <path to nasc-thesis> [commit]
Expected output: one "same code" line per copied file, then "CORE IDENTICAL".
"""
import ast
import subprocess
import sys
from pathlib import Path

THESIS = Path(sys.argv[1])
COMMIT = sys.argv[2] if len(sys.argv) > 2 else "a79448a"
HERE = Path(__file__).resolve().parent.parent / "nasc_ci"


def code_only(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree, include_attributes=False)


names = subprocess.run(["git", "-C", str(THESIS), "ls-tree", "--name-only", f"{COMMIT}:app/nasc_ci"],
                       capture_output=True, text=True, check=True).stdout.split()
ok = True
for name in sorted(n for n in names if n.endswith(".py")):
    old = subprocess.run(["git", "-C", str(THESIS), "show", f"{COMMIT}:app/nasc_ci/{name}"],
                         capture_output=True, check=True).stdout.decode("utf-8")
    new = (HERE / name).read_text(encoding="utf-8")
    same = code_only(old) == code_only(new)
    ok &= same
    print(f"{'same code' if same else 'DIFFERENT'}  {name}" + ("" if old == new else "  (comments/docstrings changed)"))
for extra in sorted(p.name for p in HERE.glob("*.py") if p.name not in names):
    print(f"new file   {extra}")
print("CORE IDENTICAL" if ok else "CORE DIFFERS")
sys.exit(0 if ok else 1)
