"""生成并加载当前用户的两个 LaunchAgent。"""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
LOG = Path.home()/'Library/Logs/Homework'
AGENTS = Path.home()/'Library/LaunchAgents'
DOMAIN = f'gui/{os.getuid()}'
SCHEDULE = {'today': range(930, 1051, 10), 'yesterday': [540]}


def config(mode):
    paths = [str(Path(shutil.which(cmd)).parent) for cmd in ('dws', 'node', 'python3')]
    return dict(Label='local.homework.archive.' + mode,
                ProgramArguments=[sys.executable, '-B', str(ROOT/'auto_archive.py'), mode],
                WorkingDirectory=str(ROOT),
                EnvironmentVariables={'PATH': ':'.join(dict.fromkeys(paths + ['/opt/homebrew/bin','/usr/local/bin','/usr/bin','/bin','/usr/sbin','/sbin']))},
                StartCalendarInterval=[dict(Hour=m//60, Minute=m%60) for m in SCHEDULE[mode]],
                StandardOutPath=str(LOG/'archive.log'), StandardErrorPath=str(LOG/'error.log'))


if __name__ == '__main__':
    import pypdf
    LOG.mkdir(parents=True, exist_ok=True)
    AGENTS.mkdir(parents=True, exist_ok=True)
    for mode in SCHEDULE:
        job = config(mode)
        path = AGENTS/(job['Label']+'.plist')
        job_id = DOMAIN+'/'+job['Label']
        path.write_bytes(plistlib.dumps(job))
        subprocess.run(['plutil','-lint',str(path)], check=True)
        if subprocess.run(['launchctl','print',job_id],capture_output=True).returncode == 0:
            subprocess.run(['launchctl','bootout',job_id], check=True)
        subprocess.run(['launchctl','bootstrap',DOMAIN,str(path)], check=True)
        subprocess.run(['launchctl','print',job_id],check=True,capture_output=True)
        print(job_id, job['StartCalendarInterval'])
