"""Contract checks for scripts/coop_peer_helper.ps1, the one-command installer and log collector
a co-op friend runs on Windows. It was exercised end to end with PowerShell 7 on Linux (install
from the live release, collect, webhook upload to a local server); these pin what that run relied on.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PS1 = REPO_ROOT / "scripts" / "coop_peer_helper.ps1"


class TestCoopPeerHelper(unittest.TestCase):
    def setUp(self) -> None:
        self.ps1 = PS1.read_text(encoding="utf-8")

    def test_ascii_for_windows_powershell_5(self) -> None:
        # irm | scriptblock in Windows PowerShell 5.1 must not depend on the text encoding.
        self.assertTrue(self.ps1.isascii())

    def test_checks_release_hashes_before_installing(self) -> None:
        self.assertIn("SHA256SUMS.txt", self.ps1)
        self.assertLess(self.ps1.index("Checksum mismatch"), self.ps1.index("Copy-Item -Force (Join-Path $tmp"))

    def test_launches_with_the_mod_and_full_logging(self) -> None:
        self.assertIn('"+set", "fs_game", "mods/$ModName", "+set", "logfile", "2"', self.ps1)
        # $args is PowerShell's automatic variable; assigning it silently misbehaves.
        self.assertNotRegex(self.ps1, r"(?m)^\s*\$args\s*=")

    def test_only_sends_to_the_given_webhook_with_safe_form_fields(self) -> None:
        sends = re.findall(r"(?i)\b(?:Invoke-RestMethod|Invoke-WebRequest|curl\.exe)\b[^\n]*", self.ps1)
        for line in sends:
            self.assertTrue("api.github.com" in line or "$api" in line or "browser_download_url" in line or "curl" in line, line)
        # Free text goes through --form-string so ';' or '@' in it is never read as a curl form directive.
        self.assertIn('--form-string "content=$content"', self.ps1)
        self.assertIn('-F "file=@$toSend" $Webhook', self.ps1)

    def test_unattended_mode_never_waits_on_a_person(self) -> None:
        # An AI agent drives the friend's side: every Read-Host, popup and Explorer window must be
        # skipped with -Unattended, and each step ends with one RESULT line.
        for switch in ("[switch]$Unattended", "[switch]$InstallOnly", "[switch]$LaunchOnly", "[string]$Note"):
            self.assertIn(switch, self.ps1)
        for m in re.finditer(r"Read-Host", self.ps1):
            before = self.ps1[max(0, m.start() - 1500) : m.start()]
            self.assertTrue("Unattended" in before or "NoQuestions" in before, before[-200:])
        self.assertIn('trap { Write-Host "RESULT: error', self.ps1)
        self.assertIn('Write-Host "RESULT: report $zip sent=$sent"', self.ps1)

    def test_summary_flags_dogs_crashes_and_stage_changes(self) -> None:
        for pattern in ("dog_start", 'Could not load xanim "(zombie_dog|ai_zombie_dog)', "script runtime error",
                        "MT_AllocIndex", "LOBBY_HANDOFF", "BUILD_PARITY", "Connection Interrupted"):
            self.assertIn(pattern, self.ps1)
        # Engine lines are case-sensitive: "Error: Could not load material" is not an "ERROR:".
        self.assertIn("-cmatch $pattern", self.ps1)


if __name__ == "__main__":
    unittest.main()
