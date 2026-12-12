import json, pathlib, platform
p=pathlib.Path('/sys/kernel/sched_ext/state')
print(json.dumps({'kernel':platform.release(),'sched_ext_state':p.read_text().strip() if p.exists() else None,'available_interface':p.exists(),'integration':'not implemented'}))
