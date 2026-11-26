#!/usr/bin/env python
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
# Author: Yazen Ghannam <yazen.ghannam@amd.com>

"""
Validate the APEI corrected error threshold limit support added by:

    commit eeb3f76d73ba ("x86/mce: Save and use APEI corrected threshold
    limit")

Many platforms let the user pick an MCA thresholding limit in the BIOS and
report it through the APEI HEST IA32 Corrected Machine Check entry. Before
this commit the OS-managed limit was always THRESHOLD_MAX (0xFFF) and the
BIOS value was ignored.

The commit adds three pieces (arch/x86/kernel/cpu/mce/threshold.c,
arch/x86/kernel/acpi/apei.c, arch/x86/kernel/cpu/mce/amd.c):

  * arch_apei_enable_cmcff() hands notify.error_threshold_value to
    mce_save_apei_thr_limit(), which stashes it and logs
        "mce: HEST corrected error threshold limit: <N>"
  * get_thr_limit() returns min(<N>, THRESHOLD_MAX), falling back to
    THRESHOLD_MAX when no value was reported (<N> absent or 0)
  * every threshold block is initialised with that limit, and APEI is parsed
    after MCE init so allocate_threshold_blocks() re-runs
    mce_threshold_block_init() to pick it up

Three observable data points are checked:

  1. every threshold_limit sysfs file equals the limit the kernel reported
     through APEI, clamped to THRESHOLD_MAX (the core contract),
  2. the value the kernel logged matches notify.error_threshold_value read
     straight out of /sys/firmware/acpi/tables/HEST, and
  3. a sysfs write still overrides the limit - the APEI value is a default,
     not a lock.

The HEST table and dmesg are read with avocado's process.run(sudo=True),
which adds a non-interactive 'sudo -n' only when the test is not root. setUp
cancels unless the test runs as root or passwordless sudo works. The
threshold_limit sysfs files are world readable and need no privilege at all.

Run this test from a fresh boot. It compares the threshold limit against the
value the kernel established at init, and threshold_limit is writable
(store_threshold_limit()), so anything that changed it at runtime - a previous
test_sysfs_override whose restore did not complete, a tuning script, a manual
echo - makes the comparison report a failure that is not a kernel bug. A
reboot is the only way to put every block back on the APEI-derived default.
The kernel log must also still hold the boot messages for the saved limit to
be readable. A wrapped ring buffer yields CANCEL rather than a false result.
"""

import glob
import os
import re
import struct

from avocado import Test
from avocado.utils import genio, process


# arch/x86/kernel/cpu/mce/amd.c
THRESHOLD_MAX = 0xFFF

MACHINECHECK = '/sys/devices/system/machinecheck'
HEST_TABLE = '/sys/firmware/acpi/tables/HEST'

# mce_save_apei_thr_limit() in arch/x86/kernel/cpu/mce/threshold.c. pr_fmt()
# from mce/internal.h prefixes every message in the directory with "mce: ".
HEST_LIMIT_MSG = 'HEST corrected error threshold limit:'
HEST_LIMIT_RE = re.compile(r'mce: %s\s+([0-9]+)' % HEST_LIMIT_MSG)

# ACPI HEST layout, from include/acpi/actbl1.h. ACPI table structures are
# packed, so these byte sizes and offsets are exact.
ACPI_HDR_LENGTH_OFF = 4                 # acpi_table_header.length
HEST_SOURCE_COUNT_OFF = 36              # acpi_table_hest.error_source_count
HEST_FIRST_SOURCE_OFF = 40

HEST_TYPE_IA32_CORRECTED_CHECK = 1      # ACPI_HEST_TYPE_IA32_CORRECTED_CHECK

# Fixed size of each error source structure, keyed by its type field.
HEST_SOURCE_LEN = {
    0: 40,      # struct acpi_hest_ia_machine_check   (+ error banks)
    1: 48,      # struct acpi_hest_ia_corrected       (+ error banks)
    2: 20,      # struct acpi_hest_ia_nmi
    6: 48,      # struct acpi_hest_aer_root
    7: 44,      # struct acpi_hest_aer
    8: 56,      # struct acpi_hest_aer_bridge
    9: 64,      # struct acpi_hest_generic
    10: 92,     # struct acpi_hest_generic_v2
    11: 48,     # struct acpi_hest_ia_deferred_check  (+ error banks)
}

