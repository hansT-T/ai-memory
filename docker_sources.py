"""Create a Compose override from an allowlist. Never mount a client's entire home."""
import json
import os
import sys
from pathlib import Path
from runtime_paths import history_home


def mounts(home):
    files=['.codex/session_index.jsonl']
    for db in ('.codex/state_5.sqlite','.codex/thread_history_1.sqlite',
               '.gemini/antigravity/conversation_summaries.db'):
        files.extend(db+ext for ext in ('','-shm','-wal'))
    dirs=['.codex/sessions','.codex/archived_sessions','.gemini/antigravity/brain']
    for rel in files+dirs:
        src=home/rel
        if not (src.is_file() if rel in files else src.is_dir()):
            continue
        if src.resolve()!=home.resolve()/rel:
            raise ValueError('Refusing symlink: '+rel)
        yield {'type':'bind','source':src.as_posix().replace('$','$$'),
               'target':'/history/'+rel,'read_only':True,'bind':{'create_host_path':False}}


if __name__=='__main__':
    os.umask(0o077)
    volumes=list(mounts(history_home()))
    if not volumes:
        raise SystemExit('No local histories found. Check AI_MEMORY_HISTORY_HOME.')
    service={'volumes':volumes,'environment':{'AI_MEMORY_HISTORY_HOME':'/history'}}
    if sys.platform.startswith('linux') and os.getuid():
        service['build']={'args':{'APP_UID':str(os.getuid()),'APP_GID':str(os.getgid())}}
    target=Path(__file__).with_name('compose.sources.json')
    if target.is_symlink():
        raise SystemExit('Refusing symlink')
    target.write_text(json.dumps({'services':{'ai-memory':service}},indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('Generated compose.sources.json with',len(volumes),'read-only mounts. Review it before use.')
