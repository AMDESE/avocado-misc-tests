Various combination of unbind, bind, change iommu group domain type, reset and rescan pci device is used
to form sub-tests that test and exercise iommu code.

Unbind - Detach pci device from driver.
Bind - Attach pci device to the driver.
Change iommu group domain type - Change iommu group domain type of pci device.
Reset - Reset the pci device.
Rescan - Rescan for pci device.

Pci device to be tested (on subtests involving "change iommu group domain type") should be alone in its iommu group.
Group domain type change for a pci device which belongs to an iommu group having more than one pci device is not supported
in present systems.

This test needs to be run as root.

Inputs Needed (in multiplexer file):
------------------------------------
pci_devices -      can be fetched from <lspci -nnD>  output. Use space for multiple devices "001b:62:00.0 001b:62:00.1"
count -      This is an integer value given for number of time tests to run.
dmesg_grep -	can be used to filter the dmesg log by passing patterns separated by a pipe. For example: dmesg_grep: "IOMMU|NVME|..."

SNP Page Mode 0 support
-----------------------
The domain change tests (test_unbind_changedomain_bind,
test_unbind_changedomain_ntimes_bind, test_unbind_changedomain_bind_rescan)
change the IOMMU domain to identity. On SEV-SNP hosts this is allowed only
when the IOMMU supports SNP Page Mode 0. Otherwise the test is cancelled.

Mode 0 is supported when all of these hold:
  - AMD Zen 6 or later.
  - EFR2[SNP_Page_Mode_0_Sup] (bit 13) is set. The file
    /sys/class/iommu/ivhd0/amd-iommu/features holds two ':' separated hex
    values. The shorter one is EFR2.

Behaviour:
  Host                                         Result
  -------------------------------------------- ---------------------------
  Not SNP (/sys/module/kvm_amd/parameters/     Expected to pass
    sev_snp is not Y/y/1)
  SNP, Zen 6+, EFR2 bit 13 set                 Expected to pass
  SNP, Zen older than 6, or bit 13 not set     Cancelled with
                                               "IOMMU domain change to
                                               identity is not supported
                                               on SNP hosts without SNP
                                               Page Mode 0 support"
