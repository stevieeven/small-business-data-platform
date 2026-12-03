"""Run data refresh with explicit local configuration, without deploying infrastructure."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")
DEFAULTS = {"POSTGRES_HOST": "localhost", "POSTGRES_PORT": "5432"}


def database_config():
    values = dotenv_values(ROOT / ".env", interpolate=False)
    for name in REQUIRED:
        if not values.get(name):
            raise ValueError(f"Missing configuration: {name}")
    config = {name: values[name] for name in REQUIRED}
    config.update({name: values.get(name, default) for name, default in DEFAULTS.items()})
    if not config["POSTGRES_HOST"] or not 1 <= int(config["POSTGRES_PORT"]) <= 65535:
        raise ValueError("Invalid PostgreSQL endpoint")
    if config["POSTGRES_DB"] in ("postgres", "metabase_app", "metabase_restore_check", "template0", "template1"):
        raise ValueError("Refusing to refresh a system or application database")
    return config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Validate configuration without writing data")
    args = parser.parse_args()
    config = database_config()
    if args.check:
        print("Pipeline configuration validated; no data modified.")
        return
    env = os.environ.copy()
    for name in ("METABASE_APP_PASSWORD", "MB_DB_PASS", "MB_ENCRYPTION_SECRET_KEY", "MB_SESSION_SECRET_KEY"):
        env.pop(name, None)
    env.update(config)
    for label, command, cwd in (
        ("Raw ingestion", [sys.executable, str(ROOT / "scripts" / "load_raw_data.py")], ROOT),
        ("dbt seed", ["dbt", "seed"], ROOT / "small_business"),
        ("dbt build", ["dbt", "build"], ROOT / "small_business"),
    ):
        print(f"Running {label}...", flush=True)
        subprocess.run(command, cwd=cwd, env=env, check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Pipeline failed ({type(exc).__name__}). Check configuration and preceding stage output.", file=sys.stderr)
        sys.exit(1)
