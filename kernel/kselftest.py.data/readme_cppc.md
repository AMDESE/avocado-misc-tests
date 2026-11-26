AMD CPPC Performance Priority Validation on Venice

Overview
This README describes how to enable and validate the AMD Collaborative Processor Performance Control (CPPC) Performance Priority
feature on Venice platforms. The feature is available in the upstream Linux kernel starting with v7.1. The corresponding unit test
in the amd_pstate_ut module has also been updated to validate this feature and is available starting with v7.3-rc1.

Description
AMD Collaborative Processor Performance Control (CPPC) Performance Priority is a hardware and software feature available on Zen 6 processors and later.
It allows the operating system or userspace to specify different floor performance levels for individual CPUs. The platform firmware considers these
per-CPU floor performance levels when throttling CPUs under power or thermal constraints. The presence of CPPC Performance Priority is indicated by
bit 16 of the EDX register for CPUID leaf 0x80000007.

For additional details, refer to the AMD publication: "AMD64 Collaborative Processor Performance Control (CPPC) Performance Priority," Revision 1.10
Supported Hardware: AMD EPYC 6th Generation processors Family 1Ah (codenamed "Venice")

==== Prerequisites ====
Before validating CPPC Performance Priority, ensure the following requirements are met.

1. Enable CPPC in BIOS
	Enable the CPPC option in the system BIOS.
	Device Manager -> AMD CBS -> NBIO Common Options -> SMU Common Options -> CPPC -> Enabled

2. Enable AMD P-State support in the kernel
	Ensure the following kernel configuration option is enabled:
	CONFIG_X86_AMD_PSTATE=y
	CONFIG_X86_AMD_PSTATE_UT=m

3. Configure the amd_pstate operating mode
	The amd_pstate driver supports active, passive, and guided modes.

	Boot the system with  required mode, add one of the following parameters to the kernel command line:
	amd_pstate=active
	or
	amd_pstate=passive
	or
	amd_pstate=guided

	OR

	The amd_pstate mode can also be changed dynamically.
	For passive mode:
	$ echo passive > /sys/devices/system/cpu/amd_pstate/status
	or
	For guided mode:
	$ echo guided > /sys/devices/system/cpu/amd_pstate/status
	or
	For active mode:
	$ echo active > /sys/devices/system/cpu/amd_pstate/status

	Note:
	Active mode is enabled by default on EPYC servers starting ZEN5.

4. Verify the CPUFreq driver
	Check the currently loaded CPUFreq scaling driver:
	$ cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_driver

==== Validating CPPC Performance Priority ====
	The CPPC Performance Priority feature is validated through the amd_pstate driver.
	Linux kselftests include amd-pstate-ut tests that can be used to validate CPPC Performance Priority on Venice.

	# Run the CPPC Performance Priority validation:
	# cd /home/amd/elves/tests/avocado-misc-tests
	# avocado run kernel/kselftest.py -m kernel/kselftest.py.data/kselftest_cppc_amd.yaml
	root@xxxx:/home/amd/elves/tests/avocado-misc-tests# avocado run kernel/kselftest.py -m kernel/kselftest.py.data/kselftest_cppc_amd.yaml
	Fetching asset from kernel/kselftest.py:kselftest.test
	JOB ID     : 4ffdbe668392a525b916c4d1deb0a5939239430d
	JOB LOG    : /home/amd/elves/results/job-2026-10-23T01.13-4ffdbe6/job.log
	 (1/1) kernel/kselftest.py:kselftest.test;run-component-amd-pstate-basic-tests-c2b3: STARTED
	 (1/1) kernel/kselftest.py:kselftest.test;run-component-amd-pstate-basic-tests-c2b3: PASS (66.15 s)
	RESULTS    : PASS 1 | ERROR 0 | FAIL 0 | SKIP 0 | WARN 0 | INTERRUPT 0 | CANCEL 0
	JOB HTML   : /home/amd/elves/results/job-2026-10-23T01.13-4ffdbe6/results.html
	JOB TIME   : 71.14 s

	# dmesg snippet
	....
	[ 5222.637038] amd_pstate_ut: 1    amd_pstate_ut_acpi_cpc_valid  success!
	[ 5222.637042] amd_pstate_ut: 2    amd_pstate_ut_check_enabled   success!
	[ 5222.646110] amd_pstate_ut: 3    amd_pstate_ut_check_perf      success!
	[ 5222.646135] amd_pstate_ut: 4    amd_pstate_ut_check_freq      success!
	[ 5222.646837] amd_pstate_ut: 5    amd_pstate_ut_epp     success!
	[ 5305.760363] amd_pstate_ut: 6    amd_pstate_ut_check_driver    success!
	[ 5338.584629] amd_pstate_ut: 7    amd_pstate_ut_check_freq_attrs        success!
	[ 5338.584655] amd_pstate_ut: 8    amd_pstate_ut_check_floor_freq        success!
	....

	Note: The test will be pass in case of the kernel that does not contain the CPPC Performance Priority feature.
	But dmesg will not log "[ 5338.584655] amd_pstate_ut: 8    amd_pstate_ut_check_floor_freq        success!"
	This is because amd-pstate-ut tests are common across amd-pstate functionality.

	# Test is cancelled with amd-pstate=disable (acpi-cpufreq) or when CPPC is disabled in the BIOS.

	root@xxxx:~# cd /home/amd/elves/tests/avocado-misc-tests/
	root@xxxx:/home/amd/elves/tests/avocado-misc-tests# avocado run kernel/kselftest.py -m kernel/kselftest.py.data/kselftest_cppc_amd.yaml
	Fetching asset from kernel/kselftest.py:kselftest.test
	JOB ID     : d9794732a78f7c8280e674bf69d71162131cafc1
	JOB LOG    : /home/amd/elves/results/job-2026-10-23T02.19-d979473/job.log
	 (1/1) kernel/kselftest.py:kselftest.test;run-component-amd-pstate-basic-tests-490a: STARTED
	 (1/1) kernel/kselftest.py:kselftest.test;run-component-amd-pstate-basic-tests-490a: CANCEL: kselftests cpufreq tests expected to run using the amd-pstate driver. Check if amd-pstate driver is configured on the system. (0.12 s)
	RESULTS    : PASS 0 | ERROR 0 | FAIL 0 | SKIP 0 | WARN 0 | INTERRUPT 0 | CANCEL 1
	JOB HTML   : /home/amd/elves/results/job-2026-10-23T02.19-d979473/results.html
	JOB TIME   : 2.31 s

Note:
When the frequency mode is amd-pstate-epp, the test case fails with the error
"Test can only run on amd-pstate driver." This will be fixed in a future ELVES release.
