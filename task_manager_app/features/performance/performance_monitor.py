"""Collect Linux performance data at the device level.

The collector intentionally reports only information exposed to the current
Linux guest. VirtualBox does not pass every host hardware metric through.
"""

from __future__ import annotations

from pathlib import Path
import re
import socket
import time

import psutil

from ...ui.theme import COLORS, format_bytes, format_rate


class PerformanceMonitor:
    """Sample CPU, memory, block devices, network interfaces, and visible GPUs."""

    def __init__(self) -> None:
        self._last_time = time.monotonic()
        self._last_disk = psutil.disk_io_counters(perdisk=True) or {}
        self._last_network = psutil.net_io_counters(pernic=True) or {}
        self._last_busy_ms = self._read_disk_busy_times()
        psutil.cpu_percent(interval=None)

    def sample(self, system_snapshot=None) -> list[dict]:
        """Return display-ready resource records for one UI refresh."""
        now = time.monotonic()
        elapsed = max(now - self._last_time, 0.001)
        resources = [self._sample_cpu(system_snapshot), self._sample_memory()]
        resources.extend(self._sample_disks(elapsed, now))
        resources.extend(self._sample_network(elapsed))
        resources.extend(self._sample_gpus())
        self._last_time = now
        return resources

    def _sample_cpu(self, system_snapshot=None) -> dict:
        cpu = system_snapshot.cpu_percent if system_snapshot is not None else psutil.cpu_percent(interval=None)
        logical_cpu_usage = psutil.cpu_percent(percpu=True, interval=None)
        logical_count = (
            system_snapshot.cpu_count if system_snapshot is not None
            else psutil.cpu_count(logical=True)
        )
        core_count = psutil.cpu_count(logical=False)
        try:
            frequency = psutil.cpu_freq()
        except (NotImplementedError, OSError):
            frequency = None
        current_speed = frequency.current if frequency and frequency.current else None
        max_speed = frequency.max if frequency and frequency.max else None
        model = self._cpu_model()
        process_count = len(psutil.pids())
        thread_count = 0
        for process in psutil.process_iter():
            try:
                thread_count += process.num_threads()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue

        uptime = max(time.time() - psutil.boot_time(), 0)
        cache = self._cpu_cache_sizes()
        metrics = [
            self._metric("Utilization", f"{cpu:.0f}%"),
            self._metric("Processes", f"{process_count:,}"),
            self._metric("Threads", f"{thread_count:,}"),
            self._metric("Uptime", self._format_uptime(uptime)),
        ]
        if current_speed and current_speed > 0:
            metrics.insert(1, self._metric("Speed", f"{current_speed / 1000:.2f} GHz"))
        if logical_count:
            metrics.append(self._metric("Logical processors", str(logical_count)))
        if core_count:
            metrics.append(self._metric("Cores", str(core_count)))
        if max_speed and max_speed > 0:
            metrics.append(self._metric("Maximum frequency", f"{max_speed / 1000:.2f} GHz"))
        metrics.extend(self._metric(f"{level} cache", value) for level, value in cache.items())
        charts = [{
            "id": "utilization",
            "title": "CPU utilization · last 60 seconds",
            "unit": "percent",
            "maximum": 100.0,
            "tick_step": 10.0,
            "auto_expand": False,
            "series": [{"name": "Total utilization", "value": cpu, "color": COLORS["cyan"]}],
        }]
        for index, usage in enumerate(logical_cpu_usage):
            cpu_name = f"CPU {index + 1}"
            charts.append({
                "id": f"logical-cpu-{index + 1}",
                "title": cpu_name,
                "unit": "percent",
                "maximum": 100.0,
                "tick_step": 10.0,
                "series": [{"name": cpu_name, "value": usage, "color": COLORS["cyan"]}],
            })

        return {
            "key": "cpu",
            "kind": "cpu",
            "name": "CPU",
            "summary": f"{cpu:.0f}% · {current_speed / 1000:.2f} GHz" if current_speed else f"{cpu:.0f}% utilization",
            "hardware": model,
            "metrics": self._available_metrics(metrics),
            "sensors": self._cpu_sensor_metrics(),
            "charts": charts,
        }

    def _sample_memory(self) -> dict:
        memory = psutil.virtual_memory()
        swap = psutil.swap_memory()
        meminfo = self._read_meminfo()
        used = max(memory.total - memory.available, 0)
        metrics = [
            self._metric("In use", format_bytes(used)),
            self._metric("Available", format_bytes(memory.available)),
        ]
        committed = meminfo.get("Committed_AS")
        commit_limit = meminfo.get("CommitLimit")
        if committed is not None and commit_limit:
            metrics.append(self._metric(
                "Committed (Linux)",
                f"{format_bytes(committed)} / {format_bytes(commit_limit)}",
            ))

        for label, field in (
            ("Cached", "cached"),
            ("Buffers", "buffers"),
            ("Shared", "shared"),
            ("Active", "active"),
            ("Inactive", "inactive"),
        ):
            value = getattr(memory, field, None)
            if value is not None:
                metrics.append(self._metric(label, format_bytes(value)))

        slab = getattr(memory, "slab", None)
        if slab is None:
            slab = meminfo.get("Slab")
        if slab is not None:
            metrics.append(self._metric("Kernel slab", format_bytes(slab)))
        if swap.total > 0:
            metrics.append(self._metric(
                "Swap used",
                f"{format_bytes(swap.used)} / {format_bytes(swap.total)}",
            ))
            metrics.append(self._metric("Swap in since boot", format_bytes(swap.sin)))
            metrics.append(self._metric("Swap out since boot", format_bytes(swap.sout)))
        return {
            "key": "memory",
            "kind": "memory",
            "name": "Memory",
            "summary": f"{format_bytes(used)} / {format_bytes(memory.total)} ({memory.percent:.0f}%)",
            "hardware": f"{format_bytes(memory.total)} available to Ubuntu",
            "metrics": self._available_metrics(metrics),
            "composition": {"used": used, "available": memory.available, "total": memory.total, "percent": memory.percent},
            "charts": [{
                "id": "usage",
                "title": "Memory usage · last 60 seconds",
                "unit": "bytes",
                "maximum": memory.total,
                "series": [{"name": "In use", "value": used, "color": COLORS["lavender"]}],
            }],
        }

    def _sample_disks(self, elapsed: float, now: float) -> list[dict]:
        counters = psutil.disk_io_counters(perdisk=True) or {}
        busy_times = self._read_disk_busy_times()
        partitions = self._disk_partitions()
        virtualbox = self._is_virtualbox_guest()
        resources = []
        devices = [name for name in counters if self._is_block_device(name)]
        devices.sort()
        for index, device in enumerate(devices):
            current = counters[device]
            previous = self._last_disk.get(device)
            read_rate = max(current.read_bytes - previous.read_bytes, 0) / elapsed if previous else 0.0
            write_rate = max(current.write_bytes - previous.write_bytes, 0) / elapsed if previous else 0.0
            busy_percent = None
            if device in busy_times and device in self._last_busy_ms:
                busy_delta = max(busy_times[device] - self._last_busy_ms[device], 0)
                busy_percent = min(busy_delta / (elapsed * 1000) * 100, 100.0)

            mounted = partitions.get(device, [])
            mount_names = sorted({part["mount"] for part in mounted})
            formatted_partitions = {
                part.get("device", part["mount"]): part["total"]
                for part in mounted
            }
            formatted_capacity = sum(formatted_partitions.values())
            capacity = self._block_capacity(device)
            if capacity <= 0:
                capacity = formatted_capacity
            system_disk = "/" in mount_names
            swap_device = self._is_swap_device(device)
            model = self._disk_model(device)
            disk_type = self._disk_type(device, virtualbox)
            metrics = [
                self._metric("Read speed", format_rate(read_rate)),
                self._metric("Write speed", format_rate(write_rate)),
            ]
            if busy_percent is not None:
                metrics.insert(0, self._metric("Active time", f"{busy_percent:.0f}%"))
            if capacity > 0:
                metrics.append(self._metric("Capacity", format_bytes(capacity)))
            if formatted_capacity > 0:
                metrics.append(self._metric("Formatted capacity", format_bytes(formatted_capacity)))
            if mount_names:
                metrics.append(self._metric("Mounted at", ", ".join(mount_names)))
            metrics.extend((
                self._metric("System disk", "Yes" if system_disk else "No"),
                self._metric("Swap device", "Yes" if swap_device else "No"),
            ))
            if disk_type:
                metrics.append(self._metric("Device type", disk_type))
            if model:
                metrics.append(self._metric("Device model", model))
            charts = []
            if busy_percent is not None:
                charts.append({
                    "id": "active-time",
                    "title": "Active time · last 60 seconds",
                    "unit": "percent",
                    "maximum": 100.0,
                    "series": [{"name": "Active time", "value": busy_percent, "color": COLORS["lime"]}],
                })
            charts.append({
                "id": "transfer-rate",
                "title": "Disk transfer rate · last 60 seconds",
                "unit": "rate",
                "maximum": None,
                "series": [
                    {"name": "Read", "value": read_rate, "color": COLORS["cyan"]},
                    {"name": "Write", "value": write_rate, "color": COLORS["pink"]},
                ],
            })
            resources.append({
                "key": f"disk:{device}",
                "kind": "disk",
                "name": f"Disk {index} · {device}",
                "summary": f"{busy_percent:.0f}% active" if busy_percent is not None else f"R {format_rate(read_rate)} · W {format_rate(write_rate)}",
                "hardware": model or device,
                "metrics": self._available_metrics(metrics),
                "charts": charts,
            })
        self._last_disk = counters
        self._last_busy_ms = busy_times
        return resources

    def _sample_network(self, elapsed: float) -> list[dict]:
        counters = psutil.net_io_counters(pernic=True) or {}
        stats = psutil.net_if_stats()
        addresses = psutil.net_if_addrs()
        resources = []
        names = sorted(name for name in counters if name != "lo")
        for name in names:
            current = counters[name]
            previous = self._last_network.get(name)
            sent_rate = max(current.bytes_sent - previous.bytes_sent, 0) / elapsed if previous else 0.0
            received_rate = max(current.bytes_recv - previous.bytes_recv, 0) / elapsed if previous else 0.0
            interface_stats = stats.get(name)
            is_wifi = (Path("/sys/class/net") / name / "wireless").exists()
            link_families = {
                family for family in (
                    getattr(socket, "AF_PACKET", None),
                    getattr(socket, "AF_LINK", None),
                    getattr(psutil, "AF_LINK", None),
                ) if family is not None
            }
            mac = next((
                address.address for address in addresses.get(name, [])
                if address.family in link_families
            ), "")
            is_virtualbox = mac.lower().startswith("08:00:27")
            kind = "Wi-Fi" if is_wifi else "Ethernet"
            adapter_status = "Up" if interface_stats and interface_stats.isup else "Down"
            speed = interface_stats.speed if interface_stats and interface_stats.speed > 0 else None
            ipv4, ipv6 = self._interface_ips(addresses.get(name, []))
            connection = f"{kind} interface"
            if is_virtualbox:
                connection = "VirtualBox virtual Ethernet adapter"
            metrics = [
                self._metric("Send", format_rate(sent_rate)),
                self._metric("Receive", format_rate(received_rate)),
                self._metric("Adapter name", name),
                self._metric("Connection type", connection),
            ]
            if interface_stats is not None:
                metrics.append(self._metric("Link status", adapter_status))
            if speed is not None:
                metrics.append(self._metric("Reported link speed", f"{speed} Mbps"))
            if ipv4:
                metrics.append(self._metric("IPv4 address", ipv4))
            if ipv6:
                metrics.append(self._metric("IPv6 address", ipv6))
            resources.append({
                "key": f"network:{name}",
                "kind": "network",
                "name": f"{kind} · {name}",
                "summary": f"↑ {format_rate(sent_rate)}  ↓ {format_rate(received_rate)}",
                "hardware": name,
                "metrics": self._available_metrics(metrics),
                "charts": [{
                    "id": "throughput",
                    "title": "Throughput · last 60 seconds",
                    "unit": "rate",
                    "maximum": None,
                    "series": [
                        {"name": "Send", "value": sent_rate, "color": COLORS["pink"]},
                        {"name": "Receive", "value": received_rate, "color": COLORS["cyan"]},
                    ],
                }],
            })
        self._last_network = counters
        return resources

    def _sample_gpus(self) -> list[dict]:
        resources = []
        drm_root = Path("/sys/class/drm")
        cards = sorted(
            (path for path in drm_root.glob("card[0-9]*") if re.fullmatch(r"card\d+", path.name)),
            key=lambda path: path.name,
        ) if drm_root.exists() else []
        for card in cards:
            device = card / "device"
            vendor = self._read_text(device / "vendor").lower()
            device_id = self._read_text(device / "device").lower()
            name = self._gpu_name(vendor, device_id)
            is_vbox_gpu = vendor == "0x80ee" or "vbox" in name.lower() or "virtualbox" in name.lower()
            if is_vbox_gpu:
                continue
            busy = self._read_number(device / "gpu_busy_percent")
            if busy is not None:
                busy = min(max(busy, 0.0), 100.0)
            engine_busy = {}
            for path in sorted(device.glob("gt/*busy_percent")):
                value = self._read_number(path)
                if value is None:
                    continue
                engine_name = path.stem.removesuffix("_busy_percent").upper()
                engine_busy[engine_name] = min(max(value, 0.0), 100.0)
            vram_used = self._read_number(device / "mem_info_vram_used")
            vram_total = self._read_number(device / "mem_info_vram_total")
            has_vram_stats = vram_used is not None and vram_total is not None and vram_total > 0
            temperature = self._gpu_temperature(device)
            driver = (device / "driver").resolve().name if (device / "driver").exists() else None
            metrics = []
            if busy is not None:
                metrics.append(self._metric("Utilization", f"{busy:.0f}%"))
            metrics.extend(
                self._metric(f"{engine} utilization", f"{value:.0f}%")
                for engine, value in engine_busy.items()
            )
            if has_vram_stats:
                metrics.append(self._metric(
                    "GPU memory",
                    f"{format_bytes(vram_used)} / {format_bytes(vram_total)}",
                ))
            if temperature is not None:
                metrics.append(self._metric("Temperature", f"{temperature:.0f} °C"))
            if driver:
                metrics.append(self._metric("Driver", driver))
            if device.exists():
                metrics.append(self._metric("PCI address", device.resolve().name))
            charts = []
            if busy is not None:
                charts.append({
                    "id": "utilization",
                    "title": "GPU utilization · last 60 seconds",
                    "unit": "percent",
                    "maximum": 100.0,
                    "series": [{"name": "GPU utilization", "value": busy, "color": COLORS["lavender"]}],
                })
            if engine_busy:
                engine_colors = (COLORS["cyan"], COLORS["pink"], COLORS["lime"], COLORS["amber"])
                charts.append({
                    "id": "engine-utilization",
                    "title": "GPU engine utilization · last 60 seconds",
                    "unit": "percent",
                    "maximum": 100.0,
                    "series": [
                        {
                            "name": engine,
                            "value": value,
                            "color": engine_colors[index % len(engine_colors)],
                        }
                        for index, (engine, value) in enumerate(engine_busy.items())
                    ],
                })
            if has_vram_stats:
                charts.append({
                    "id": "memory",
                    "title": "Dedicated GPU memory · last 60 seconds",
                    "unit": "bytes",
                    "maximum": vram_total,
                    "series": [{"name": "Used GPU memory", "value": vram_used, "color": COLORS["pink"]}],
                })
            index = len(resources)
            if busy is not None:
                summary = f"{busy:.0f}% utilization"
            elif engine_busy:
                engine, value = next(iter(engine_busy.items()))
                summary = f"{engine} {value:.0f}%"
            elif has_vram_stats:
                summary = f"{format_bytes(vram_used)} memory used"
            elif driver:
                summary = f"Driver: {driver}"
            else:
                summary = "Graphics device detected"
            resources.append({
                "key": f"gpu:{card.name}",
                "kind": "gpu",
                "name": f"GPU {index} · {name}",
                "summary": summary,
                "hardware": name,
                "metrics": self._available_metrics(metrics),
                "charts": charts,
            })
        return resources

    @staticmethod
    def _metric(label: str, value: str) -> dict:
        return {"label": label, "value": value}

    @staticmethod
    def _available_metrics(metrics: list[dict]) -> list[dict]:
        unavailable_markers = (
            "not exposed", "not reported", "not available", "unavailable",
            "not applicable", "not assigned", "no mounted filesystem", "available only", "n/a",
        )
        return [
            metric for metric in metrics
            if not any(marker in metric["value"].casefold() for marker in unavailable_markers)
        ]

    @staticmethod
    def _cpu_sensor_metrics() -> list[dict]:
        """Return CPU temperature sensors only when Linux exposes real readings."""
        try:
            sensors = psutil.sensors_temperatures(fahrenheit=False) or {}
        except (AttributeError, NotImplementedError, OSError):
            return []

        readings = []
        cpu_sensor_names = ("cpu", "coretemp", "k10temp", "zenpower", "cpu_thermal")
        for chip, entries in sensors.items():
            chip_name = chip.casefold()
            for entry in entries:
                label = (entry.label or "").strip()
                if not any(token in chip_name for token in cpu_sensor_names) and not any(
                    token in label.casefold() for token in ("cpu", "core", "package")
                ):
                    continue
                if entry.current is None:
                    continue
                sensor_label = label or chip.replace("_", " ").title()
                readings.append(PerformanceMonitor._metric(
                    sensor_label, f"{entry.current:.0f} °C",
                ))
        return readings

    @staticmethod
    def _read_text(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except (OSError, PermissionError):
            return ""

    @staticmethod
    def _read_number(path: Path | None) -> float | None:
        if path is None:
            return None
        try:
            return float(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def _cpu_model(self) -> str:
        for line in self._read_text(Path("/proc/cpuinfo")).splitlines():
            if line.lower().startswith(("model name", "hardware")) and ":" in line:
                return line.split(":", 1)[1].strip()
        return ""

    @staticmethod
    def _cpu_cache_sizes() -> dict[str, str]:
        result = {}
        root = Path("/sys/devices/system/cpu/cpu0/cache")
        if not root.exists():
            return result
        for entry in sorted(root.glob("index*")):
            level = PerformanceMonitor._read_text(entry / "level")
            kind = PerformanceMonitor._read_text(entry / "type").lower()
            size = PerformanceMonitor._read_text(entry / "size")
            if level and size and (level not in result or kind in {"unified", "data"}):
                result[f"L{level}"] = size
        return result

    @staticmethod
    def _format_uptime(seconds: float) -> str:
        total = int(seconds)
        days, remainder = divmod(total, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{days}d {hours:02}:{minutes:02}:{seconds:02}"

    @staticmethod
    def _read_meminfo() -> dict[str, int]:
        result = {}
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                label, _, value = line.partition(":")
                parts = value.strip().split()
                if parts and parts[0].isdigit():
                    result[label] = int(parts[0]) * (1024 if len(parts) > 1 and parts[1] == "kB" else 1)
        except OSError:
            pass
        return result

    @staticmethod
    def _is_block_device(name: str) -> bool:
        if name.startswith(("loop", "ram", "fd", "sr", "zram")):
            return False
        return bool(re.match(r"^(sd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+|dm-\d+|md\d+)$", name))

    @staticmethod
    def _parent_device(partition: str) -> str:
        name = Path(partition).name
        if name.startswith(("dm-", "md")):
            return name
        if name.startswith("nvme"):
            return re.sub(r"p\d+$", "", name)
        if name.startswith("mmcblk"):
            return re.sub(r"p\d+$", "", name)
        return re.sub(r"\d+$", "", name)

    def _disk_partitions(self) -> dict[str, list[dict]]:
        result: dict[str, list[dict]] = {}
        try:
            partitions = psutil.disk_partitions(all=False)
        except OSError:
            partitions = []
        for partition in partitions:
            if not partition.device.startswith("/dev/"):
                continue
            device_path = Path(partition.device)
            if "/mapper/" in partition.device:
                device_path = device_path.resolve()
            parent = self._parent_device(str(device_path))
            try:
                usage = psutil.disk_usage(partition.mountpoint)
            except (OSError, PermissionError):
                continue
            result.setdefault(parent, []).append({
                "device": partition.device,
                "mount": partition.mountpoint,
                "total": usage.total,
                "used": usage.used,
            })
        return result

    @staticmethod
    def _read_disk_busy_times() -> dict[str, int]:
        result = {}
        root = Path("/sys/block")
        if not root.exists():
            return result
        for path in root.glob("*/stat"):
            try:
                fields = path.read_text(encoding="utf-8").split()
                if len(fields) > 9:
                    result[path.parent.name] = int(fields[9])
            except (OSError, ValueError):
                continue
        return result

    @staticmethod
    def _block_capacity(device: str) -> int:
        sectors = PerformanceMonitor._read_number(Path("/sys/block") / device / "size")
        return int(sectors * 512) if sectors is not None else 0

    @staticmethod
    def _disk_model(device: str) -> str:
        model = PerformanceMonitor._read_text(Path("/sys/block") / device / "device/model")
        return " ".join(model.split())

    @staticmethod
    def _is_virtualbox_guest() -> bool:
        values = [
            PerformanceMonitor._read_text(Path("/sys/class/dmi/id/sys_vendor")),
            PerformanceMonitor._read_text(Path("/sys/class/dmi/id/product_name")),
            PerformanceMonitor._read_text(Path("/sys/hypervisor/type")),
        ]
        text = " ".join(values).lower()
        return "virtualbox" in text or "innotek" in text or "vbox" in text

    @staticmethod
    def _disk_type(device: str, virtualbox: bool) -> str | None:
        if virtualbox:
            return None
        rotational = PerformanceMonitor._read_text(Path("/sys/block") / device / "queue/rotational")
        if rotational == "0":
            return "Non-rotational device"
        if rotational == "1":
            return "Rotational device"
        return None

    @staticmethod
    def _is_swap_device(device: str) -> bool:
        try:
            lines = Path("/proc/swaps").read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            return False
        return any(Path(line.split()[0]).name.startswith(device) for line in lines if line.split())

    @staticmethod
    def _interface_ips(interface_addresses: list) -> tuple[str, str]:
        ipv4 = []
        ipv6 = []
        for address in interface_addresses:
            if address.family == socket.AF_INET:
                ipv4.append(address.address)
            elif address.family == socket.AF_INET6:
                ipv6.append(address.address.split("%", 1)[0])
        return ", ".join(ipv4), ", ".join(ipv6)

    @staticmethod
    def _gpu_name(vendor: str, device_id: str) -> str:
        names = {
            "0x80ee": "VirtualBox Graphics Adapter",
            "0x10de": "NVIDIA graphics device",
            "0x8086": "Intel graphics device",
            "0x1002": "AMD graphics device",
        }
        vendor_name = names.get(vendor, f"Graphics device ({vendor or 'unknown vendor'})")
        return f"{vendor_name} · {device_id}" if device_id else vendor_name

    @staticmethod
    def _gpu_temperature(device: Path) -> float | None:
        for path in device.glob("hwmon/hwmon*/temp*_input"):
            raw = PerformanceMonitor._read_number(path)
            if raw is not None:
                return raw / 1000 if raw > 1000 else raw
        return None
