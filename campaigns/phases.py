"External worker affinity and phase instrumentation."

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from functools import cache
import json
import multiprocessing
import os
from pathlib import Path
import struct
import time

import psutil


def topology():
    if os.name != "nt":
        raise RuntimeError("Windows CPU sets are required.")
    read_info = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemCpuSetInformation
    read_info.argtypes = [ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG),
                        wintypes.HANDLE, wintypes.ULONG]
    read_info.restype = wintypes.BOOL
    length = wintypes.ULONG()
    read_info(None, 0, ctypes.byref(length), None, 0)
    data = ctypes.create_string_buffer(length.value)
    if not read_info(data, length, ctypes.byref(length), None, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    records = []
    offset = 0
    while offset < length.value:
        size, kind = struct.unpack_from("<II", data, offset)
        if size == 0 or offset + size > length.value:
            raise RuntimeError("Invalid Windows CPU set record.")
        if kind == 0:
            ident, group, logical, core, cache, numa, efficiency, flags = struct.unpack_from(
                "<IH6B", data, offset + 8
            )
            records.append({
                "cpu_set": ident, "group": group, "logical": logical, "core": core,
                "cache": cache, "numa": numa, "efficiency": efficiency, "flags": flags,
            })
        offset += size
    return records


def cpu_model():
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
        return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()


def classify(records, allowed):
    if not records or {r["group"] for r in records} != {0}:
        raise RuntimeError("Exactly one Windows processor group is required.")
    if len({r['logical'] for r in records}) != len(records):
        raise RuntimeError("Duplicate logical CPUs.")
    if set(allowed) != {r['logical'] for r in records}:
        raise RuntimeError("Start with unrestricted process affinity.")
    classes = sorted({r["efficiency"] for r in records})
    if len(classes) != 2:
        raise RuntimeError("Windows must report two distinct P/E efficiency classes.")
    p, e = {}, {}
    for r in sorted(records, key=lambda x:x["logical"]):
        group = p if r["efficiency"] == classes[1] else e
        group.setdefault(r["core"], []).append(r["logical"])
    if set(p) & set(e) or any(len(v)>2 for v in p.values()) or any(len(v)!=1 for v in e.values()):
        raise RuntimeError("Unexpected hybrid CPU topology.")
    if len(p)<7 or len(e)<6:
        raise RuntimeError("This protocol needs at least seven P cores and six E cores.")
    return list(p.values()), list(e.values())


def machine(records):
    cpus = sorted(psutil.Process().cpu_affinity())
    p,e = classify(records,cpus)
    if len(p)+len(e) != psutil.cpu_count(logical=False) or len(cpus)!=psutil.cpu_count():
        raise RuntimeError("Windows and psutil disagree on the processor counts.")
    return {"model":cpu_model(), "P":p, "E":e, "logical_cpus":cpus, "physical_cores":len(p)+len(e),
            "ht":all(len(x)==2 for x in p[1:7]), "pinned_coordinator":p[0][0]}


def masks(policy, records, allowed, seed=None):
    p,e = classify(records,allowed)
    if policy == "free":
        return sorted(allowed), []
    coordinator = [p[0][0]]
    if policy == "p0":
        return coordinator, []
    if policy == "6free":
        available = sorted(set(allowed)-set(p[0]))
        return coordinator, [available[:] for _ in range(6)]
    if policy == "6p":
        cpus = [x[0] for x in p[1:7]]
    elif policy == "6e":
        cpus = [x[0] for x in e[:6]]
    elif policy == "6ht":
        if not all(len(x)==2 for x in p[1:7]):
            raise RuntimeError("HT requires sibling threads on six available P cores.")
        # Each P core is used five times over ten seeds. Pair order alternates separately.
        start = 1 if ((int(seed)-1001) % 4 in (0,3)) else 4
        chosen = p[start:start+3]
        cpus = [x[j] for j in (0,1) for x in chosen]
    else:
        raise ValueError("Unsupported affinity: "+policy)
    if len(set(cpus))!=6 or set(cpus)&set(p[0]):
        raise RuntimeError("Inconsistent worker masks.")
    return coordinator, [[cpu] for cpu in cpus]


def select_affinity(policy, records, seed=None):
    return masks(policy,records,psutil.Process().cpu_affinity(),seed)


def _mark(folder, event_type, iteration=None, group=None, detail=None):
    now = time.perf_counter_ns()
    pid = os.getpid()
    path = Path(folder) / f"{pid}.jsonl"
    record = dict(event_type=event_type, t_ns=now, pid=pid, iteration=iteration,
                    group=group, detail=detail)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, separators=(",", ":")) + "\n")


