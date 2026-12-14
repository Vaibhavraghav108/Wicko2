#!/usr/bin/env python3
"""Sets everything up, starts the bot and opens it in the browser.

    python3 start.py

Safe to run again: finished steps are skipped. Uses only the standard library.
"""
import hashlib
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
SECRETS = ("WAHA_API_KEY", "WAHA_DASHBOARD_PASSWORD", "WEBHOOK_SECRET")


def say(text: str):
    print(f"\n==> {text}", flush=True)


def fail(text: str):
    sys.exit(f"\nCannot start: {text}")


def quiet(*command: str) -> bool:
    try:
        return subprocess.run(
            command, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode == 0
    except FileNotFoundError:
        return False


def get_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return json.load(resp)
    except (OSError, ValueError):
        return None


def port_is_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def free_port(start: int) -> int:
    return next(p for p in range(start, start + 100) if port_is_free(p))


def read_env() -> dict[str, str]:
    values = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip()
    return values


def write_env(changes: dict[str, str]):
    """Set values in .env, leaving every other line as it is."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    remaining = dict(changes)
    for i, line in enumerate(lines):
        key = line.partition("=")[0].strip()
        if key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
    lines += [f"{key}={value}" for key, value in remaining.items()]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if os.name != "nt":
        ENV_FILE.chmod(0o600)


def prepare_env() -> dict[str, str]:
    changes = {}
    if not ENV_FILE.exists():
        say("Creating .env")
        shutil.copy(ROOT / ".env.example", ENV_FILE)
        postgres, waha, web = free_port(5433), free_port(3000), free_port(8000)
        changes = {
            "PORT": str(web),
            "POSTGRES_PORT": str(postgres),
            "DATABASE_URL": f"postgresql://postgres:postgres@localhost:{postgres}/whatsapp_agent",
            "WAHA_PORT": str(waha),
            "WAHA_BASE_URL": f"http://localhost:{waha}",
        }
        if platform.machine().lower() in ("arm64", "aarch64"):
            changes["WAHA_IMAGE"] = "devlikeapro/waha:gows-arm"
    env = read_env()
    for name in SECRETS:
        if not env.get(name) or env[name].startswith("replace-with"):
            changes[name] = secrets.token_hex(24)
    if changes:
        write_env(changes)
    return read_env()


def install_packages():
    requirements = ROOT / "requirements.txt"
    marker = VENV / ".requirements-installed"
    wanted = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if VENV_PYTHON.exists() and marker.exists() and marker.read_text() == wanted:
        return
    say("Installing Python packages (first time only)")
    if not VENV_PYTHON.exists():
        if subprocess.run([sys.executable, "-m", "venv", str(VENV)]).returncode:
            fail("could not create .venv. On Ubuntu or Debian, run: sudo apt install python3-venv")
    pip = [str(VENV_PYTHON), "-m", "pip"]
    # Environments made by other tools, such as uv, come without pip.
    if not quiet(*pip, "--version") and not quiet(str(VENV_PYTHON), "-m", "ensurepip"):
        fail("the .venv folder has no pip. Delete the .venv folder and run this again.")
    if subprocess.run([*pip, "install", "-q", "-r", str(requirements)]).returncode:
        fail("the Python packages could not be installed. The reason is shown above.")
    marker.write_text(wanted)


def start_docker():
    if not shutil.which("docker"):
        fail("Docker is not installed. Get it from https://docs.docker.com/get-docker/ and run this again.")
    if not quiet("docker", "info"):
        say("Starting Docker")
        quiet("docker", "desktop", "start")
        for _ in range(45):
            if quiet("docker", "info"):
                break
            time.sleep(2)
        else:
            fail("Docker is not running. Open Docker Desktop, wait until it is ready and run this again.")


def start_containers():
    say("Starting WhatsApp service and database (the first download can take a few minutes)")
    if subprocess.run(["docker", "compose", "up", "-d"], cwd=ROOT).returncode:
        fail("Docker could not start the services. The reason is shown above.")


def prepare_model(env: dict[str, str]):
    url = env.get("OLLAMA_BASE_URL", "http://localhost:11434")
    model = env.get("OLLAMA_MODEL", "qwen3:4b-instruct")
    tags = get_json(f"{url}/api/tags")
    if tags is None:
        if not shutil.which("ollama"):
            fail("Ollama is not installed. Get it from https://ollama.com/download and run this again.")
        say("Starting Ollama")
        subprocess.Popen(
            ["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        for _ in range(30):
            time.sleep(1)
            tags = get_json(f"{url}/api/tags")
            if tags is not None:
                break
        else:
            fail("Ollama did not start. Run `ollama serve` in another terminal to see why.")
    installed = {m["name"] for m in tags.get("models", [])}
    if model not in installed and f"{model}:latest" not in installed:
        say(f"Downloading the AI model {model} (first time only, a few GB)")
        if subprocess.run(["ollama", "pull", model]).returncode:
            fail(f"could not download {model}.")


def open_when_ready(url: str):
    for _ in range(120):
        if get_json(f"{url}/health"):
            print(f"\n    Ready: {url}\n    Keep this window open. Press Ctrl+C to stop the bot.\n", flush=True)
            webbrowser.open(url)
            return
        time.sleep(1)


def main():
    if sys.version_info < (3, 10):
        fail("Python 3.10 or newer is needed.")
    # Docker first: containers it restarts take ports that would look free before.
    start_docker()
    env = prepare_env()
    port = int(env.get("PORT", "8000"))
    url = f"http://localhost:{port}"
    if (get_json(f"{url}/health") or {}).get("app") == "wicko2":
        say(f"Already running at {url}")
        webbrowser.open(url)
        return
    if not port_is_free(port):
        fail(f"port {port} is used by another program. Change PORT in .env and run this again.")

    install_packages()
    start_containers()
    prepare_model(env)

    say("Starting the bot")
    threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    try:
        sys.exit(subprocess.run([str(VENV_PYTHON), "-m", "app.main"], cwd=ROOT).returncode)
    except KeyboardInterrupt:
        print("\nBot stopped. WhatsApp stays linked for next time.")


if __name__ == "__main__":
    main()
