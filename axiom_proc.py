"""Optional Linux process counters."""
import os

def process_sample(pid, reader=None):
    """Process and reaped-child counters are cumulative, never live subtree usage."""
    try:
        fields = (reader or open_stat)(pid)
        ticks = os.sysconf('SC_CLK_TCK')
        # fields[0] is stat field 3 (state). Fields 14..17 are CPU counters.
        return {
            'cpu_seconds': (int(fields[11]) + int(fields[12])) / ticks,
            'waited_children_cpu_seconds': (int(fields[13]) + int(fields[14])) / ticks,
            'rss_bytes': int(fields[21]) * os.sysconf('SC_PAGE_SIZE'),
        }
    except (OSError, ValueError, IndexError):
        return None


def open_stat(pid):
    with open(f'/proc/{pid}/stat') as f: return f.read().rsplit(')',1)[1].split()
