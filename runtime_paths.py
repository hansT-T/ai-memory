"""Host paths and project identifiers. Project paths may belong to a different OS."""
import os
from pathlib import Path, PureWindowsPath
import re
import sys
from urllib.parse import unquote, urlsplit


def data_dir(home=None, platform=None, env=None):
    home = Path.home() if home is None else Path(home)
    platform = platform or sys.platform
    env = os.environ if env is None else env
    if env.get('SHIYI_HOME'):
        return Path(env['SHIYI_HOME']).expanduser().absolute()
    if platform == 'darwin':
        return home / 'Library/Application Support/Shiyi'
    if platform == 'win32':
        return Path(env.get('LOCALAPPDATA') or home / 'AppData/Local') / 'ai-memory'
    return Path(env.get('XDG_DATA_HOME') or home / '.local/share') / 'ai-memory'


def history_home():
    return Path(os.environ.get('AI_MEMORY_HISTORY_HOME') or Path.home()).expanduser().absolute()


def project_path(value):
    """Normalize file URIs, drive letters, extended paths and UNC without filesystem access."""
    if not isinstance(value, str) or not value or '\0' in value:
        return ''
    if value.startswith('file:'):
        try:
            uri = urlsplit(value)
        except ValueError:
            return ''
        if uri.netloc not in ('', 'localhost'):
            return ''
        value = unquote(uri.path)
        if re.match(r'^/[A-Za-z]:[/\\]', value):
            value = value[1:]
    if '\0' in value:
        return ''
    if value.startswith('\\\\?\\UNC\\'):
        value = '\\\\' + value[8:]
    elif value.startswith('\\\\?\\'):
        value = value[4:]
    if re.match(r'^[a-zA-Z]:[/\\]|^\\\\|^//[^/]', value):
        win = PureWindowsPath(value)
        if win.is_absolute():
            return str(win).casefold()
    if value.startswith('/'):
        return value.rstrip('/') or '/'
    return ''
