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
# Author: Kalpana Shetty <kalpana.shetty@amd.com>
#
"""
Avocado test suite to validate last level TLB size reporting on AMD platforms.

CPUID Fn8000_0021_EAX[14] (L2TlbSizeX32) indicates that the L2 TLB entry counts
in CPUID Fn8000_0006 are encoded as multiples of 32. A kernel that reads those
fields verbatim under-reports every last level TLB size by a factor of 32.

The test derives the entry counts from CPUID and compares them against what the
kernel logged at boot, applying the 32x scaling only where the platform
advertises it. Parts that do not set the bit are still validated against the
unscaled encoding, so the same test covers a platform both before and after
L2TlbSizeX32 was introduced.
"""

import re

from avocado import Test
from avocado.core.decorators import skipIf
from avocado.utils import cpu, process
from avocado.utils.software_manager.manager import SoftwareManager

L2_TLB_SIZE_X32_BIT = 14
TLB_SCALE = 32

# Fn8000_0006 encodes L2 TLB entry counts in 12 bits, Fn8000_0005 encodes the
# L1 counts in 8 bits.
L2_ENTRY_MASK = 0xFFF
L1_ENTRY_MASK = 0xFF

# u16 is the width the kernel stores these counts in.
U16_MAX = 0xFFFF

ITLB_RE = re.compile(
    r"Last level iTLB entries:\s*4KB\s*(\d+),\s*2MB\s*(\d+),\s*4MB\s*(\d+)"
)
DTLB_RE = re.compile(
    r"Last level dTLB entries:\s*4KB\s*(\d+),\s*2MB\s*(\d+),\s*4MB\s*(\d+),"
    r"\s*1GB\s*(\d+)"
)


def read_cpuid(leaf):
    """
    Return the raw {eax, ebx, ecx, edx} values of a CPUID leaf as read on a
    single CPU.
    """
    out = process.run(f"cpuid -1 -l {leaf:#x} -r", ignore_status=True).stdout_text
    for line in out.splitlines():
        regs = dict(re.findall(r"(e[abcd]x)=(0x[0-9a-fA-F]+)", line))
        if len(regs) == 4:
            return {name: int(value, 16) for name, value in regs.items()}
    raise ValueError(f"could not parse cpuid output for leaf {leaf:#x}")