_WORKER_FOLDER = None


@cache
def _get_cpu_reader():
    reader = ctypes.WinDLL("kernel32").GetCurrentProcessorNumber
    reader.argtypes = []
    reader.restype = wintypes.DWORD
    return reader


def _start_worker(initializer, arguments, folder, counter, masks):
    global _WORKER_FOLDER
    _WORKER_FOLDER = folder
    with counter.get_lock():
        index = counter.value
        counter.value += 1
    process = psutil.Process()
    try:
        previous = sorted(process.cpu_affinity())
        if masks:
            if index >= len(masks):
                raise RuntimeError("The pool replaced a pinned worker.")
            process.cpu_affinity(masks[index])
        current = sorted(process.cpu_affinity())
        if masks and current != sorted(masks[index]):
            raise RuntimeError(f"Applied affinity {current}, expected {masks[index]}")
        _mark(folder, "worker_start", detail={
            "index": index, "inherited_affinity": previous, "affinity": current,
        })
        initializer(*arguments)
        _mark(folder, "worker_ready", detail={
            "index": index, "affinity": current, "ppid": os.getppid(),
            "created": process.create_time(), "logical_cpu": _get_cpu_reader()(),
        })
    except BaseException as error:
        _mark(folder, "worker_error", detail={"error": repr(error), "index": index})
        raise


def _eval_worker(task):
    from acoparallel.parallel.worker import evaluate_subcolony

    centroids, group, iteration = task
    get_cpu = _get_cpu_reader()
    _mark(_WORKER_FOLDER, "task_start", iteration, group,
            {"ants": len(centroids), "logical_cpu": get_cpu()})
    try:
        return evaluate_subcolony(task)
    finally:
        _mark(_WORKER_FOLDER, "task_end", iteration, group, {"logical_cpu": get_cpu()})


def read_events(folder):
    events = []
    for path in Path(folder).glob("*.jsonl"):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    if line.endswith("\n"):
                        raise
    return sorted(events, key=lambda event: event["t_ns"])


class ObservedPool:
    def __init__(self, pool, folder, masks, trace):
        self.pool = pool
        self.folder = folder
        self.masks = masks
        self.trace = trace
        self.verified = False

    def __enter__(self):
        self.pool.__enter__()
        return self

    def __exit__(self, *error):
        _mark(self.folder, "pool_close_start")
        try:
            return self.pool.__exit__(*error)
        finally:
            _mark(self.folder, "pool_close_end")

    def verify_workers(self):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            events = read_events(self.folder)
            errors = [m for m in events if m["event_type"] == "worker_error"]
            if errors:
                raise RuntimeError(f"H1 worker affinity failed: {errors}")
            ready = [m for m in events if m["event_type"] == "worker_ready"]
            if len(ready) == len(self.masks):
                for event in ready:
                    expected = sorted(self.masks[event["detail"]["index"]])
                    process = psutil.Process(event["pid"])
                    if process.create_time() != event["detail"]["created"] or sorted(process.cpu_affinity()) != expected:
                        raise RuntimeError(f"Could not verify affinity for worker {process.pid}")
                _mark(self.folder, "workers_verified", detail={
                    "pids": [m["pid"] for m in ready],
                })
                return
            time.sleep(0.005)
        raise TimeoutError("Timed out waiting for H1 workers before dispatch.")

    def map(self, function, tasks):
        if self.masks and not self.verified:
            self.verify_workers()
            self.verified = True
        if not self.trace:
            return self.pool.map(function, tasks)
        iteration = tasks[0][2]
        _mark(self.folder, "dispatch_start", iteration,
                detail={"groups": len(tasks)})
        results = self.pool.map(_eval_worker, tasks)
        _mark(self.folder, "map_return", iteration)
        return results


