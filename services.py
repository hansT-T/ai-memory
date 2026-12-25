"""Per-user autostart. No administrator privileges or system services."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

LABEL = 'local.shiyi.memory'
PLIST = Path.home()/'Library/LaunchAgents'/(LABEL+'.plist')
UNIT = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'systemd/user/ai-memory.service'
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'


def unit_text(argv):
    def escape(s):
        return '"' + s.replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$') + '"'
    command = ' '.join(map(escape,argv))
    return f"""[Unit]
Description=ai-memory local conversation index
[Service]
ExecStart={command}
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=default.target
"""


def windows_command(argv):
    windowless=Path(argv[0]).with_name('pythonw.exe')
    if not windowless.is_file():
        raise RuntimeError('需要 pythonw.exe。也可使用 --no-autostart')
    return [str(windowless),*argv[1:]]


def check(argv):
    if sys.platform=='darwin':
        if PLIST.exists() and argv[-1] not in plistlib.loads(PLIST.read_bytes()).get('ProgramArguments',[]):
            raise RuntimeError('已有其他同名 LaunchAgent')
        if subprocess.run(['launchctl','print','gui/'+str(os.getuid())],capture_output=True).returncode:
            raise RuntimeError('请在已登录的用户桌面运行，或使用 --no-autostart')
    elif sys.platform=='win32':
        import winreg
        cmd=subprocess.list2cmdline(windows_command(argv))
        if len(cmd)>260:
            raise RuntimeError('登录启动路径过长，请使用 --no-autostart')
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
                old,_=winreg.QueryValueEx(key,'ai-memory')
                if old!=cmd and argv[-1] not in old:
                    raise RuntimeError('已有其他同名启动项')
        except FileNotFoundError:
            pass
    elif sys.platform.startswith('linux'):
        if UNIT.exists() and UNIT.read_text(encoding='utf-8')!=unit_text(argv):
            raise RuntimeError('已有不同的 ai-memory.service，请先检查')
        if not shutil.which('systemctl') or subprocess.run(
                ['systemctl','--user','show-environment'],capture_output=True).returncode:
            raise RuntimeError('找不到用户级 systemd，请使用 --no-autostart 或直接运行 main.py')
    else:
        raise RuntimeError('此系统请使用前台模式 main.py')


def start(argv,put):
    app=Path(argv[-1]).parent
    if sys.platform=='darwin':
        uid='gui/'+str(os.getuid())
        spec={'Label':LABEL,'ProgramArguments':argv,'WorkingDirectory':str(app),
              'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':10,'ProcessType':'Background',
              'StandardErrorPath':str(app.parent/'service.log'),'Umask':63}
        put(PLIST,plistlib.dumps(spec))
        if subprocess.run(['launchctl','print',uid+'/'+LABEL],capture_output=True).returncode==0:
            subprocess.run(['launchctl','bootout',uid+'/'+LABEL],check=True)
            time.sleep(0.6)
        subprocess.run(['launchctl','bootstrap',uid,str(PLIST)],check=True)
    elif sys.platform=='win32':
        import winreg
        cmd=windows_command(argv)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
            winreg.SetValueEx(key,'ai-memory',0,winreg.REG_SZ,subprocess.list2cmdline(cmd))
        with (app.parent/'service.log').open('ab') as log:
            subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=log,cwd=app,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        put(UNIT,unit_text(argv).encode())
        for args in (['daemon-reload'],['enable',UNIT.name],['restart',UNIT.name]):
            subprocess.run(['systemctl','--user',*args],check=True)
