"""Tests for the machine report: reading this computer's details and phrasing the answer.

The reads are mocked with sample /proc and /etc text, so the tests don't depend on the
machine they run on and never shell out for real.
"""
import unittest
from unittest import mock

import actions
import machine

OS_RELEASE = 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 26.04.1 LTS"\nID=ubuntu\n'
CPUINFO = ("processor\t: 0\nmodel name\t: Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz\n\n"
           "processor\t: 1\nmodel name\t: Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz\n\n"
           "processor\t: 2\nmodel name\t: Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz\n\n"
           "processor\t: 3\nmodel name\t: Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz\n")
MEMINFO = "MemTotal:        7400000 kB\nMemAvailable:    1990000 kB\nMemFree: 500000 kB\n"


def reads(mapping):
    """Patch machine._read to serve the given {path: text}, '' for anything else."""
    return mock.patch.object(machine, "_read", lambda p: mapping.get(str(p), ""))


class Lines(unittest.TestCase):
    def test_os(self):
        with reads({"/etc/os-release": OS_RELEASE}), \
             mock.patch.object(machine.platform, "release", return_value="7.0.0-56-generic"), \
             mock.patch.object(machine.platform, "machine", return_value="x86_64"):
            self.assertEqual(machine.os_line(), "Ubuntu 26.04.1 LTS (kernel 7.0.0-56-generic, x86_64)")

    def test_cpu_counts_logical_cores(self):
        with reads({"/proc/cpuinfo": CPUINFO}):
            self.assertEqual(machine.cpu_line(),
                             "Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz (4 logical cores)")

    def test_memory(self):
        with reads({"/proc/meminfo": MEMINFO}):
            self.assertEqual(machine.memory_line(), "7.1 GiB total, 1.9 GiB available")

    def test_memory_unreadable_is_blank(self):
        with reads({}):
            self.assertEqual(machine.memory_line(), "")

    def test_gpu_from_lspci(self):
        out = mock.Mock(stdout=(
            "00:02.0 VGA compatible controller: Intel Corporation HD Graphics 620 (rev 02)\n"
            "00:1f.0 ISA bridge: Intel Corporation Sunrise Point\n"))
        with mock.patch.object(machine.shutil, "which", return_value="/usr/bin/lspci"), \
             mock.patch.object(machine.subprocess, "run", return_value=out):
            self.assertEqual(machine.gpu_lines(),
                             ["Intel Corporation HD Graphics 620 (rev 02)"])

    def test_gpu_missing_lspci_is_empty_or_driver(self):
        with mock.patch.object(machine.shutil, "which", return_value=None), \
             mock.patch.object(machine.os, "readlink", side_effect=OSError):
            self.assertEqual(machine.gpu_lines(), [])

    def test_disk_dedupes_same_filesystem(self):
        stat = mock.Mock(st_dev=42)
        usage = mock.Mock(free=machine.GIB * 100, total=machine.GIB * 200, used=machine.GIB * 100)
        with mock.patch.object(machine.os, "stat", return_value=stat), \
             mock.patch.object(machine.shutil, "disk_usage", return_value=usage):
            lines = machine.disk_lines()
        self.assertEqual(len(lines), 1)                 # / and home share st_dev 42
        self.assertIn("100.0 GiB free of 200.0 GiB (50% used)", lines[0])

    def test_report_assembles_and_skips_blanks(self):
        with reads({"/etc/os-release": OS_RELEASE, "/proc/meminfo": MEMINFO}), \
             mock.patch.object(machine, "cpu_line", return_value=""), \
             mock.patch.object(machine, "gpu_lines", return_value=[]), \
             mock.patch.object(machine, "disk_lines", return_value=[]):
            out = machine.report()
        self.assertIn("OS: Ubuntu 26.04.1 LTS", out)
        self.assertIn("Memory: 7.1 GiB total", out)
        self.assertNotIn("CPU:", out)                   # blank part left out

    def test_report_all_unreadable(self):
        with mock.patch.object(machine, "os_line", return_value=""), \
             mock.patch.object(machine, "cpu_line", return_value=""), \
             mock.patch.object(machine, "memory_line", return_value=""), \
             mock.patch.object(machine, "gpu_lines", return_value=[]), \
             mock.patch.object(machine, "disk_lines", return_value=[]):
            self.assertIn("couldn't read", machine.report())


class Understanding(unittest.TestCase):
    def report(self, text):
        out = actions.understand(text, "chat")
        return (out or {}).get("say")

    def setUp(self):
        self.patch = mock.patch.object(machine, "report", return_value="REPORT")
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_phrasings_that_should_match(self):
        for text in ("system info", "machine report", "what are my specs",
                     "what does this machine have", "what's in this computer",
                     "tell me about my computer", "my pc specs",
                     "show me this computer's hardware", "hardware details"):
            with self.subTest(text=text):
                self.assertEqual(self.report(text), "REPORT")

    def test_phrasings_that_should_not_match(self):
        for text in ("what's in my fridge", "open the report", "run `lscpu`",
                     "what's the weather", "tell me about yourself"):
            with self.subTest(text=text):
                self.assertNotEqual(self.report(text), "REPORT")


if __name__ == "__main__":
    unittest.main()
