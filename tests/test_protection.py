"""
Tests for protected apps and launcher choices.

These run on any OS: Windows APIs are never called, and psutil is replaced by
a small fake. Run from the repository root with:

    python -m unittest discover -s tests
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config, add_protected_process, normalize_process_name  # noqa: E402
from services.game_detector import BUILTIN_PROTECTED_PROCESSES  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from services.suspend_service import SuspendService  # noqa: E402


class FakeProcess:
    def __init__(self, pid, name):
        self.pid = pid
        self.info = {"pid": pid, "name": name}


class FakePsutil:
    """Just enough of psutil for the services' process scans."""

    class NoSuchProcess(Exception):
        pass

    class AccessDenied(Exception):
        pass

    def __init__(self, processes):
        self._processes = [FakeProcess(pid, name) for pid, name in processes]

    def process_iter(self, attrs=None):
        return iter(self._processes)

    def Process(self):
        return FakeProcess(1, "OpenGameBoost.exe")


def make_suspend_service(processes):
    """A SuspendService that records what it would suspend instead of suspending it."""
    service = SuspendService()
    service._psutil = FakePsutil(processes)
    service._psutil_available = True
    service.suspended = []

    def fake_suspend(pid):
        service.suspended.append(pid)
        return True

    service._suspend_process = fake_suspend
    return service


def make_memory_service(processes):
    """A MemoryService that records what it would trim instead of trimming it."""
    service = MemoryService()
    service._psutil = FakePsutil(processes)
    service._psutil_available = True
    service.trimmed = []

    def fake_trim(pid):
        service.trimmed.append(pid)
        return True

    service.empty_working_set = fake_trim
    return service


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_install_has_launchers_off_and_an_empty_protected_list(self):
        config = Config(self.path)
        self.assertFalse(config.get("game_mode", "suspend_launchers"))
        self.assertEqual(config.get("game_mode", "launchers_kept_running"), [])
        self.assertEqual(config.get("protection", "processes"), [])

    def test_old_memory_exclusions_move_to_the_protected_list(self):
        with open(self.path, "w") as f:
            json.dump({
                "memory": {"enabled": True, "exclude_processes": ["obs64.exe", "Discord", "DISCORD.exe"]},
                "protection": {"processes": ["Discord.exe"]},
            }, f)

        config = Config(self.path)

        self.assertEqual(config.get("protection", "processes"), ["Discord.exe", "obs64.exe"])
        self.assertNotIn("exclude_processes", config.get("memory"))
        # The upgrade is saved, so it only happens once.
        with open(self.path) as f:
            saved = json.load(f)
        self.assertNotIn("exclude_processes", saved["memory"])
        self.assertEqual(saved["protection"]["processes"], ["Discord.exe", "obs64.exe"])

    def test_a_broken_protected_list_is_reset(self):
        with open(self.path, "w") as f:
            json.dump({"protection": {"processes": "cs2.exe"}}, f)
        self.assertEqual(Config(self.path).get("protection", "processes"), [])

    def test_normalize_process_name(self):
        self.assertEqual(normalize_process_name("  EscapeFromTarkov "), "EscapeFromTarkov.exe")
        self.assertEqual(
            normalize_process_name('"C:\\Battlestate Games\\EFT\\EscapeFromTarkov.exe"'),
            "EscapeFromTarkov.exe",
        )
        self.assertEqual(normalize_process_name("obs64.exe"), "obs64.exe")
        self.assertEqual(normalize_process_name("   "), "")

    def test_add_protected_process_skips_duplicates(self):
        apps = ["Discord.exe"]
        self.assertFalse(add_protected_process(apps, "discord"))
        self.assertTrue(add_protected_process(apps, "obs64"))
        self.assertEqual(apps, ["Discord.exe", "obs64.exe"])


class SuspendServiceTests(unittest.TestCase):
    def test_launchers_are_off_by_default(self):
        self.assertFalse(SuspendService().should_suspend_launchers)

    def test_supported_games_are_built_in_protections(self):
        self.assertIn("cs2.exe", BUILTIN_PROTECTED_PROCESSES)
        self.assertIn("r5apex.exe", BUILTIN_PROTECTED_PROCESSES)

    def test_protected_programs_are_never_suspended(self):
        service = make_suspend_service([(10, "cs2.exe"), (11, "chrome.exe"), (12, "Discord.exe")])
        service.set_protected_processes({"cs2.exe", "discord.exe"})

        self.assertEqual(service._get_pids_by_name(["CS2.exe", "chrome.exe", "Discord.exe"]), [11])

    def test_kept_launchers_stay_running_with_all_their_processes(self):
        service = make_suspend_service([
            (20, "steam.exe"), (21, "steamwebhelper.exe"), (22, "steamservice.exe"),
            (23, "EpicGamesLauncher.exe"),
        ])
        service.set_kept_launchers(["Steam"])

        service.suspend_launchers()

        self.assertEqual(service.suspended, [23])

    def test_every_launcher_is_paused_when_none_are_kept(self):
        service = make_suspend_service([(20, "steam.exe"), (23, "EpicGamesLauncher.exe")])

        service.suspend_launchers()

        self.assertEqual(sorted(service.suspended), [20, 23])

    def test_a_protected_launcher_process_is_not_paused(self):
        service = make_suspend_service([(20, "steam.exe"), (23, "EpicGamesLauncher.exe")])
        service.set_protected_processes({"steam.exe"})

        service.suspend_launchers()

        self.assertEqual(service.suspended, [23])

    def test_protected_explorer_is_not_suspended(self):
        service = make_suspend_service([(30, "explorer.exe")])
        service.set_protected_processes({"explorer.exe"})

        self.assertFalse(service.suspend_explorer())
        self.assertEqual(service.suspended, [])

    def test_suspendable_list_leaves_out_protected_and_kept(self):
        service = make_suspend_service([
            (40, "chrome.exe"), (41, "msedge.exe"), (42, "steam.exe"), (43, "EpicGamesLauncher.exe"),
        ])
        service.set_protected_processes({"msedge.exe"})
        service.set_kept_launchers(["Steam"])

        result = service.get_suspendable_processes()

        self.assertEqual(result["browsers"], ["chrome.exe"])
        self.assertEqual(result["launchers"], ["EpicGamesLauncher.exe"])


class MemoryServiceTests(unittest.TestCase):
    def test_protected_programs_are_never_trimmed(self):
        service = make_memory_service([(50, "cs2.exe"), (51, "chrome.exe"), (52, "EscapeFromTarkov.exe")])
        service.set_excluded_processes(["CS2.exe", "escapefromtarkov.exe"])

        service.optimize_all_processes()

        self.assertEqual(service.trimmed, [51])


if __name__ == "__main__":
    unittest.main()