# Types trailed by num_hardware_banks * struct acpi_hest_ia_error_bank, and
# the offset of that count within the fixed part.
HEST_NUM_BANKS_OFF = {0: 32, 1: 44, 11: 44}
HEST_ERROR_BANK_LEN = 28

# Offsets inside struct acpi_hest_ia_corrected.
CMC_ENABLED_OFF = 7
CMC_ERR_THRESH_VALUE_OFF = 36           # notify.error_threshold_value


class ApeiThrLimit(Test):

    """
    :avocado: tags=ras,amd,mce,apei,threshold,x86_64,privileged
    """

    def setUp(self):
        if 'AuthenticAMD' not in genio.read_file('/proc/cpuinfo'):
            self.cancel("Test is only applicable to AMD processors; "
                        "get_thr_limit() is consumed by mce/amd.c")

        # Privileged calls use process.run(sudo=True), which adds 'sudo -n'
        # only when not root. Check once so that a missing sudo cancels with
        # that reason instead of looking like an empty kernel log.
        if os.geteuid() != 0 and process.run(
                'true', sudo=True, ignore_status=True).exit_status != 0:
            self.cancel("Needs root or passwordless sudo")

        self.threshold_max = self.params.get('threshold_max',
                                             default=THRESHOLD_MAX)
        self.hest_table = self.params.get('hest_table', default=HEST_TABLE)
        self.override_limit = self.params.get('override_limit', default=100)
        # A full sweep visits every threshold block of every CPU, which is
        # thousands of sysfs reads on a large system. Sample CPUs by default.
        # 0 means "every CPU". The sampling is always logged, never silent.
        self.max_cpus = self.params.get('max_cpus', default=8)

    # ---- sysfs helpers -----------------------------------------------------

    @staticmethod
    def _machinecheck_cpus():
        """CPU indices that have a machinecheck<cpu> sysfs dir. This is the
        kernel's own view of MCE-capable online CPUs. No privilege needed."""
        if not os.path.isdir(MACHINECHECK):
            return []
        cpus = []
        for name in os.listdir(MACHINECHECK):
            match = re.match(r'machinecheck(\d+)$', name)
            if match:
                cpus.append(int(match.group(1)))
        return sorted(cpus)

    def _sample_cpus(self):
        """Evenly-spaced sample of MCE-capable CPUs, always including the
        first. Returns (sampled, total) so callers can log the coverage."""
        cpus = self._machinecheck_cpus()
        if not cpus or not self.max_cpus or len(cpus) <= self.max_cpus:
            return cpus, len(cpus)
        step = len(cpus) / float(self.max_cpus)
        sampled = sorted({cpus[min(int(i * step), len(cpus) - 1)]
                          for i in range(self.max_cpus)})
        return sampled, len(cpus)

    def _require_threshold_sysfs(self):
        """Return the threshold_limit paths of the sampled CPUs, or CANCEL.

        The layout built by threshold_create_bank()/allocate_threshold_blocks()
        is machinecheck<cpu>/<bank name>/<block name>/threshold_limit. Both
        names come from get_name(), so neither can be hardcoded.

        Avocado runs each test_* method independently, so every sysfs-based
        sub-test goes through this precondition - an unsupported system reports
        CANCEL consistently instead of a vacuous PASS.
        """
        if not os.path.isdir(MACHINECHECK):
            self.cancel("%s is missing; CONFIG_X86_MCE is not enabled"
                        % MACHINECHECK)

        cpus, total = self._sample_cpus()
        if not cpus:
            self.cancel("No MCE-capable CPUs found under %s" % MACHINECHECK)
        if len(cpus) != total:
            self.log.info("Sampling %d of %d MCE-capable CPUs (set max_cpus=0 "
                          "to check every CPU): %s", len(cpus), total,
                          ', '.join(str(c) for c in cpus))
        else:
            self.log.info("Checking all %d MCE-capable CPUs", total)

        files = []
        for cpu in cpus:
            files.extend(sorted(glob.glob(
                os.path.join(MACHINECHECK, 'machinecheck%d' % cpu,
                             '*', '*', 'threshold_limit'))))
        if not files:
            self.cancel("No threshold block directories under %s; MCA "
                        "thresholding is unavailable (CONFIG_X86_MCE_AMD / "
                        "CONFIG_X86_MCE_THRESHOLD)" % MACHINECHECK)
        return files

    @staticmethod
    def _read_limit(path):
        return int(genio.read_file(path).strip())

    @staticmethod
    def _write_limit(path, value):
        """Write threshold_limit as root. Returns False when the write is not
        permitted. Never prompts. The redirect runs inside the privileged
        shell, because sudo=True with shell=True would only elevate the
        first command of a pipeline."""
        cmd = "sh -c 'echo %u > %s'" % (value, path)
        result = process.run(cmd, sudo=True, ignore_status=True)
        return result.exit_status == 0

    # ---- kernel log helpers ------------------------------------------------

    @staticmethod
    def _dmesg():
        """The kernel log as text, read as root. verbose=False keeps avocado
        from copying the whole log into the test's debug.log."""
        result = process.run('dmesg', sudo=True, ignore_status=True,
                             verbose=False)
        return result.stdout.decode('utf-8', 'replace')

    def _apei_limit_from_dmesg(self):
        """The limit the kernel saved from APEI, or None if it never logged
        one. arch_apei_enable_cmcff() is called for each HEST CMC entry, so
        the last logged value is the one that survives."""
        lines = [line for line in self._dmesg().splitlines()
                 if HEST_LIMIT_MSG in line]
        values = [int(m) for line in lines
                  for m in HEST_LIMIT_RE.findall(line)]
        if not values:
            return None
        for line in lines:
            self.log.info("Kernel log: %s", line.strip())
        if len(values) > 1:
            self.log.info("%d HEST corrected error threshold limits logged; "
                          "the last one (%u) is the value in effect",
                          len(values), values[-1])
        return values[-1]

    def _dmesg_has_boot(self):
        """True if the kernel log still holds the boot banner, i.e. early boot
        messages have not been overwritten by ring-buffer wrap."""
        return 'Linux version' in self._dmesg()

    @staticmethod
    def _cmdline_has(param):
        """True if param is on the kernel command line, bare or as
        param=value."""
        for token in genio.read_file('/proc/cmdline').split():
            if token == param or token.startswith(param + '='):
                return True
        return False

    def _cmcff_disabled(self):
        """True if acpi_disable_cmcff was passed on the kernel command line,
        in which case hest_parse_cmc() never reaches the arch hook."""
        return self._cmdline_has('acpi_disable_cmcff')

    def _hest_disabled(self):
        """True if hest_disable was passed on the kernel command line, in
        which case acpi_hest_init() returns before walking the table. The raw
        table is still readable, so it must not be taken as a missed limit."""
        return self._cmdline_has('hest_disable')

    # ---- HEST helpers ------------------------------------------------------

    def _read_hest(self):
        """Raw HEST bytes, or None when the table is absent or unreadable.
        /sys/firmware/acpi/tables/ is root-only, hence sudo=True."""
        result = process.run("cat %s" % self.hest_table, sudo=True,
                             ignore_status=True)
        if result.exit_status != 0 or not result.stdout:
            return None
        return result.stdout

    @staticmethod
    def _parse_hest_cmc(blob):
        """Walk the HEST error sources and return (limit, cmc_seen), where
        limit is the corrected error threshold limit the kernel would save.

        This mirrors hest_parse_cmc() and arch_apei_enable_cmcff(): each
        enabled IA32 Corrected Machine Check entry overwrites the saved value,
        and the first disabled one ends the walk (arch_apei_enable_cmcff()
        returns 0 there, hest_parse_cmc() returns the inverse, and
        apei_hest_parse() stops on any non-zero return). limit is None when
        no enabled CMC entry was reached.

        Raises ValueError if the table cannot be walked safely, so callers can
        cancel rather than report a bogus value.
        """
        if len(blob) < HEST_FIRST_SOURCE_OFF:
            raise ValueError("table is shorter than the HEST header")

        table_len = struct.unpack_from('<I', blob, ACPI_HDR_LENGTH_OFF)[0]
        if table_len > len(blob):
            raise ValueError("header claims %d bytes but only %d were read"
                             % (table_len, len(blob)))
        count = struct.unpack_from('<I', blob, HEST_SOURCE_COUNT_OFF)[0]

        limit, cmc_seen, off = None, 0, HEST_FIRST_SOURCE_OFF
        for _ in range(count):
            if off + 4 > table_len:
                raise ValueError("error source list truncated at offset %d"
                                 % off)
            stype = struct.unpack_from('<H', blob, off)[0]
            if stype not in HEST_SOURCE_LEN:
                raise ValueError("unknown error source type %d at offset %d"
                                 % (stype, off))

            size = HEST_SOURCE_LEN[stype]
            if off + size > table_len:
                raise ValueError("error source type %d at offset %d overruns "
                                 "the table" % (stype, off))
            if stype in HEST_NUM_BANKS_OFF:
                banks = struct.unpack_from(
                    '<B', blob, off + HEST_NUM_BANKS_OFF[stype])[0]
                size += banks * HEST_ERROR_BANK_LEN
                if off + size > table_len:
                    raise ValueError("error banks of the source at offset %d "
                                     "overrun the table" % off)

            if stype == HEST_TYPE_IA32_CORRECTED_CHECK:
                cmc_seen += 1
                if not struct.unpack_from('<B', blob,
                                          off + CMC_ENABLED_OFF)[0]:
                    break
                limit = struct.unpack_from(
                    '<I', blob, off + CMC_ERR_THRESH_VALUE_OFF)[0]

            off += size

        return limit, cmc_seen

    def _hest_limit(self):
        """(limit, cmc_seen) from the raw HEST, or None when the table cannot
        be read or walked. Never fails - this is a corroborating source."""
        blob = self._read_hest()
        if blob is None:
            self.log.info("%s not readable; skipping the HEST cross-check",
                          self.hest_table)
            return None
        try:
            return self._parse_hest_cmc(blob)
        except ValueError as err:
            self.log.warning("Could not walk HEST: %s", err)
            return None

    def _expected_limit(self, apei):
        """get_thr_limit(): min(apei, THRESHOLD_MAX), or THRESHOLD_MAX when
        APEI reported nothing or zero."""
        if not apei:
            return self.threshold_max
        return min(apei, self.threshold_max)

    # ---- tests -------------------------------------------------------------

    def test_threshold_limit_matches_apei(self):
        """
        The core contract of commit eeb3f76d73ba: every threshold block comes
        up with threshold_limit == min(APEI limit, THRESHOLD_MAX), and with
        THRESHOLD_MAX when APEI reported no usable limit.

        Needs no error injection and no privilege beyond dmesg.

        Run from a fresh boot: this reads the boot-time limit back out of
        sysfs, where it can also be overwritten at runtime, so a block left
        modified by anything else reports a failure that is not a kernel bug.
        """
        files = self._require_threshold_sysfs()
        apei = self._apei_limit_from_dmesg()

        if apei is None:
            self._require_no_apei_limit_expected()
            self.log.info("No APEI threshold limit reported; expecting the "
                          "THRESHOLD_MAX fallback")
        elif apei == 0:
            self.log.info("APEI reported a threshold limit of 0; the kernel "
                          "falls back to THRESHOLD_MAX")
        elif apei > self.threshold_max:
            self.log.info("APEI threshold limit %u exceeds THRESHOLD_MAX; "
                          "expecting it clamped to %u", apei,
                          self.threshold_max)

        expected = self._expected_limit(apei)

        mismatches = []
        checked = 0
        for path in files:
            try:
                value = self._read_limit(path)
            except (IOError, OSError, ValueError) as err:
                self.log.warning("%s: unreadable (%s)", path, err)
                continue
            checked += 1
            if value != expected:
                mismatches.append("%s = %u" % (path, value))

        if not checked:
            self.cancel("None of the %d threshold_limit file(s) could be "
                        "read. Nothing was checked." % len(files))

        if mismatches:
            shown = '; '.join(mismatches[:10])
            if len(mismatches) > 10:
                shown += "; ... (%d more)" % (len(mismatches) - 10)
            self.fail("threshold_limit != %u on %d of %d block(s): %s"
                      % (expected, len(mismatches), checked, shown))

        self.log.info("All %d checked threshold block(s) report "
                      "threshold_limit=%u (%d unreadable)", checked, expected,
                      len(files) - checked)

    def test_hest_limit_matches_kernel(self):
        """
        Cross-check the value the kernel logged against
        notify.error_threshold_value read straight out of the HEST.

        This is the independent half of the contract: it catches the kernel
        picking up the wrong field, which the sysfs check alone cannot see.
        """
        if self._hest_disabled():
            self.cancel("hest_disable is set on the kernel command line. "
                        "HEST is never parsed, so no APEI limit is saved")
        if self._cmcff_disabled():
            self.cancel("acpi_disable_cmcff is set on the kernel command "
                        "line; HEST CMC entries are never handed to the arch "
                        "hook, so no APEI limit is saved")

        blob = self._read_hest()
        if blob is None:
            self.cancel("%s is absent or not readable. The platform provides "
                        "no HEST" % self.hest_table)
        try:
            limit, cmc_seen = self._parse_hest_cmc(blob)
        except ValueError as err:
            self.cancel("Could not walk HEST (%s); the cross-check is "
                        "inconclusive" % err)

        if not cmc_seen:
            self.cancel("HEST has no IA32 Corrected Machine Check error "
                        "source; this platform reports no APEI threshold "
                        "limit")
        if limit is None:
            self.cancel("The first HEST corrected machine check entry is "
                        "disabled, which ends the kernel's walk. No threshold "
                        "limit is saved")

        self.log.info("HEST: %d corrected machine check entry(ies), effective "
                      "notify.error_threshold_value=%u", cmc_seen, limit)

        logged = self._apei_limit_from_dmesg()
        if logged is None:
            if not self._dmesg_has_boot():
                self.cancel("The kernel log no longer contains boot messages, "
                            "so the saved limit cannot be read back - "
                            "inconclusive. Re-run after a fresh boot.")
            self.fail("HEST advertises an enabled corrected machine check "
                      "entry with error_threshold_value=%u, but the kernel "
                      "never logged '%s' - the APEI limit was not saved"
                      % (limit, HEST_LIMIT_MSG))

        if logged != limit:
            self.fail("Kernel saved an APEI threshold limit of %u but HEST "
                      "reports error_threshold_value=%u" % (logged, limit))

        self.log.info("Kernel-saved limit matches HEST "
                      "error_threshold_value=%u", limit)

    def test_sysfs_override(self):
        """
        The APEI value is a default, not a lock: a sysfs write must still
        change threshold_limit, and the original value must be restorable.

        Only one block is touched, and it is restored before the test ends.
        """
        files = self._require_threshold_sysfs()
        path = files[0]
        original = self._read_limit(path)

        # store_threshold_limit() clamps writes to [1, THRESHOLD_MAX], so a
        # value outside that range would not read back as written.
        new = self.override_limit
        if new < 1 or new > self.threshold_max:
            self.cancel("override_limit %u is outside the kernel's [1, %u] "
                        "clamp" % (new, self.threshold_max))
        if new == original:
            new = original - 1 if original > 1 else original + 1

        self.log.info("Overriding %s: %u -> %u", path, original, new)
        if not self._write_limit(path, new):
            self.cancel("Cannot write %s as root. The threshold limit "
                        "could not be overridden" % path)

        try:
            readback = self._read_limit(path)
            if readback != new:
                self.fail("Wrote threshold_limit=%u to %s but read back %u"
                          % (new, path, readback))
            self.log.info("Override accepted: threshold_limit=%u", readback)
        finally:
            self._write_limit(path, original)

        restored = self._read_limit(path)
        if restored != original:
            self.fail("Failed to restore %s: expected %u, got %u. Other "
                      "sub-tests compare against the APEI limit and will "
                      "fail until the system is rebooted."
                      % (path, original, restored))
        self.log.info("Restored %s to %u", path, original)

    # ---- helper used when the kernel logged no APEI limit ------------------

    def _require_no_apei_limit_expected(self):
        """Called when dmesg has no saved-limit message. Distinguish "the
        platform advertises none" from "the kernel failed to pick one up"."""
        if not self._dmesg_has_boot():
            self.cancel("No '%s' message and the kernel log no longer "
                        "contains boot messages - inconclusive. Re-run after "
                        "a fresh boot." % HEST_LIMIT_MSG)

        if self._hest_disabled():
            self.log.info("hest_disable is set. HEST is not parsed, so no "
                          "APEI limit is expected")
            return
        if self._cmcff_disabled():
            self.log.info("acpi_disable_cmcff is set; HEST CMC entries are "
                          "not parsed, so no APEI limit is expected")
            return

        parsed = self._hest_limit()
        if parsed is None:
            return
        limit, cmc_seen = parsed
        if limit is None:
            self.log.info("The walk reached no enabled corrected machine "
                          "check entry (%d seen). No APEI limit is expected",
                          cmc_seen)
            return

        self.fail("HEST advertises an enabled corrected machine check entry "
                  "with error_threshold_value=%u, but the kernel never logged "
                  "'%s' - the APEI limit was not saved (kernel missing commit "
                  "eeb3f76d73ba?)" % (limit, HEST_LIMIT_MSG))
