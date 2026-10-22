"""AdGuard's stock DNS rate limit (20/s for the whole /24) starves a household whose DNS is all
redirected to it (the internal development log, 2026-09-25): adguard/entrypoint.sh raises it on fresh and existing installs."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parent.parent / "adguard" / "entrypoint.sh"


def _function_body() -> str:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    match = re.search(r"^_raise_dns_ratelimit_via_file\(\) \{\n.*?^\}\n", text, flags=re.S | re.M)
    assert match, "_raise_dns_ratelimit_via_file() is missing"
    return match.group(0)


def _run(tmp_path, yaml_text: str) -> str:
    conf = tmp_path / "AdGuardHome.yaml"
    conf.write_text(yaml_text, encoding="utf-8", newline="\n")
    script = f'CONF="{conf.as_posix()}"\n{_function_body()}\n_raise_dns_ratelimit_via_file\n'
    subprocess.run(["sh", "-c", script], check=True)
    return conf.read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_entrypoint_is_valid_sh():
    assert subprocess.run(["sh", "-n", str(ENTRYPOINT)], capture_output=True).returncode == 0


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_stock_limit_is_raised(tmp_path):
    out = _run(tmp_path, "dns:\n  ratelimit: 20\n  ratelimit_subnet_len_ipv4: 24\n")
    assert "  ratelimit: 1000\n" in out
    assert "ratelimit_subnet_len_ipv4: 24" in out


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_a_deliberately_changed_limit_is_left_alone(tmp_path):
    for value in ("0", "500", "1000", "50"):
        out = _run(tmp_path, f"dns:\n  ratelimit: {value}\n")
        assert f"  ratelimit: {value}\n" in out


def test_existing_installs_and_fresh_installs_both_get_it():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    # existing install: called before AdGuard starts, next to the cache/fallback fixes
    assert re.search(r"_add_fallback_dns_via_file\n\s*_raise_dns_ratelimit_via_file\n", text)
    # fresh install: part of the /control/dns_config call
    assert '"ratelimit":1000' in text