class AmdTlbSizeReporting(Test):
    """
    Compares the last level TLB sizes the kernel logs at boot against the entry
    counts derived from CPUID.
    """

    @skipIf(cpu.get_vendor() != "amd", "Requires AMD platform")
    def setUp(self):
        smm = SoftwareManager()
        if not smm.check_installed("cpuid") and not smm.install("cpuid"):
            self.cancel("cpuid package not found and installing it failed")

        self.family = cpu.get_family()
        self.model = cpu.get_model()

        # Below family 0xf the kernel does not run cpu_detect_tlb_amd() at all,
        # so there is nothing to compare against.
        if self.family < 0xF:
            self.cancel(
                f"family {self.family:#x} predates AMD last level TLB detection"
            )

        try:
            max_ext_leaf = read_cpuid(0x80000000)["eax"]
            if max_ext_leaf < 0x80000006:
                self.cancel(
                    "CPUID Fn8000_0006 is not implemented "
                    f"(max extended leaf {max_ext_leaf:#x}), the kernel reports "
                    "no last level TLB sizes"
                )

            self.leaf_06 = read_cpuid(0x80000006)
            self.leaf_05 = read_cpuid(0x80000005)

            # Fn8000_0021 postdates the older families, so treat an absent leaf
            # as the scaling bit being clear.
            if max_ext_leaf >= 0x80000021:
                self.ext_feat2_eax = read_cpuid(0x80000021)["eax"]
            else:
                self.ext_feat2_eax = 0
        except ValueError as err:
            self.cancel(str(err))

        self.scaled = bool(self.ext_feat2_eax & (1 << L2_TLB_SIZE_X32_BIT))
        self.tlb_scale = TLB_SCALE if self.scaled else 1

        self.log.info(
            "family %#x model %#x, AMD Zen %s",
            self.family,
            self.model,
            cpu.get_x86_amd_zen() or "unknown",
        )
        self.log.info(
            "Fn8000_0021_EAX=%#010x Fn8000_0006_EAX=%#010x Fn8000_0006_EBX=%#010x",
            self.ext_feat2_eax,
            self.leaf_06["eax"],
            self.leaf_06["ebx"],
        )
        self.log.info(
            "L2TlbSizeX32 is %s, expecting L2 TLB counts scaled by %dx",
            "set" if self.scaled else "clear",
            self.tlb_scale,
        )

    def expected_entries(self):
        """
        Derive the expected last level TLB entry counts, mirroring the kernel's
        cpu_detect_tlb_amd() selection logic but honouring L2TlbSizeX32.

        A count that falls back to the L1 leaf is deliberately left unscaled,
        since L2TlbSizeX32 only describes the Fn8000_0006 L2 fields.
        """
        eax = self.leaf_06["eax"]
        ebx = self.leaf_06["ebx"]
        mask = L2_ENTRY_MASK
        scale = self.tlb_scale

        expected = {
            "itlb_4k": (ebx & L2_ENTRY_MASK) * scale,
            "dtlb_4k": ((ebx >> 16) & L2_ENTRY_MASK) * scale,
        }

        # K8 has no 2M/4M entries in the L2 TLB, so the kernel reads those
        # counts from the L1 leaf using the narrower field width instead.
        if self.family == 0xF:
            eax = self.leaf_05["eax"]
            mask = L1_ENTRY_MASK
            scale = 1

        l2_itlb_2m = eax & mask
        l2_dtlb_2m = (eax >> 16) & mask

        if l2_dtlb_2m:
            dtlb_2m = l2_dtlb_2m * scale
        else:
            dtlb_2m = (self.leaf_05["eax"] >> 16) & L1_ENTRY_MASK
            self.log.info("L2 dTLB 2M is disabled, falling back to the L1 count")

        if l2_itlb_2m:
            itlb_2m = l2_itlb_2m * scale
        elif self.family == 0x15 and self.model <= 0x1F:
            # Erratum 658
            itlb_2m = 1024
            self.log.info("Applying the family 15h erratum 658 iTLB 2M count")
        else:
            itlb_2m = self.leaf_05["eax"] & L1_ENTRY_MASK
            self.log.info("L2 iTLB 2M is disabled, falling back to the L1 count")

        expected["itlb_2m"] = itlb_2m
        expected["dtlb_2m"] = dtlb_2m

        # A 4M entry consumes two 2M entries.
        expected["itlb_4m"] = itlb_2m >> 1
        expected["dtlb_4m"] = dtlb_2m >> 1

        return expected

    def reported_entries(self):
        """
        Return the last level TLB entry counts the kernel logged at boot.

        journalctl is consulted when the dmesg ring buffer has already wrapped,
        which is common on a long running system.
        """
        for command in ("dmesg", "journalctl -k -b 0 --no-pager"):
            out = process.run(command, ignore_status=True).stdout_text
            itlb = ITLB_RE.findall(out)
            dtlb = DTLB_RE.findall(out)
            if itlb and dtlb:
                self.log.info("Read boot TLB reporting from '%s'", command)
                # Use the most recent match so a journal spanning several boots
                # is still read correctly.
                itlb_4k, itlb_2m, itlb_4m = (int(v) for v in itlb[-1])
                dtlb_4k, dtlb_2m, dtlb_4m, dtlb_1g = (int(v) for v in dtlb[-1])
                return {
                    "itlb_4k": itlb_4k,
                    "itlb_2m": itlb_2m,
                    "itlb_4m": itlb_4m,
                    "dtlb_4k": dtlb_4k,
                    "dtlb_2m": dtlb_2m,
                    "dtlb_4m": dtlb_4m,
                }, dtlb_1g

        self.cancel(
            "Could not find the 'Last level iTLB/dTLB entries' boot messages in "
            "dmesg or journalctl, the kernel log for this boot is unavailable"
        )

    def test_last_level_tlb_reporting(self):
        """Fail when the reported TLB sizes disagree with the CPUID encoding."""
        expected = self.expected_entries()
        reported, reported_1g = self.reported_entries()

        # cpu_detect_tlb_amd() never populates the 1G count on AMD, so it is
        # recorded for information only rather than compared.
        self.log.info("Reported 1GB dTLB entries: %d (not set by the AMD path)",
                      reported_1g)

        for name, want in sorted(expected.items()):
            if want > U16_MAX:
                self.log.warning(
                    "%s expects %d entries, which does not fit the u16 the "
                    "kernel stores it in", name, want
                )

        mismatches = []
        for name, want in sorted(expected.items()):
            got = reported[name]
            if got == want:
                self.log.info("%s: %d entries, as expected", name, want)
                continue

            detail = f"{name}: expected {want}, kernel reported {got}"
            if self.scaled and got and want == got * TLB_SCALE:
                detail += (
                    f" ({TLB_SCALE}x low, the L2TlbSizeX32 scaling was not applied)"
                )
            mismatches.append(detail)
            self.log.error(detail)

        if mismatches:
            self.fail(
                "Last level TLB sizes are misreported with L2TlbSizeX32 "
                f"{'set' if self.scaled else 'clear'}: " + "; ".join(mismatches)
            )
