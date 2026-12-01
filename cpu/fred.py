#!/usr/bin/env python
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
# See LICENSE for more details.
#
# Copyright: 2026 Advanced Micro Devices, Inc.
# Author: Sumit Kumar <sumitkum@amd.com>
#
"""
Avocado test suite to validate FRED (Flexible Return and Event Delivery) enablement.
"""

import os
import struct

from avocado import Test
from avocado.core.decorators import skipIf
from avocado.utils import cpu, genio, linux_modules, process
from avocado.utils.software_manager.manager import SoftwareManager

# Written only by cpu_init_fred_exceptions() on each CPU (arch/x86/kernel/fred.c).
MSR_IA32_FRED_CONFIG = 0x1D4


def fred_supported():
    """Check CPUID leaf 0x7, subleaf 0x1, EAX bit 17 for FRED support."""
    out = process.run("cpuid -l 0x7 -s 0x1 -r", ignore_status=True).stdout_text
    for line in out.splitlines():
        if "eax=" in line.lower():
            eax_val = int(line.lower().split("eax=")[1].split()[0], 16)
            return bool(eax_val & (1 << 17))
    return False


def read_msr(cpu_id, msr):
    """Return the 64-bit value of an MSR on a CPU, or None if it cannot be read."""
    try:
        fd = os.open(f"/dev/cpu/{cpu_id}/msr", os.O_RDONLY)
    except OSError:
        return None
    try:
        return struct.unpack("<Q", os.pread(fd, 8, msr))[0]
    except (OSError, struct.error):
        return None
    finally:
        os.close(fd)


def cpuinfo_flags():
    """Return {processor id: set of flags} for every entry in /proc/cpuinfo."""
    flags = {}
    processor = None
    for line in genio.read_file("/proc/cpuinfo").splitlines():
        key, _, value = line.partition(":")
        key = key.strip()
        if key == "processor":
            processor = int(value)
            flags[processor] = set()
        elif key == "flags" and processor is not None:
            flags[processor] = set(value.split())
    return flags


class FredFeatureTest(Test):
    """
    Validation test for AMD FRED feature enablement.

    PASS: every online CPU reports the 'fred' flag in /proc/cpuinfo and has a
    non-zero FRED_CONFIG MSR, which the kernel writes on each CPU during FRED
    initialisation.
    FAIL: FRED is expected to be enabled but a CPU lacks the flag or the MSR,
    or no CPU reports the flag while fred_default_on=yes or 'fred=on' is set.
    ERROR: CPUs were hotplugged during the test, or /proc/cpuinfo does not
    match the online CPU count.
    CANCEL: no FRED support, CONFIG_X86_FRED unset, 'fred=off' on the cmdline,
    msr driver or root unavailable, or FRED not enabled and fred_default_on
    is not set.
    """

    @skipIf(cpu.get_vendor() != "amd", "Requires AMD platform")
    def setUp(self):
        """Check CPU, kernel config, cmdline and MSR-access prerequisites."""
        try:
            smm = SoftwareManager()
            if not smm.check_installed("cpuid") and not smm.install("cpuid"):
                self.cancel("cpuid package not found and installing failed")
        except process.CmdError as err:
            self.cancel(f"Prerequisite check failed: {err}")

        if not fred_supported():
            self.cancel("FRED feature not supported on this platform")
        if not linux_modules.check_kernel_config("CONFIG_X86_FRED"):
            self.cancel('Required "CONFIG_X86_FRED" not set')
        cmdline = genio.read_file("/proc/cmdline").split()
        self.fred_forced_on = "fred=on" in cmdline
        if "fred=off" in cmdline:
            self.cancel("FRED is disabled by 'fred=off' on the kernel cmdline")
        if os.geteuid() != 0:
            self.cancel("Reading FRED MSRs requires root")
        if not linux_modules.load_module("msr") or not os.path.exists("/dev/cpu/0/msr"):
            self.cancel("msr driver is required to read FRED MSRs")

        self.fred_default_on = str(
            self.params.get("fred_default_on", default="no")
        ).lower() in ("yes", "true", "1")
        self.log.info("fred_default_on=%s", self.fred_default_on)

    def test(self):
        """Validate FRED is enabled on every online CPU."""
        online_before = cpu.online_count()
        flags = cpuinfo_flags()
        online_after = cpu.online_count()
        if online_before != online_after:
            self.error("CPUs were hotplugged while reading /proc/cpuinfo")
        if len(flags) != online_before:
            self.error(f"/proc/cpuinfo lists {len(flags)} CPUs, expected {online_before}")

        flagged = sorted(cpu_id for cpu_id, cpu_flags in flags.items() if "fred" in cpu_flags)
        self.log.info("Online CPUs: %d, CPUs with 'fred' flag: %d", online_before, len(flagged))
        if not flagged:
            if self.fred_default_on or self.fred_forced_on:
                self.fail(
                    "No CPU reports the 'fred' flag, but FRED is expected to be "
                    "enabled (fred_default_on=yes or 'fred=on' on the cmdline)"
                )
            self.cancel(
                "FRED is not enabled. Boot with 'fred=on' on opt-in kernels, or set "
                "fred_default_on=yes if the kernel is expected to enable FRED by default"
            )

        missing_flag = sorted(set(flags) - set(flagged))
        if missing_flag:
            self.fail(f"FRED flag missing on CPUs {missing_flag}")

        not_initialised = [
            cpu_id for cpu_id in flagged if not read_msr(cpu_id, MSR_IA32_FRED_CONFIG)
        ]
        if not_initialised:
            self.fail(f"FRED_CONFIG MSR is zero or unreadable on CPUs {not_initialised}")
        self.log.info("FRED enabled and initialised on all %d online CPUs.", online_before)
