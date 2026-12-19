"Windows job accounting and process tree sampling."

import ctypes
from ctypes import wintypes
import json
import os
import time

import psutil

MIB = 1024 ** 2


class JobAccounting(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_longlong), ("kernel", ctypes.c_longlong),
        ("period_user", ctypes.c_longlong), ("period_kernel", ctypes.c_longlong),
        ("page_faults", wintypes.DWORD), ("total_processes", wintypes.DWORD),
        ("active_processes", wintypes.DWORD), ("terminated_processes", wintypes.DWORD),
    ]


class WindowsJob:
    def __init__(self):
        if os.name != "nt":
            raise OSError("Job objects require Windows.")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.GetCurrentProcess.argtypes = []
        self.api.GetCurrentProcess.restype = wintypes.HANDLE
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.AssignProcessToJobObject.restype = wintypes.BOOL
        self.api.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.api.QueryInformationJobObject.restype = wintypes.BOOL
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.job = self.api.CreateJobObjectW(None, None)
        if not self.job:
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.api.AssignProcessToJobObject(self.job, self.api.GetCurrentProcess()):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def read(self):
        info = JobAccounting()
        if not self.api.QueryInformationJobObject(
            self.job, 1, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return {
            "user_ticks_100ns": info.user,
            "ticks_100ns_kernel": info.kernel,
            "total_processes": info.total_processes,
            "active_processes": info.active_processes,
            "terminated_processes": info.terminated_processes,
        }

    def close(self):
        if self.job:
            self.api.CloseHandle(self.job)
            self.job = None


def sample_tree(process):
    start = time.perf_counter_ns()
    sample = {"t_ns": start, "monitor_root_pid": process.pid, "processes": [], "error": None}
    try:
        processes = [process, *process.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied) as error:
        sample["error"] = f"{type(error).__name__}: {error}"
        processes = []
    for current in processes:
        entry = dict(pid=current.pid, ppid=None, created=None, cpu_s=None,
                    rss_bytes=None, uss_bytes=None, error=None)
        errors = []
        try:
            with current.oneshot():
                entry["created"] = current.create_time()
                entry["ppid"] = current.ppid()
                cpu = current.cpu_times()
                entry["cpu_s"] = cpu.user + cpu.system
                entry["rss_bytes"] = current.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied) as error:
            errors.append(f"{type(error).__name__}: {error}")
        try:
            entry["uss_bytes"] = getattr(current.memory_full_info(), "uss", None)
            if entry["uss_bytes"] is None:
                errors.append("USS unavailable")
        except (psutil.NoSuchProcess, psutil.AccessDenied) as error:
            errors.append(f"{type(error).__name__}: {error}")
        if errors:
            entry["error"] = " | ".join(errors)
        entry["t_end_ns"] = time.perf_counter_ns()
        sample["processes"].append(entry)
    sample["t_end_ns"] = time.perf_counter_ns()
    return sample


def monitor(pid, path, stop, interval_s):
    with path.open("x", encoding="utf-8") as stream:
        try:
            process = psutil.Process(pid)
        except psutil.NoSuchProcess:
            return
        while not stop.is_set():
            sample = sample_tree(process)
            stream.write(json.dumps(sample, separators=(",", ":")) + "\n")
            stream.flush()
            elapsed = (sample["t_end_ns"] - sample["t_ns"]) / 1e9
            stop.wait(max(interval_s - elapsed, 0))


def subtree(processes, pid, created):
    root = next((p for p in processes if p["pid"] == pid and p["created"] == created), None)
    if root is None:
        return []
    children = {}
    for process in processes:
        children.setdefault(process["ppid"], []).append(process)
    tree = [root]
    for process in tree:
        tree.extend(children.get(process["pid"], ()))
    return tree


def summarize(path, start_ns, end_ns, interval_s, job_measurement, pid, created):
    samples = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            sample = json.loads(line)
            if start_ns <= sample["t_ns"] and sample["t_end_ns"] <= end_ns:
                samples.append(sample)
    rss, uss, cpu_by_pid, coverage_by_pid = [], [], {}, {}
    for sample in samples:
        processes = subtree(sample["processes"], pid, created)
        if not processes:
            continue
        if all(p["rss_bytes"] is not None for p in processes):
            rss.append(sum(p["rss_bytes"] for p in processes) / MIB)
        if all(p["uss_bytes"] is not None for p in processes):
            uss.append(sum(p["uss_bytes"] for p in processes) / MIB)
        for process in processes:
            if process["created"] is None:
                continue
            identity = (process["pid"], process["created"])
            coverage = coverage_by_pid.setdefault(identity, {
                "pid": process["pid"], "created": process["created"],
                "ppid": process["ppid"], "samples": 0, "uss_samples": 0,
            })
            coverage["samples"] += 1
            coverage["uss_samples"] += process["uss_bytes"] is not None
            if process["cpu_s"] is not None:
                cpu_by_pid.setdefault(identity, []).append(process["cpu_s"])
    wall = (end_ns - start_ns) / 1e9
    differences = [(b["t_ns"] - a["t_ns"]) / 1e9 for a, b in zip(samples, samples[1:])]
    previous, after = job_measurement.get("start"), job_measurement.get("end")
    method = "psutil_lower_bound"
    cpu = sum(max(0, times[-1] - times[0]) for times in cpu_by_pid.values()) if cpu_by_pid else None
    if previous is not None and after is not None:
        fields = ("user_ticks_100ns", "ticks_100ns_kernel")
        cpu = sum(after[field] - previous[field] for field in fields) / 1e7
        method = "windows_job"
    return dict(
        tree_cpu_s=cpu, cpu_equivalents=cpu / wall if cpu is not None else None,
        full_cpu_accounting=method == "windows_job", cpu_method=method,
        peak_rss_mib=max(rss, default=None), peak_uss_mib=max(uss, default=None),
        resource_samples=len(samples), complete_rss_samples=len(rss),
        complete_uss_samples=len(uss), observed_processes=len(coverage_by_pid),
        coverage_by_pid=list(coverage_by_pid.values()), coordinator_pid=pid,
        monitor_root_pids=sorted({m["monitor_root_pid"] for m in samples}),
        target_interval_s=interval_s, max_interval_s=max(differences, default=None),
        mean_interval_s=sum(differences) / len(differences) if differences else None,
        first_sample_delay_s=(samples[0]["t_ns"] - start_ns) / 1e9 if samples else None,
        last_sample_gap_s=(end_ns - samples[-1]["t_end_ns"]) / 1e9 if samples else None,
        max_sample_duration_s=max((m["t_end_ns"] - m["t_ns"]) / 1e9 for m in samples) if samples else None,
        job_measurement=job_measurement,
    )

