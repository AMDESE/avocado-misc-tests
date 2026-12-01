# FRED Feature Validation Test

## Overview
This test verifies **FRED (Flexible Return and Event Delivery)** enablement on AMD platforms.
This test performs staged checks to ensure the environment supports FRED.

## Validation Workflow
The test runs in the following order:

1. **CPU Vendor**
   - Confirms the system reports `AuthenticAMD`.
   - If not AMD → test is skipped.

2. **CPUID Check**
   - Reads CPUID leaf `0x7`, subleaf `0x1`.
   - Ensures **EAX bit 17** is set.
   - If missing → test is canceled.

3. **Kernel Config**
   - Verifies `CONFIG_X86_FRED=y` in booted kernel config.
   - If not set → test is canceled.

4. **Kernel Command Line**
   - If `fred=off` is present → test is canceled.

5. **Privileges and MSR Driver**
   - Requires root, and loads the `msr` module (`/dev/cpu/*/msr`).
   - If either is unavailable → test is canceled.

6. **Per-CPU Validation**
   - Counts `/proc/cpuinfo` entries; the count must equal the online CPU count.
   - Every online CPU must report the `fred` flag.
   - Every online CPU's `FRED_CONFIG` MSR (`0x1d4`) must be non-zero. The kernel
     writes it on each CPU during FRED initialisation.
   - If no CPU reports `fred`:
     - `fred_default_on=yes` or `fred=on` on the cmdline → test fails.
     - otherwise → test is canceled, since FRED is opt-in on those kernels.
   - Some CPUs without the flag, or with a zero MSR → test fails.
   - CPUs hotplugged during the run, or a `/proc/cpuinfo` count that differs
     from the online CPU count → test errors.

## Parameters
- `fred_default_on` (default `no`): set to `yes` on kernels where FRED is enabled
  by default (v7.1+ or distro backports). With this set, a missing `fred` flag
  on every CPU is a failure rather than a cancel. Defined in `fred.yaml`.

## Usage
Run with Avocado:
```bash
avocado run avocado-misc-tests/cpu/fred.py
```
On a kernel where FRED is enabled by default:
```bash
avocado run avocado-misc-tests/cpu/fred.py -p fred_default_on=yes
```
or `avocado run avocado-misc-tests/cpu/fred.py -m avocado-misc-tests/cpu/fred.py.data/fred.yaml`
after editing the value in the YAML.
