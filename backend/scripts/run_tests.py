"""python -m scripts.run_tests [--unit]: пароль БД не попадает в командную строку."""

import argparse
import os

import pytest

from app.config import get_settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit", action="store_true")
    args = parser.parse_args()
    paths = ["tests/unit"]
    if not args.unit:
        url = get_settings().database_url
        if url.host == "localhost":
            url = url.set(host="127.0.0.1")
        os.environ.setdefault("TEST_DATABASE_URL", url.render_as_string(hide_password=False))
        paths.append("tests/integration")
    raise SystemExit(pytest.main([*paths, "-q"]))


if __name__ == "__main__":
    main()
