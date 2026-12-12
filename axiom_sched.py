"""Optional Linux thread scheduler counter."""

def thread_sched_cpu_ns(tid):
    """Read the selected thread only. Unavailable counters are not zero."""
    try:
        with open(f'/proc/{tid}/schedstat') as stream:
            value = int(stream.read().split()[0])
            return value if value >= 0 else None
    except (OSError, ValueError, IndexError):
        return None
