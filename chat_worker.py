"""One runner for native service and Docker host. Requests contain data only."""
import threading
import time
import chat_runner as runner
import quota

wake=threading.Event()


def check_limits(exchange,job):
    # Never block the chat worker on a slow usage endpoint.
    try:
        result=quota.read(job['source'])
    except Exception:
        result=dict(login='unknown',windows=[])
    try:
        exchange('report',dict(job,result=result))
    except Exception:
        # The lease expires if the Docker bridge went offline.
        return


def start_limits(exchange,job):
    threading.Thread(target=check_limits,args=(exchange,job),daemon=True).start()


def cycle(exchange,interval=.08,background=False):
    job=exchange('claim',None)
    if not job:
        return False
    error=''
    if job.get('quota'):
        if background:
            start_limits(exchange,job)
        else:
            check_limits(exchange,job)
        return True
    if job.get('catalog'):
        models,efforts={},{}
        try:
            models,efforts=runner.catalog(job['source'],job.get('previous'))
        except runner.RunnerError as exc:
            error=str(exc)
        except Exception:
            error='无法加载模型列表，请检查 CLI'
        exchange('report',dict(source=job['source'],catalog=models,efforts=efforts,error=error))
        return True

    key=dict(turn=job['turn'],lease=job['lease'])
    last=0
    def flush(text=None):
        nonlocal last
        now=time.monotonic()
        if now-last<(interval if text is not None else max(.35,interval)):
            return True
        last=now
        valid=exchange('report',dict(key,answer=text) if text is not None else key)
        if not valid:
            raise runner.Stopped()
        return True
    try:
        def register(native,via=''):
            if not exchange('report',dict(key,session=native,via=via)):
                raise runner.Stopped()
        def notice(message):
            if not exchange('report',dict(key,notice=message)):
                raise runner.Stopped()
        result=runner.run(dict(job,register=register,notice=notice),flush,flush)
    except runner.Stopped:
        return True
    except runner.RunnerError as exc:
        result=dict(error=str(exc))
    except Exception:
        result=dict(error=runner.FAILED)
    exchange('report',dict(key,**result))
    return True


def local(op,payload):
    import chat_store
    return chat_store.claim() if op=='claim' else chat_store.report(payload)


def worker(exchange=local,interval=.08):
    while True:
        try:
            wake.clear()
            if not cycle(exchange,interval,background=True):
                wake.wait(1 if exchange!=local else 5)
        except Exception:
            wake.wait(3)
