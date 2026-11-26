# AMD MCA tests

This directory holds AMD Machine Check Architecture (MCA) tests, most of them
specific to Scalable MCA (SMCA):

* `smca_bank_types.py` - bank-type recognition, sysfs naming and decode across
  every known bank type (see below).
* `smca_thr_interrupt.py` - SMCA Corrected Error Interrupt support
  (see "SMCA Corrected Error Interrupt test" below).
* `apei_thr_limit.py` - the MCA thresholding limit reported by the BIOS through
  APEI (see "APEI corrected error threshold limit test" below).

# AMD SMCA bank types test

`smca_bank_types.py` validates the kernel's Scalable MCA (SMCA) bank-type
handling across **every known bank type** - the full `smca_hwid_mcatypes[]` /
`smca_names[]` tables (`arch/x86/kernel/cpu/mce/amd.c`) and `smca_long_names[]`
(`drivers/edac/mce_amd.c`). This supersedes the earlier new-bank-types-only test
and covers, among others, the types added by commit `b90d398138ab`
("x86/mce, EDAC/mce_amd: Add new SMCA bank types").

## What it checks

An SMCA bank is identified at boot by reading its `MCA_IPID` MSR and matching the
`(HWID, McaType)` tuple against `smca_hwid_mcatypes[]`. A recognised bank gets a
**short name** (its threshold sysfs directory) and a **long name** (printed by
the EDAC decoder). An unrecognised bank instead appears as `th_bank_<N>` and is
not decoded.

The suite is a collection of sub-tests:

* `test_machinecheck_sysfs_exists` - foundational check that runs first: the
  `/sys/devices/system/machinecheck/` base and per-CPU `machinecheck<cpu>` dirs
  must exist (FAIL if missing). The per-bank threshold directories depend on
  `CONFIG_X86_MCE_THRESHOLD`, so their absence is a CANCEL (not applicable).
* `test_no_unrecognized_banks` - fails if any populated MCA bank is exposed as a
  `th_bank_<N>` directory. Portable; runs on any SMCA system.
* `test_bank_sysfs_names` - detects every known bank type present from its
  threshold sysfs directory name and verifies the expected short name. Reports
  coverage (which known types were / were not seen). When MSRs are readable
  (root or passwordless sudo) it additionally performs the authoritative
  `(HWID,McaType) -> name` cross-check against each bank's `MCA_IPID`.
* `test_bank_decode` - software-injects a corrected error into each present known
  bank via `/sys/kernel/debug/mce-inject` and confirms the decoder prints the
  expected long name (e.g. `MPRAS Unit Ext. Error Code:`) in `dmesg`. Types with
  no kernel long name (`ma_llc`, `usr_cp`, `usr_dp`) and `reserved` are skipped.

Note on dependencies: Avocado runs each `test_*` method independently, with no
inter-method ordering or skip-on-failure. To avoid a dependent test passing
vacuously when the interface is absent, the sysfs-based tests share a
`_require_threshold_sysfs()` precondition that CANCELs when no threshold bank
directories exist - so an unsupported system reports CANCEL consistently rather
than a misleading PASS.

## Requirements

* AMD EPYC / Ryzen with `X86_FEATURE_SMCA` (`smca` in `/proc/cpuinfo` flags).
* The avocado process does **not** need to run as root: privileged operations
  (MSR reads via `dd` on `/dev/cpu/*/msr`, debugfs/`/dev/kmsg` writes via `tee`,
  `dmesg`) are performed through non-interactive `sudo -n`, which **never
  prompts**. The sysfs existence/naming checks invoke no sudo at all (MSR access
  is probed lazily). With **passwordless sudo** the MSR cross-check and decode
  test run; without it those steps degrade cleanly to a skip/CANCEL. Running the
  whole job as root also works.
* No extra userspace package is required: MSRs are read from `/dev/cpu/*/msr`
  with coreutils `dd`. Only the kernel `msr` driver is needed; it is loaded
  automatically via `sudo -n modprobe msr`.
