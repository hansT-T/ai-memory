"""Run on the Docker host. No HTTP endpoint for raw analysis packets or credentials."""
import argparse
import json
import subprocess
import sys
import time

import model_runner


def bridge(action,data=None):
    cmd=['docker','exec','-i','ai-memory','python','-B','/app/ai_jobs.py',action]
    return subprocess.run(cmd,input=json.dumps(data).encode(),capture_output=True,
                          timeout=30,check=True).stdout


def cycle():
    job=json.loads(bridge('claim'))
    if not job:
        return False
    reply={'task':{'tid':job['tid'],'lease':job['lease']}}
    try:
        reply['result']=model_runner.run(job['source'],job['packet'])
    except model_runner.RunnerError as exc:
        reply['error']=str(exc)
    bridge('finish',reply)
    return True


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--once',action='store_true',help='Check for work once')
    args=parser.parse_args()
    while True:
        try:
            active=cycle()
        except (OSError,ValueError,subprocess.SubprocessError):
            if args.once:
                sys.exit('Docker worker unavailable')
            print('Docker worker unavailable. Retrying.',file=sys.stderr)
            active=False
        if args.once:
            break
        time.sleep(2 if active else 15)
