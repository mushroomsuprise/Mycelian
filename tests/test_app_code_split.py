"""Mycelian's code ships as loose .pyc files whose bytes only change when the source does."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("app_code_under_test", ROOT / "packaging" / "app_code.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app_code = _load()

def compiled(source, relative, target) -> bytes:
    app_code.compile_pyc(source, relative, target)
    return target.read_bytes()


def test_same_source_gives_the_same_bytes(tmp_path):
    # alertsettings.py came out different depending on what was compiled before it.
    for name in ("alertsettings.py", "sourcecontrols.py", "update_dialog.py"):
        source = ROOT / "modules" / "uiwindows" / name
        first, second = (compiled(source, f"modules/{name}", tmp_path / d / name) for d in "ab")
        assert first == second and str(ROOT).encode() not in first


def test_a_syntax_error_stops_the_build(tmp_path):
    (tmp_path / "x.py").write_text("def (:\n")
    with pytest.raises(SystemExit, match="could not compile modules/x.py"):
        app_code.compile_pyc(tmp_path / "x.py", "modules/x.py", tmp_path / "x.pyc")


def test_line_endings_do_not_change_the_bytes(tmp_path):
    lf, crlf = tmp_path / "a.py", tmp_path / "b.py"
    lf.write_bytes(b'def f():\n    """x\n    y"""\n    return 1\n')
    crlf.write_bytes(lf.read_bytes().replace(b"\n", b"\r\n"))
    assert compiled(lf, "modules/a.py", tmp_path / "1") == compiled(crlf, "modules/a.py", tmp_path / "2")


@pytest.fixture
def project(tmp_path):
    files = {
        "modules/__init__.py": "",
        "modules/thing.py": "def hello():\n    assert False\n    return 'hi'\n",
        "modules/sub/__init__.py": "",
        "merge_template_configs.py": "X = 1\n",
        "main.py": "import sys\nfrom modules.thing import hello\nif __name__ == '__main__':\n    print(hello(), __file__.endswith('main.py'), sys.argv[1:])\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def _toc(project):
    pure = [("modules", str(project / "modules/__init__.py"), "PYMODULE-1"),
            ("modules.thing", str(project / "modules/thing.py"), "PYMODULE-1"),
            ("modules.sub", str(project / "modules/sub/__init__.py"), "PYMODULE-1"),
            ("merge_template_configs", str(project / "merge_template_configs.py"), "PYMODULE-1"),
            ("nicegui", "/site-packages/nicegui/__init__.py", "PYMODULE-1"),
            ("modules_of_someone_else", "/site-packages/x.py", "PYMODULE-1")]
    scripts = [("pyi_rth_x", "/hooks/x.py", "PYSOURCE"), ("launcher", "/p/launcher.py", "PYSOURCE"),
               ("main", str(project / "main.py"), "PYSOURCE")]
    return pure, scripts


def test_split_moves_only_our_code(project, tmp_path):
    pure, scripts = _toc(project)
    out = app_code.split_app_code(pure, scripts, project, tmp_path / "work")
    assert [e[0] for e in pure] == ["nicegui", "modules_of_someone_else"]
    assert [e[0] for e in scripts] == ["pyi_rth_x", "launcher"]
    assert sorted(Path(e[0]).as_posix() for e in out) == [
        "main.pyc", "merge_template_configs.pyc", "modules/__init__.pyc", "modules/sub/__init__.pyc", "modules/thing.pyc"]


def test_launcher_runs_main_from_the_runtime_folder(project, tmp_path):
    pure, scripts = _toc(project)
    app_code.split_app_code(pure, scripts, project, tmp_path / "rt")
    launcher = (ROOT / "packaging" / "launcher.py").read_text(encoding="utf-8")
    boot = f"import sys; sys._MEIPASS = {str(tmp_path / 'rt')!r}; sys.path.insert(0, sys._MEIPASS)\n"
    result = subprocess.run([sys.executable, "-c", boot + launcher, "--flag"], capture_output=True, text=True, cwd=tmp_path / "rt")
    assert result.stdout.strip() == "hi True ['--flag']", result.stderr


def test_a_build_without_our_code_fails(project, tmp_path):
    pure, scripts = _toc(project)
    with pytest.raises(SystemExit, match="modules package"):
        app_code.split_app_code(pure[4:], list(scripts), project, tmp_path / "w")
    with pytest.raises(SystemExit, match="main.py"):
        app_code.split_app_code(pure, scripts[:1], project, tmp_path / "w")