* Kernel config: `CONFIG_X86_MSR` (MSR cross-check / decode), `CONFIG_X86_MCE_AMD`,
  `CONFIG_EDAC_DECODE_MCE` (mce_amd decoder), and `CONFIG_X86_MCE_INJECT` for the
  decode sub-test.
* `debugfs` mounted at `/sys/kernel/debug` (for the decode sub-test).

## Inputs (`smca_bank_types.py.data/smca_bank_types.yaml`)

* `smca_banks` - the full `(HWID, McaType) -> sysfs/long name` table, one row per
  tuple. `longname: null` marks types with no kernel decode long name (`ma_llc`,
  `usr_cp`, `usr_dp`) or the special `reserved` type; decode is skipped for them.
  Update this list as bank types are added/changed upstream. The `.py` carries an
  identical default, so the test runs without `-m`.
* `status` - `MCi_STATUS` value used for the decode-only injection (default `0x0`;
  the injector sets the `VAL` bit automatically).

## Coverage note

`decode_smca_error()` uses the boot-cached hardware bank type, not the injected
IPID, so a type's long name and the decode check are only exercised on hardware
that physically implements that bank. Bank types absent from the system under
test are reported (logged), not failed - a given part exercises the subset of
the full table that it implements.

## Running

```bash
# whole suite (sysfs checks unprivileged; MSR/decode use passwordless sudo):
avocado run --max-parallel-tasks=1 ras/amd/smca_bank_types.py \
    -m ras/amd/smca_bank_types.py.data/smca_bank_types.yaml

# a single sub-test:
avocado run "ras/amd/smca_bank_types.py:SmcaBankTypes.test_bank_sysfs_names"
```

## Note
SMCA bank-type coverage may vary on AMD EYPC server platforms due to bank availability differences across processor models.
Some bank-type tests may cancell because the corresponding SMCA banks are not present on the system. Since bank availability
is hardware-dependent, certain banks may exist on some AMD EPYC servers while being unavailable on others. As a result, tests
associated with unavailable banks are cancelled.

---

# SMCA Corrected Error Interrupt test

`smca_thr_interrupt.py` validates commit `4efaec6e16c2`
("x86/mce/amd: Support SMCA Corrected Error Interrupt").

On Scalable MCA systems the platform may manage the MCA thresholding limit and
send the MCA Thresholding interrupt to the OS. `smca_configure()` implements the
handshake with two `MCA_CONFIG` bits:

| Bit | Name | Direction | Meaning |
|-----|------|-----------|---------|
| 10 | `IntPresent` | platform -> OS | bank can send the interrupt without OS-initialized thresholding |
| 40 | `IntEn` | OS -> platform | the OS is ready to handle it |

The kernel sets `IntEn` (and adds the bank to `thr_intr_banks`) for every bank
advertising `IntPresent`, provided the threshold vector was installed in the
APIC LVT (`thr_intr_en`, from `smca_enable_interrupt_vectors()`).

## Sub-tests

* `test_config_int_enabled` - the primary, deterministic check, requiring no
  error injection: for every sampled CPU and bank, `IntPresent` set implies
  `IntEn` set. Reports how many banks advertise `IntPresent`; CANCELs if none do
  (the platform does not use platform-managed thresholding). Banks with `IntEn`
  set but `IntPresent` clear are logged as platform-preset, not failed - the
  kernel never creates that combination.
* `test_apic_lvt_vector_assigned` - corroborating boot evidence that the
  threshold vector (`THRESHOLD_APIC_VECTOR`, `0xf9`) was assigned an APIC LVT
  offset, logged by `reserve_eilvt_offset()` as
  `LVT offset <N> assigned for vector 0xf9`. Since the kernel only sets `IntEn`
  when that vector was installed, the message and the MSR state must agree:
  banks advertising `IntPresent` with no such message is a FAIL. If the kernel
  log no longer contains boot messages (ring buffer wrapped) the result is
  CANCEL (inconclusive) rather than a false failure.

