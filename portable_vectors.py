"""Offline sparse TF-IDF vectors with a small bilingual developer vocabulary."""
from collections import Counter
import json
import math
import re

# Only explicit synonyms. Do not silently equate unrelated projects or identifiers.
CONCEPTS = {
    'database': r'数据库|\bdatabases?\b',
    'backup': r'备份|\bbackups?\b',
    'restore': r'还原|恢复数据|数据恢复|\brestor(?:e|ing|ation)\b',
    'deploy': r'部署|\bdeploy(?:ed|ing|ments?)?\b',
    'container': r'容器|\bcontainers?\b',
    'install': r'安装|\binstall(?:ation|ing|ed)?\b',
    'startup': r'自启动|开机启动|登录启动|\b(?:autostart|startup)\b',
    'memory': r'记忆|\bmemor(?:y|ies)\b',
    'retrieval': r'检索|搜索|查找|\b(?:search|retrieval|lookup)\b',
    'conversation': r'会话|对话|聊天记录|\b(?:chats?|conversations?)\b',
    'config': r'配置|设置|\b(?:configs?|configuration|settings)\b',
    'latency': r'延迟|时延|\blatency\b',
    'queue': r'队列|\bqueues?\b',
    'sync': r'同步|\bsync(?:hronization|ing)?\b',
    'cache': r'缓存|\bcach(?:es?|ing)\b',
    'migration': r'迁移|\bmigrat(?:e|ing|ions?)\b',
}
PATTERNS = {k: re.compile(v, re.I) for k,v in CONCEPTS.items()}


def concepts(text):
    return {'#'+k for k,p in PATTERNS.items() if p.search(text)}


def encode(text):
    """The prefix prevents mixing sparse features with previous native embeddings."""
    freq=Counter()
    for word in re.findall(r'[a-z][a-z0-9_-]{1,40}|[一-龥]{2,}',text[:240].lower()):
        if word.isascii():
            freq[word]+=1
        else:
            freq.update(word[i:i+2] for i in range(len(word)-1))
    if not freq:
        return b''
    freq.update({k:3 for k in concepts(text[:240])})
    return b'T1'+json.dumps(freq,ensure_ascii=False,separators=(',',':')).encode()


def cosine(query, rows):
    if not query.startswith(b'T1'):
        return {}
    q=json.loads(query[2:])
    df=Counter()
    relevant={}
    count=0
    for key,blob in rows.items():
        if not blob.startswith(b'T1'):
            continue
        doc=json.loads(blob[2:])
        count+=1
        df.update(doc.keys())
        if not q.keys().isdisjoint(doc):
            relevant[key]=doc
    idf={k:1+math.log((1+count)/(1+n)) for k,n in df.items()}

    def normalize(freq):
        weights={k:(1+math.log(n))*idf.get(k,1+math.log(1+count)) for k,n in freq.items()}
        norm=math.sqrt(sum(w*w for w in weights.values())) or 1
        return {k:w/norm for k,w in weights.items()}

    q=normalize(q)
    scores={}
    for key,doc in relevant.items():
        weights=normalize(doc)
        scores[key]=sum(q[t]*weights[t] for t in q.keys() & weights.keys())
    return scores
