"""Every backend module must parse on the Python version Vercel runs (3.12).

Local development uses a newer Python whose grammar is more permissive, so a module that is only imported in
production (for example a PostgreSQL-only migration) could contain a syntax error that no other test notices.
"""
import ast
import pathlib

APP_DIR = pathlib.Path(__file__).resolve().parents[1] / "app"


def test_all_backend_modules_parse_with_python_312_grammar():
    failures = []
    for path in sorted(APP_DIR.rglob("*.py")):
        try:
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path), feature_version=(3, 12))
        except SyntaxError as err:
            failures.append(f"{path.relative_to(APP_DIR)}:{err.lineno}: {err.msg}")
    assert not failures, "\n".join(failures)
