"""Encode task-phase map entries for a future authorized BPF loader."""
import struct
PHASES = {'plan':0,'compile':1,'test':2,'wait':3}
def encode(tgid, phase):
    if type(tgid) is not int or not 0 < tgid <= 0xffffffff:
        raise ValueError('invalid TGID')
    if phase not in PHASES: raise ValueError('invalid phase')
    return struct.pack('=I',tgid),struct.pack('=I',PHASES[phase])
