"""The phone setup kit (docs/features/phone-setup.md): the uploaded app and
the scripts that put it on a phone, in one zip from the dashboard."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from services.phone_setup_kit import RUNNABLE, SCRIPTS
from test_managed_app import _apk, _upload

KIT = "/api/v1/away-from-home/app/setup-kit"
MODE_SHIFT = 16
REPO = Path(__file__).resolve().parent.parent


def _kit(client) -> zipfile.ZipFile:
    response = client.get(KIT)
    assert response.status_code == 200, response.get_json()

    return zipfile.ZipFile(io.BytesIO(response.data))


def test_the_kit_holds_the_uploaded_app_its_version_and_every_script(signed_in):
    _upload(signed_in, "app-v7-a.apk")

    kit = _kit(signed_in)

    assert kit.read("optigate.apk") == _apk("app-v7-a.apk")
    assert kit.read("app-version.txt").decode() == "version_code=7\r\nversion_name=0.1.7\r\n"
    for script in SCRIPTS.iterdir():
        assert kit.read(script.name) == script.read_bytes()


def test_the_read_me_names_the_button_that_opens_the_guide(signed_in):
    _upload(signed_in, "app-v7-a.apk")
    words = json.loads((REPO / "spa/src/i18n/locales/en/away.json").read_text(encoding="utf-8"))

    read_me = " ".join(_kit(signed_in).read("READ ME FIRST.txt").decode().split())

    assert f'open Integrations > Away from home and press "{words["devices"]["set_up"]}"' in read_me


def test_the_kit_is_named_for_its_version_and_downloads_as_a_file(signed_in):
    _upload(signed_in, "app-v7-a.apk")

    response = signed_in.get(KIT)

    assert response.mimetype == "application/zip"
    assert response.headers["Content-Disposition"] == "attachment; filename=optigate-phone-setup-0.1.7.zip"


def test_the_kit_says_its_size_so_the_download_can_show_a_percentage(signed_in):
    _upload(signed_in, "app-v7-a.apk")

    response = signed_in.get(KIT)

    assert response.content_length == len(response.data)


def test_the_shell_script_and_the_windows_launcher_unpack_runnable(signed_in):
    _upload(signed_in, "app-v7-a.apk")

    modes = {entry.filename: entry.external_attr >> MODE_SHIFT for entry in _kit(signed_in).infolist()}

    assert modes["setup-phone.sh"] == RUNNABLE
    assert modes["Set up the phone (Windows).cmd"] == RUNNABLE
    assert modes["optigate.apk"] != RUNNABLE


def test_no_kit_before_an_app_is_uploaded(signed_in):
    response = signed_in.get(KIT)

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.no_app"


def test_signed_out_gets_no_kit(api_client):
    assert api_client.get(KIT).status_code == 401


def test_the_windows_files_keep_windows_line_endings_and_the_shell_script_unix_ones():
    """cmd.exe misreads a batch file with bare newlines; bash refuses a script with carriage returns."""
    attributes = (REPO / ".gitattributes").read_text(encoding="utf-8")

    assert "*.cmd           text eol=crlf" in attributes
    assert "*.ps1           text eol=crlf" in attributes
    assert b"\r" not in (SCRIPTS / "setup-phone.sh").read_bytes()


# What `dumpsys account` printed on a phone whose two accounts had just been
# removed (rehearsal, 2026-12-09), names made up: none are signed in, but the
# event dump below the list still names them.
DUMPSYS_NO_ACCOUNTS = """User UserInfo{0:Owner:4c13}:
  Accounts: 0

  Active Sessions: 0

Account event dump:
  description=Account Session {Session: getAuthToken, Account {name=kid@example.com, type=com.google}} date=2026/12/09
  description=Account Session {Session: getAuthToken, Account {name=kid, type=com.google.android.apps.tachyon}} date=2026/12/09
"""
DUMPSYS_ONE_ACCOUNT = """User UserInfo{0:Owner:4c13}:
  Accounts: 1
    Account {name=kid@example.com, type=com.google}

Account event dump:
  description=Account Session {Session: getAuthToken, Account {name=old@example.com, type=com.google}} date=2026/12/09
"""


def _shell_accounts(dumpsys: str) -> list[str]:
    """Runs the shell script's own phone_accounts, with the phone's answer faked."""
    script = (SCRIPTS / "setup-phone.sh").read_text(encoding="utf-8")
    function = re.search(r"^phone_accounts\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL).group(0)
    program = f"phone_shell() {{ printf '%s' \"$DUMPSYS\"; }}\n{function}phone_accounts\n"
    result = subprocess.run(["bash", "-c", program], capture_output=True, text=True, check=False,
                            env={**os.environ, "DUMPSYS": dumpsys})
    return result.stdout.splitlines()


def _windows_accounts(dumpsys: str) -> list[str]:
    """The Windows script's own pattern (.NET and Python read it alike)."""
    script = (SCRIPTS / "setup-phone.ps1").read_text(encoding="utf-8")
    pattern = re.search(r"\$this\.Shell\('dumpsys account'\), '([^']+)'\)", script).group(1)
    return [match.group(1) for match in re.finditer(pattern, dumpsys)]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_the_shell_script_counts_only_signed_in_accounts_not_the_event_dump():
    assert _shell_accounts(DUMPSYS_NO_ACCOUNTS) == []
    assert _shell_accounts(DUMPSYS_ONE_ACCOUNT) == ["kid@example.com (Google account)"]


def test_the_windows_script_counts_only_signed_in_accounts_not_the_event_dump():
    assert _windows_accounts(DUMPSYS_NO_ACCOUNTS) == []
    assert _windows_accounts(DUMPSYS_ONE_ACCOUNT) == ["kid@example.com"]
