#!/usr/bin/env python3
"""Install the offline English -> Chinese Argos translation model."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("ARGOS_PACKAGES_DIR", str(ROOT / ".argos" / "packages"))
os.environ.setdefault("XDG_CACHE_HOME", str(ROOT / ".argos" / "cache"))

import argostranslate.package as package  # noqa: E402
import argostranslate.translate as translate  # noqa: E402


def installed_en_zh() -> bool:
    languages = translate.get_installed_languages()
    english = next((lang for lang in languages if lang.code == "en"), None)
    chinese = next((lang for lang in languages if lang.code == "zh"), None)
    if not english or not chinese:
        return False
    try:
        english.get_translation(chinese)
        return True
    except Exception:
        return False


def main() -> int:
    if installed_en_zh():
        print("Argos en->zh model already installed.")
        return 0
    package.update_package_index()
    available = [
        item
        for item in package.get_available_packages()
        if item.from_code == "en" and item.to_code == "zh"
    ]
    if not available:
        raise SystemExit("No Argos en->zh package is available in the package index.")
    selected = max(available, key=lambda item: item.package_version)
    model_path = selected.download()
    package.install_from_path(model_path)
    print(f"Installed Argos en->zh {selected.package_version}: {model_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
