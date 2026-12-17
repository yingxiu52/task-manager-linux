# Performance metrics in the Ubuntu VirtualBox guest

The Performance page displays values that Ubuntu and its drivers report. A metric is left out of the interface when its source is unavailable; the app does not insert placeholder text or substitute zero for missing data.

## CPU

- CPU utilization, process/thread counts, uptime, logical processor count, core count, frequency, and cache are read from Linux/psutil or the guest's `/proc` and `/sys` files. Frequency and cache appear only when the guest reports them.
- The per-logical-CPU charts show the virtual CPUs assigned to Ubuntu. CPU temperature appears only if a Linux sensor reports a reading; unsupported sensors are omitted instead of displaying `N/A`.
- The processor model, core topology, frequency, and cache visible inside a VM may be virtualized or filtered by VirtualBox. They describe what Ubuntu can see and should not be treated as a complete inventory of the Windows host CPU.
- Linux does not provide a reliable system-wide handle counter equivalent to the Windows Task Manager value, so the app does not show one. It also omits host socket counts and host base frequency when those are not supplied to Ubuntu.
- “Logical processors” and “Cores” describe the CPU resources reported to Ubuntu. They do not reveal the host's full physical CPU layout.

## Memory

- Total, in-use, available, cached, buffers, shared, active/inactive memory, slab, and swap values describe memory visible to the Ubuntu guest, not all host RAM.
- “Committed (Linux)” uses `/proc/meminfo` fields `Committed_AS` and `CommitLimit`. Linux overcommit accounting is not identical to Windows committed memory.
- Cached, buffers, shared, active/inactive, and slab are Linux memory categories that can overlap; they should not be added together to calculate total RAM use.
- Swap in/out are cumulative Linux counters since boot. They are not Windows paged-pool or non-paged-pool values.
- Physical DIMM type/speed, slot count, host hardware-reserved RAM, compressed memory, and Windows paged/non-paged pools are not exposed as equivalent guest metrics and are omitted.

## Disk

Ubuntu can report capacity, mounted filesystems, read/write throughput, and activity for its virtual block devices. “Formatted capacity” is the total size of filesystems mounted from that device; it can be smaller than the device capacity. The physical Windows-host drive type and hardware response latency are not guaranteed to be visible to the guest. Linux counters do not provide an average response-time value consistently across device types, so the app omits that field.

## Ethernet and Wi-Fi

Ubuntu normally sees a VirtualBox network adapter rather than the host's physical network card. The app can measure per-interface traffic, guest IP addresses, and link state/speed when provided by the driver. Host SSID and Wi-Fi signal strength are normally not passed through. A passed-through Wi-Fi device depends on its Linux driver; unavailable fields are omitted.

## GPU

VirtualBox normally presents a virtual graphics controller. The app omits that controller from the GPU list. GPU utilization, GT-level activity graphs, dedicated VRAM, and temperature appear only when a physical GPU is visible to Ubuntu and its Linux driver exposes those counters. Linux GT labels do not map reliably to Windows engine names such as 3D, Copy, or Video Decode, so the app uses only the names supplied by the driver. Missing GPU counters are omitted; in particular, the app does not substitute zero for unavailable VRAM usage. Shared graphics memory is not presented as dedicated VRAM.
