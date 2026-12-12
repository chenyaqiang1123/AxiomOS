import time
from runtime import notify
for phase in ('compile','test','wait','compile'):
    notify(phase)
    end=time.monotonic()+.15
    while time.monotonic()<end:
        if phase=='wait': time.sleep(.01)
        else: sum(i*i for i in range(1000))
