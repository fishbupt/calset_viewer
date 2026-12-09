"""Package the desktop viewer as a single native executable."""

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console", action="store_true", help="Keep the console for startup diagnostics.")
    options = parser.parse_args()

    try:
        from PyInstaller.__main__ import run
    except ModuleNotFoundError as exc:
        if exc.name != "PyInstaller":
            raise
        raise SystemExit("请运行 uv run --locked --group build calset-viewer-build。") from None

    entry = Path(__file__).resolve().with_name("calset_viewer_gui.py")
    output_dir = Path.cwd()
    build_dir = output_dir / "build"
    build_dir.mkdir(exist_ok=True)
    run([
        "--name", "CalSetViewer",
        "--onefile",
        "--console" if options.console else "--windowed",
        "--hidden-import", "matplotlib.backends.backend_qtagg",
        "--distpath", str(output_dir / "dist"),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        str(entry),
    ])
