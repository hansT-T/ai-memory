"""Foreground entry point shared by desktop, server and Docker."""
import argparse
import os
import sqlite3
import sys


def check_runtime():
    if sys.version_info < (3, 9):
        raise RuntimeError('Python 3.9+ required')
    db = sqlite3.connect(':memory:')
    try:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(text,tokenize='trigram')")
    except sqlite3.Error as exc:
        raise RuntimeError('SQLite with FTS5 trigram required. Use a recent Python or Docker.') from exc
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description='ai-memory local web service')
    parser.add_argument('--port', type=int, default=int(os.getenv('AI_MEMORY_PORT', '17863')))
    parser.add_argument('--data-dir', help='Dedicated directory for database and indices')
    parser.add_argument('--history-home', help='Home containing .codex and .gemini')
    parser.add_argument('--container', action='store_true', help='Bind container interface. Publish only to 127.0.0.1.')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Invalid port')
    if args.data_dir:
        os.environ['SHIYI_HOME'] = args.data_dir
    if args.history_home:
        os.environ['AI_MEMORY_HISTORY_HOME'] = args.history_home
    check_runtime()
    import web
    web.serve('0.0.0.0' if args.container else '127.0.0.1', args.port)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as exc:
        sys.exit('ai-memory: '+str(exc))