class ObservedContext:
    def __init__(self, context, folder, masks, trace):
        self.context = context
        self.folder = folder
        self.masks = masks
        self.trace = trace

    def Pool(self, *, processes, initializer, initargs):
        counter = self.context.Value("i", 0)
        _mark(self.folder, "pool_start", detail={"workers": processes})
        pool = self.context.Pool(
            processes=processes, initializer=_start_worker,
            initargs=(initializer, initargs, self.folder, counter, self.masks),
        )
        _mark(self.folder, "pool_created")
        return ObservedPool(pool, self.folder, self.masks, self.trace)


class ObservedMP:
    def __init__(self, folder, masks, trace):
        self.folder = folder
        self.masks = masks
        self.trace = trace

    def get_context(self, method=None):
        context = multiprocessing.get_context(method)
        return ObservedContext(context, self.folder, self.masks, self.trace)


class ObservedMemory:
    def __init__(self, module, folder):
        self.module = module
        self.folder = folder

    def SharedMemory(self, *args, **kwargs):
        _mark(self.folder, "allocation_start", detail={"bytes": kwargs.get("size")})
        segment = self.module.SharedMemory(*args, **kwargs)
        _mark(self.folder, "allocation_end",
                detail={"bytes": segment.size, "name": segment.name})
        return ObservedSegment(segment, self.folder)


class ObservedSegment:
    def __init__(self, segment, folder):
        self.segment = segment
        self.folder = folder

    def __getattr__(self, field):
        return getattr(self.segment, field)

    def close(self):
        detail = {"name": self.segment.name}
        _mark(self.folder, "memory_close_start", detail=detail)
        self.segment.close()
        _mark(self.folder, "memory_close_end", detail=detail)

    def unlink(self):
        return self.segment.unlink()


@contextmanager
def observe(folder, masks, trace):
    from acoparallel.core.aco import Colony, PheromoneState
    from acoparallel.parallel import coordinator

    mp_original = coordinator.mp
    memory = coordinator.shared_memory
    parallel_build = coordinator.ParallelCoordinator._construct_iteration
    sequential_build = Colony.construct_classification_sequential
    update = PheromoneState.update
    prepare = PheromoneState.__init__
    iteration = 0

    def build(original_build, *args, **kwargs):
        nonlocal iteration
        iteration += 1
        _mark(folder, "iteration_start", iteration)
        result = original_build(*args, **kwargs)
        colony = args[1] if original_build is parallel_build else args[0]
        _mark(folder, "iteration_end", iteration,
                detail={"best_inertia_so_far": colony.best_inertia})
        return result

    def build_parallel(*args, **kwargs):
        return build(parallel_build, *args, **kwargs)

    def build_sequential(*args, **kwargs):
        return build(sequential_build, *args, **kwargs)

    def update_pheromone(*args, **kwargs):
        _mark(folder, "update_start", iteration)
        result = update(*args, **kwargs)
        _mark(folder, "update_end", iteration)
        return result

    def prepare_pheromone(*args, **kwargs):
        _mark(folder, "pheromone_start")
        prepare(*args, **kwargs)
        _mark(folder, "pheromone_end")

    coordinator.mp = ObservedMP(folder, masks, trace)
    if trace:
        coordinator.shared_memory = ObservedMemory(memory, folder)
        coordinator.ParallelCoordinator._construct_iteration = build_parallel
        Colony.construct_classification_sequential = build_sequential
        PheromoneState.update = update_pheromone
        PheromoneState.__init__ = prepare_pheromone
    try:
        yield
    finally:
        coordinator.mp = mp_original
        coordinator.shared_memory = memory
        coordinator.ParallelCoordinator._construct_iteration = parallel_build
        Colony.construct_classification_sequential = sequential_build
        PheromoneState.update = update
        PheromoneState.__init__ = prepare