## Requirements

* AMD with `smca` **and `succor`** in `/proc/cpuinfo` flags - `thr_intr_en` is
  never set without SUCCOR, so the feature would be inapplicable.
* `CONFIG_X86_MSR` (MSR reads), `CONFIG_X86_MCE_AMD`, `CONFIG_X86_MCE_THRESHOLD`.
* Passwordless sudo (or root). MSRs are read with `sudo -n dd` on
  `/dev/cpu/*/msr` - no `msr-tools` needed; `dmesg` also runs under `sudo -n`.

## Inputs (`smca_thr_interrupt.py.data/smca_thr_interrupt.yaml`)

* `int_present_bit` / `int_en_bit` - MCA_CONFIG bit positions (10 / 40).
* `threshold_vector` - `THRESHOLD_APIC_VECTOR` (`0xf9`), used to match the boot
  message.
* `max_cpus` - number of MCE-capable CPUs to sample for the per-CPU/per-bank MSR
  sweep (default 8; `0` = every CPU). A full sweep is one MSR read per bank per
  CPU, i.e. tens of thousands of reads on a 1000+ CPU system. Sampling is always
  reported in the log, never silent.

## Limitations

`thr_intr_banks` is kernel-internal and not exposed to userspace, so it cannot
be asserted directly. The platform actually *sending* the interrupt when its
threshold is reached cannot be forced from the OS either; validating that path
requires firmware-side stimulus.

## Running

```bash
avocado run --max-parallel-tasks=1 ras/amd/smca_thr_interrupt.py \
    -m ras/amd/smca_thr_interrupt.py.data/smca_thr_interrupt.yaml
```

---

# APEI corrected error threshold limit test

`apei_thr_limit.py` validates commit `eeb3f76d73ba`
("x86/mce: Save and use APEI corrected threshold limit").

> **Run this test from a fresh boot.** It checks the threshold limit the
> kernel established at init, read back from `threshold_limit` in sysfs -
> which `store_threshold_limit()` also makes writable at runtime. Anything
> that changed a block since boot (a previous `test_sysfs_override` whose
> restore did not complete, a tuning script, a manual `echo`) makes the
> comparison report a failure that is not a kernel bug. A reboot is the only
> way to put every block back on the APEI-derived default. A fresh boot also
> guarantees the kernel log still holds the message carrying the saved limit.

The MCA thresholding limit is a policy decision, and many platforms let the
user pick one in the BIOS. That value is reported through the APEI HEST IA32
Corrected Machine Check entry (`notify.error_threshold_value`). Before this
commit the OS-managed limit was always `THRESHOLD_MAX` (`0xFFF`) and the BIOS
value was ignored.

The kernel side has three pieces:

| File | Change |
|------|--------|
| `arch/x86/kernel/acpi/apei.c` | `arch_apei_enable_cmcff()` passes `notify.error_threshold_value` to `mce_save_apei_thr_limit()` |
| `arch/x86/kernel/cpu/mce/threshold.c` | stores it and logs `mce: HEST corrected error threshold limit: <N>` |
| `arch/x86/kernel/cpu/mce/amd.c` | `get_thr_limit()` returns `min(<N>, THRESHOLD_MAX)`, falling back to `THRESHOLD_MAX` when `<N>` is absent or `0` |

APEI is parsed *after* MCE is initialized, so `allocate_threshold_blocks()`
also calls `mce_threshold_block_init()` to reprogram each block with the
limit that APEI reported.

## Sub-tests

* `test_threshold_limit_matches_apei` - the core contract. Every
  `threshold_limit` file under
  `machinecheck<cpu>/<bank>/<block>/` must equal
  `min(<APEI limit>, THRESHOLD_MAX)`, or `THRESHOLD_MAX` when the kernel
  reported no usable limit. Needs no error injection. If no limit was logged
  the test consults the raw HEST before concluding: an *enabled* corrected
  machine check entry with no corresponding kernel message is a FAIL (the
  value was not picked up), while no entry at all simply means the fallback
  applies.
