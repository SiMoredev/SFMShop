"""Синхронизация двух ключей Secret SFMShop с локальным .env."""

import argparse
import json
import subprocess
from pathlib import Path

from dotenv import dotenv_values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", "-n", required=True)
    parser.add_argument("--restart", action="store_true", help="Перезапустить API после обновления")
    args = parser.parse_args()

    env_file = Path(__file__).resolve().parents[1] / ".env"
    env = dotenv_values(env_file)
    keys = {"db-password": "DB_PASSWORD", "jwt_secret": "JWT_SECRET"}
    missing = [variable for variable in keys.values() if not env.get(variable)]
    if missing:
        parser.exit(1, f"В {env_file} отсутствуют значения для {', '.join(missing)}\n")

    kubectl = ["kubectl", "--namespace", args.namespace]
    secret = "db-credentials"
    deployment = "deployment/sfmshop-deployment"
    data = {"stringData": {key: env[variable] for key, variable in keys.items()}}

    try:
        existing = subprocess.run(
            [*kubectl, "get", "secret", secret, "--ignore-not-found", "-o", "name"],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        )
        if existing.stdout.strip():
            subprocess.run(
                [*kubectl, "patch", "secret", secret, "--type=merge", "--patch-file=/dev/stdin"],
                input=json.dumps(data),
                text=True,
                check=True,
            )
        else:
            manifest = {
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": {"name": secret},
                "type": "Opaque",
                **data,
            }
            subprocess.run(
                [*kubectl, "create", "-f", "-"], input=json.dumps(manifest), text=True, check=True
            )

        if args.restart:
            subprocess.run([*kubectl, "rollout", "restart", deployment], check=True)
            subprocess.run(
                [*kubectl, "rollout", "status", deployment, "--timeout=120s"], check=True
            )
    except FileNotFoundError:
        parser.exit(1, "Команда kubectl не найдена.\n")
    except subprocess.CalledProcessError as error:
        parser.exit(error.returncode)


if __name__ == "__main__":
    main()
