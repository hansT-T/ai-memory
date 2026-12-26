"""One runner for native service and Docker host. Requests contain data only."""
import threading
import time
import chat_runner as runner
import workspace

wake=threading.Event()


def cycle(exchange,interval=.08):
    job=exchange('claim',None)
    if not job:
        return False
    if 'diff' in job:
        try:
            root,_=workspace.resolve(job['key'])
            text=workspace.diff(root,lambda:True)
        except (OSError,ValueError) as exc:
            text=str(exc) if isinstance(exc,ValueError) else '无法获取差异，请检查 Git 和工作目录'
        exchange('report',dict(diff=job['diff'],text=text))
        return True
    error=''
    if job.get('catalog'):
        models={}
        try:
            models=runner.catalog(job['source'])
        except runner.RunnerError as exc:
            error=str(exc)
        except Exception:
            error='无法加载模型列表，请检查 CLI'
        exchange('report',dict(source=job['source'],catalog=models,error=error))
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
        work=job.get('work') or {}
        if 'action' in work:
            try:
                effect=workspace.execute(work['key'],work['action'],flush)
            except (ValueError,OSError) as exc:
                effect=dict(error=True,output=str(exc) if isinstance(exc,ValueError) else '请检查路径、文件和操作权限')
            result=dict(effect=effect,step=work['step'])
        else:
            result=runner.run(job,flush,flush)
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
            if not cycle(exchange,interval):
                wake.wait(1 if exchange!=local else 5)
        except Exception:
            wake.wait(3)
