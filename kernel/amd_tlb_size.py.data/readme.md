# AMD Last Level TLB Size Reporting Test

## Overview
This test verifies that the kernel reports last level TLB sizes correctly on AMD
platforms, both where **L2TlbSizeX32** applies and where it does not.

`CPUID Fn8000_0021_EAX[14]` (L2TlbSizeX32) indicates that the L2 TLB entry counts
in `CPUID Fn8000_0006` are encoded as **multiples of 32**. A kernel that reads
those fields verbatim under-reports every last level TLB size by a factor of 32.

The kernel fix for this is available in the upstream Linux kernel starting with v7.4-rc1.

## Coverage across Zen generations

The test derives its expected values from the CPUID bit rather than from a family
or model list, so one test covers every generation:

| Platform | L2TlbSizeX32 | Without the fix | With the fix |
| --- | --- | --- | --- |
| Zen 3, Zen 4 | clear | PASS | PASS |
| Zen 5, Zen 6 | set | FAIL | PASS |

On parts where the bit is clear the raw CPUID encoding is already correct, so the
test validates the unscaled values and passes either way. That makes it a
regression check confirming the fix does not disturb the older parts. On parts
where the bit is set, an unfixed kernel fails with every count exactly 32x low.

## Failure signature
Verified on an EPYC 9996 (family 0x1A, model 0x51, Zen 6) with
`Fn8000_0021_EAX=0x59bfef5f` (bit 14 set), `Fn8000_0006_EAX=0x40802040` and
`Fn8000_0006_EBX=0x60804040`. An unfixed kernel logs the raw field values:

```
Last level iTLB entries: 4KB 64, 2MB 64, 4MB 32
Last level dTLB entries: 4KB 128, 2MB 128, 4MB 64, 1GB 0
```

With the scaling applied the same part should report:

```
Last level iTLB entries: 4KB 2048, 2MB 2048, 4MB 1024
Last level dTLB entries: 4KB 4096, 2MB 4096, 4MB 2048, 1GB 0
```

The test names the factor explicitly in the failure message when a mismatch is
exactly 32x, which distinguishes the missing scaling from any other reporting bug.

## Validation Workflow

1. **CPU Vendor**
   - Confirms the system reports `AuthenticAMD`.
   - If not AMD, the test is skipped.

2. **cpuid availability**
   - Requires the `cpuid` package, installing it if necessary.
   - If unavailable, the test is canceled.

3. **Applicability**
   - Requires family >= 0xf and max extended leaf >= `0x80000006`, which is the
     same gate `cpu_detect_tlb_amd()` uses. Outside it the kernel reports no last
     level TLB sizes, so the test is canceled rather than failed.
   - Reads `Fn8000_0021_EAX[14]` to decide whether the 32x scaling applies. The
     leaf postdates the older families, so an absent leaf is treated as the bit
     being clear.

4. **Expected values**
   - Mirrors the kernel's `cpu_detect_tlb_amd()` selection logic from
     `arch/x86/kernel/cpu/amd.c`, then applies the scaling:
     - 4K counts come from `Fn8000_0006_EBX`, 12-bit fields.
     - 2M counts come from `Fn8000_0006_EAX`, 12-bit fields.
     - A zero L2 count means L2 is disabled, so the kernel falls back to the
       8-bit L1 field in `Fn8000_0005_EAX`. Those fallbacks are left **unscaled**,
       because L2TlbSizeX32 only describes the `Fn8000_0006` L2 fields.
     - 4M counts are derived as `2M >> 1`, since a 4M entry consumes two 2M
       entries.
     - Family 0xf takes its 2M/4M counts from the L1 leaf with the narrower field
       width, and family 0x15 models <= 0x1f use the erratum 658 count of 1024,
       matching the kernel in both cases.

5. **Reported values**
   - Parses the `Last level iTLB entries:` and `Last level dTLB entries:` lines
     emitted by `cpu_detect_tlb()` in `arch/x86/kernel/cpu/common.c`.
   - Reads `dmesg` first, then falls back to `journalctl -k -b 0`, which matters
     on a long uptime system whose ring buffer has already wrapped. If neither
     source has the lines the test is canceled, not failed.

6. **Comparison**
   - Any disagreement between the expected and reported counts fails the test.

## Scope notes

- These TLB counts are only exposed through the boot log. There is no sysfs
  interface for them, so a reboot is required to re-evaluate a kernel change.
- The 1GB dTLB count is logged for information only. `cpu_detect_tlb_amd()` never
  populates `tlb_lld_1g` on AMD, so it always reads 0. Populating it would mean
  reading `CPUID Fn8000_0019`, which is outside the scope of this ticket.
- The kernel stores each count in a `u16`. A 12-bit field at its maximum scaled by
  32 exceeds that range, so the test logs a warning if the expected value would
  not fit, which flags the overflow rather than silently comparing truncated data.

## Usage
Run with Avocado:
```bash
avocado run avocado-misc-tests/cpu/amd_tlb_size.py
```
