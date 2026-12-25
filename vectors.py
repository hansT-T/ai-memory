"""Optional, on-device sentence vectors. Never download a model."""
import ctypes as c
from functools import lru_cache
from pathlib import Path
import re
import sys
import portable_vectors

@lru_cache(maxsize=1)
def library():
    if sys.platform!='darwin':
        return None
    try:
        lib=c.CDLL(str(Path(__file__).with_name('embedding.dylib')))
        lib.encode.argtypes=[c.c_char_p,c.c_int,c.POINTER(c.c_float),c.c_int]
        lib.similarity.argtypes=[c.c_char_p,c.c_char_p,c.c_int]
        lib.similarity.restype=c.c_double
        return lib
    except (OSError,AttributeError):
        return None

def encode(text):
    lib=library()
    if not lib:
        return portable_vectors.encode(text)
    if len(text)>=4:
        out=(c.c_float*1024)()
        zh=bool(re.search('[一-龥]',text))
        n=lib.encode(text[:240].encode(),zh,out,len(out))
        if n:
            return bytes([zh])+bytes(out)[:n*4]
    return b''

def similarity(a,b):
    if not a or not b or len(a)!=len(b) or a[0]!=b[0] or not library():
        return 0
    return library().similarity(a[1:],b[1:],(len(a)-1)//4)

def centered(query, rows):
    """Remove the corpus mean before cosine scoring to reduce common language bias."""
    import math
    lib=library()
    if not lib:
        return portable_vectors.cosine(query,rows)
    if not query:
        return {}
    group={k:v[1:] for k,v in rows.items() if v and len(v)==len(query) and v[0]==query[0]}
    if len(group)<10:
        return {k:similarity(query,rows[k]) for k in group}
    n=(len(query)-1)//4
    total=(c.c_float*n)()
    lib.accumulate.argtypes=[c.POINTER(c.c_float),c.c_char_p,c.c_int]
    lib.accumulate.restype=None
    for v in group.values():
        lib.accumulate(total,v,n)
    mean=bytes((c.c_float*n)(*(x/len(group) for x in total)))
    dot=lambda a,b:lib.similarity(a,b,n)
    q=query[1:]
    mm=dot(mean,mean)
    qm=dot(q,mean)
    qq=max(1-2*qm+mm,1e-8)
    scores={}
    for k,v in group.items():
        vm=dot(v,mean)
        scores[k]=(dot(v,q)-qm-vm+mm)/math.sqrt(qq*max(1-2*vm+mm,1e-8))
    return scores
