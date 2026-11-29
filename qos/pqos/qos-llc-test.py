#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2025 Advanced Micro Devices, Inc.
# @Author(s): Kalpana Shetty <Kalpana.Shetty@amd.com>
#             Babu Moger <Babu.Moger@amd.com>
# @Module Name: qos-llc-test.py
# @Description: Detect L3 Cache Alloaction and check if able to set up allocation COS and test reset COS
# @History:  Created Jan 10 2025 - Created

import re
import subprocess
import time
import math
import os.path
import avocado
from avocado import Test
from lib.qos_common import *
from lib.qos_resctrllib import ResctrlSchemata

def _l3ca_clos0_mask_ff(stdout):
    """Match pqos L3CA CLOS/COS0 mask lines (legacy and Core Complex* formats)."""
    return bool(re.search(r"L3CA\s+CL?OS0\s*=>\s+MASK\s+0xff", stdout, re.I))

class Pqos(Test):

    def setUp(self):
        comm = CommonLib()
        if (comm.install_preq() == -1):
            self.cancel("Unsupported distro")

    ## PQOS - L3 CAT Detection
    #
    #  Objective:
    #  Verify L3 CAT capability is detected on platform
    #
    #  Instruction:
    #  CommonLib.Run "pqos -I -s -v" to print capabilities and configuration in verbose
    #  mode
    #
    #  Result:
    #  Observe "L3CA capability detected" in output
    @avocado.skipIf(not(os.path.exists("/sys/fs/resctrl")), 'Skipping test, No support for QOS')
    def test_pqos_l3cat_detection(self):
        self.log.info("Starting QoS LLC tests using PQOS command line utility")
        self.log.info("Executing pqos -s -v to detect LLC capability")
        ResctrlSchemata().umount()
        os.environ['LD_LIBRARY_PATH'] = '/usr/local/lib'
        (exitstatus, stdout, _) = CommonLib.Run(["pqos -I -s -v"])
        assert exitstatus == 0
        self.log.info(stdout)
        assert "L3CA capability detected" in stdout

    ## PQOS - L3 CAT Set COS definition
    #
    #  Objective:
    #  Able to set up allocation COS
    #
    #  Instruction:
    #  1. CommonLib.Run the "pqos -e 'llc:0=0xff;" to set COS bitmask.
    #  2. Verify values with "pqos -s"
    #
    #  Result:
    #  1. Observe in output
    #     L3CA COS0 => MASK 0xff
    #     Allocation configuration altered.
    #  2. L3CA COS0 MASK for socket 0 is set to 0xff
    @avocado.skipIf(not(os.path.exists("/sys/fs/resctrl")), 'Skipping test, No support for QOS')
    def test_pqos_l3cat_setup(self):
        self.log.info("Run the pqos -e llc:0=0xff to set COS bitmask")
        os.environ['LD_LIBRARY_PATH'] = '/usr/local/lib'
        (exitstatus, stdout, _) = CommonLib.Run(["pqos -e llc:0=0xff;"])
        assert exitstatus == 0
        assert _l3ca_clos0_mask_ff(stdout)
        self.log.info(stdout)
        assert "Allocation configuration altered" in stdout

        (exitstatus, stdout, _) = CommonLib.Run(["pqos -s"])
        assert exitstatus == 0
        assert _l3ca_clos0_mask_ff(stdout)

    ## PQOS - L3 CAT verify allocation using memtester
    #
    #  Objective:
    #  Execute memtester for a while and verify CAT allocation
    #
    #  Instruction:
    #  1. CommonLib.Run the "taskset -c 0 memtester 100M > /dev/tmp &" to run memtester
    #  2. Monitor the cache occupancy for 2minutes "pqos -m llc:0 -t 120 -u text -o pqmon_llc.txt"
    #
    #  Result:
    #  Observe in output file
    #    - llc should reach half of L3 cache on the system
    def test_pqos_llc_monitor(self):
        log_file = os.path.join(self.outputdir,"qos-llc.txt")
        def get_llc(core):
            samples = []
            with open(log_file, 'r') as pqos_log:

                for line in pqos_log:
                    fields = line.split()
                    if len(fields) < 4 or not fields[0].isnumeric():
                        continue
                    if int(fields[0]) != int(core):
                        continue
                    samples.append(float(fields[3]))
            if not samples:
                return 0.0
            samples.sort()
            # L3 CAT limits cache ways, not a hard KB ceiling, so a single
            # sample can sit above the allocated half of the cache. Use the
            # 95th percentile so that spike does not fail the check.
            rank = max(0, math.ceil(0.95 * len(samples)) - 1)
            return samples[rank]

        #command = "taskset -c 0 ./memtester-4.5.1/memtester 100M"
        command = "taskset -c 0 memtester 100M"
        # memtester prints progress all the time. Nobody reads a PIPE here, so
        # once the pipe buffer is full memtester blocks in write(), stops
        # touching its buffer and the LLC occupancy decays (on a 128 MB L3 it
        # stays near 40 MB instead of the allocated 64 MB). Discard the output
        # and stop memtester when the measurement is done.
        memtester = subprocess.Popen(command.split(), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)

        logging.info("Monitoring LLC through PQOS. Execute pqos -m llc:0-5")
        logging.info("Check %s for output of the PQOS monitoring" %log_file)
        os.environ['LD_LIBRARY_PATH'] = '/usr/local/lib'
        try:
            (exitcode, _, _) = CommonLib.Run("pqos -m llc:0 -t 120 -u text -o %s" %log_file)
        finally:
            memtester.terminate()
            memtester.wait()
        assert exitcode == 0
        (_, stdout, _) = CommonLib.Run(["cat /sys/devices/system/cpu/cpu0/cache/index3/size|awk -F'[^0-9]*' '{print $1}'"])
        half_cache = float(stdout) / 2

        llc = get_llc(0)
        logging.info("LLC occupancy %s KB, half L3 cache %s KB", llc, half_cache)
        assert math.isclose(llc, half_cache, rel_tol=0.10), \
            "Failed to get the match for LLC (got %s KB, expected ~%s KB)" % (llc, half_cache)
        logging.info("PQOS LLC test passed")

    ## PQOS - L3 CAT reset
    #
    #  Objective:
    #  Reset CAT allocation
    #
    #  Instruction:
    #  1. Reset the allocation and verify
    #
    #  Result:
    #  Observe in output file
    #    - Allocation reset successful
    def test_pqos_l3cat_reset(self):
        self.log.info("Reset the PQOS. Execute pqos -R")
        os.environ['LD_LIBRARY_PATH'] = '/usr/local/lib'
        (exitstatus, stdout, _) = CommonLib.Run(["pqos -R"])
        assert exitstatus == 0
        assert "Allocation reset successful" in stdout
        self.log.info(stdout)