* `test_hest_limit_matches_kernel` - the independent half. Walks
  `/sys/firmware/acpi/tables/HEST` directly and compares
  `notify.error_threshold_value` with the value the kernel logged. The walk
  mirrors `hest_parse_cmc()`/`arch_apei_enable_cmcff()`: each enabled CMC entry
  overwrites the saved value and the first *disabled* one ends the walk. This
  catches the kernel reading the wrong field, which the sysfs check alone
  cannot see. Any difficulty reading or walking the table is a CANCEL, never a
  FAIL.
* `test_sysfs_override` - the APEI value is a default, not a lock: writing
  `threshold_limit` must still change it. One block is modified and restored;
  a failed restore is reported as a FAIL because the other sub-tests compare
  against the APEI limit.

## Requirements

* AMD processor. `mce_save_apei_thr_limit()` is generic, but `get_thr_limit()`
  is consumed by `arch/x86/kernel/cpu/mce/amd.c`.
* `CONFIG_X86_MCE_AMD`, `CONFIG_X86_MCE_THRESHOLD`, `CONFIG_ACPI_APEI`.
* A platform HEST with an IA32 Corrected Machine Check entry. Without one the
  APEI-specific sub-test CANCELs and the core sub-test verifies the
  `THRESHOLD_MAX` fallback.
* Root or passwordless sudo, checked once in `setUp`. It is needed for
  `dmesg`, for reading the raw HEST (`/sys/firmware/acpi/tables/` is
  root-only) and for the sysfs override. Privileged calls use avocado's
  `process.run(sudo=True)`, which adds `sudo -n` only when not root. The
  `threshold_limit` files themselves are world readable.
* `acpi_disable_cmcff` must **not** be on the kernel command line; with it the
  HEST CMC entries never reach the arch hook. The test detects this and
  cancels or adjusts its expectation rather than failing.
* The same holds for `hest_disable`, which stops `acpi_hest_init()` before it
  walks the table. The raw HEST is still readable then, so the test checks
  the command line rather than reporting a missed limit.

## Inputs (`apei_thr_limit.py.data/apei_thr_limit.yaml`)

* `threshold_max` - `THRESHOLD_MAX` (`0xFFF`), the clamp applied by
  `get_thr_limit()` and by `store_threshold_limit()`.
* `hest_table` - path to the raw ACPI HEST.
* `override_limit` - value written by `test_sysfs_override` (default `100`).
  Must be within `[1, threshold_max]`; a value equal to the current limit is
  nudged so the write is observable.
* `max_cpus` - number of MCE-capable CPUs to sample (default 8; `0` = every
  CPU). Every CPU exposes one `threshold_limit` file per threshold block, so a
  full sweep is thousands of sysfs reads on a large system. Sampling is always
  reported in the log, never silent.

## Limitations

* The saved limit is kernel-internal; the only userspace view of the value the
  kernel took from APEI is the boot message. If the log ring buffer has wrapped
  past boot, the affected sub-tests CANCEL (inconclusive) rather than fail.
* The test compares against the **boot-time** limit, so it must run on a
  system whose `threshold_limit` files have not been written since boot - see
  the fresh-boot note at the top of this section. `test_sysfs_override`
  restores what it changes and fails loudly if the restore does not take, but
  Avocado gives no ordering guarantee between sub-tests, so reboot before
  re-running after any such failure.
* HEST is walked with fixed error-source sizes taken from
  `include/acpi/actbl1.h`. An error source type newer than that table ends the
  walk with a CANCEL rather than a wrong answer.

## Running

```bash
avocado run --max-parallel-tasks=1 ras/amd/apei_thr_limit.py \
    -m ras/amd/apei_thr_limit.py.data/apei_thr_limit.yaml

# the core contract only, on every CPU:
avocado run "ras/amd/apei_thr_limit.py:ApeiThrLimit.\
test_threshold_limit_matches_apei" -p max_cpus=0
```
