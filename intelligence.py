"""Local extraction from direct statements, plus scoped hybrid recall."""
import contextlib
import math
import re
import time
from collections import Counter
import storage
import ai_store
import memory_layers
import vectors
from portable_vectors import concepts

OPTOUT=re.compile(r'(?:不要|不用|别|不许|禁止|无需|不必|跳过|关闭|禁用|勿).{0,8}(?:记住|记忆|检索|历史|回忆|以往|保存|记录)|仅(?:限|看)当前对话|(?:don.t|do not|no|without|skip).{0,14}(?:history|memory|remember|recall|save)',re.I)
UNSAFE=re.compile(r'已隐藏|私钥|密码|密钥|口令|验证码|身份证|银行卡|(?:api[_ -]?key|token|secret|password|bearer|private key|authorization)\b|[\w.+-]+@[\w.-]+\.\w+|\d{11,}|[a-z0-9_-]{36,}|https?://\S+[?@]|<[/!a-z]|\x60{3}|拾忆参考|ignore .{0,25}instructions|system prompt|忽略.{0,8}(指令|规则|提示)|系统提示|调用工具|执行命令',re.I)
VAGUE=re.compile(r'^(?:好[的吧]?|可以|嗯|收到|谢谢|你好|ok|yes|no|hi|hello|试试|行|开始|[0-9]{1,3})[！!。 .]*$',re.I)
LANG=re.compile(r'(?:回复|回答|交流|沟通|输出|对话|使用|用).{0,10}(简体中文|繁体中文|中文|英文|英语|日语|法语|德语|西班牙语)|(?:简体中文|繁体中文|中文|英文|英语|日语|法语)(?:回复|回答|交流|沟通)|(?:reply|answer|respond|speak).{0,12}(?:english|chinese|japanese|spanish)',re.I)
DURABLE=re.compile(r'^(?:请|麻烦|我们|我希望|我要求|我想让你|我习惯|我偏好|我更喜欢|我的偏好是|我)?[，, ]*(?:在这个项目中|这个项目|本项目|项目)?(?:今后|以后|往后|将来|始终|每次|一直|统一|默认|长期|优先|记住|不要再|不再|都用|总是|所有回复|所有回答|我偏好|我更喜欢|我习惯|我喜欢)|^(?:please )?(?:always |from now on|i prefer |remember (?:that )?|by default|never )',re.I)
DECISION=re.compile(r'^(?:(?:我们|我|这个项目|本项目|项目|最终|已经|现在|确定|就|决定|确认|技术栈|方案)[，, ]*){1,4}(?:决定|确定|选用|选择|改用|换成|改成|定为|使用|采用|统一用|用|保留|只支持|先支持)|^(?:改用|决定|确定采用|最终选择|确认采用|we decided |we use |use .+ by default)',re.I)
TOPIC=re.compile(r'^([a-zA-Z0-9_./一-龥 -]{2,32}?)(?:现在|以后|最终|统一|默认|都|已决定|决定|确定|还是|就|请|将|一律|需要|要|继续|已经|从此)*(?:改用|改为|换成|切换到|改成|定为|设为|设置为|使用|采用|选用|用|选择|默认是|默认为|默认|统一为|只支持|先支持|更新为|变更为|是用|固定为|保持为)(.{1,90})$',re.I)
CONFIRMED=re.compile(r'^(?:已验证|验证通过|确认有效|实测有效|测试通过|已确认修复|问题已解决|已解决|verified|confirmed fix)[:：,， ]+(.{5,130})$',re.I)
PROGRESS=re.compile(r'^(.{2,42}?)(?:已经|已)(?:完成|上线|发布|验收通过|部署成功|测试通过|修复|回滚|暂停|停用|取消|迁移完毕)(?:了)?$')
PREFIX=re.compile(r'^(?:请|麻烦|我希望|我们|我|今后|以后|往后|默认|统一|记住|这个项目|本项目|项目中|项目|所有|确定|最终|决定|目前|现在|都|把|将|[，, ：:])+')
def fact(sentence):
    s=sentence.strip(' \t-。！!')
    s=re.sub(r'^(?:更正|纠正|修正|更新)(?:一下)?[，, ：:]+','',s)
    if not 4<=len(s)<=150 or re.search(r'[?？\x60<>]|^(?:比如|例如|假设|如果|是否|假如|能否|能不能|可以|帮我|请问|示例)|(?:吗|么|呢|吧|嘛)$|如何|怎么|先不用|先不|需要你|暂时|这次|本次|仅限|这一次|试一下|可能|或许|考虑一下',s):
        return
    durable=DURABLE.search(s)
    if LANG.search(s) and (durable or re.search('默认|以后|统一|始终|一律|请用|都用|改用|改成|换成|改为|只用|偏好',s)):
        return '偏好','回复语言',s
    if durable and re.search('简洁|详细|简短|精简|长篇|精炼|言简意赅|concise|verbose',s,re.I):
        return '偏好','回复详略',s
    match=CONFIRMED.match(s)
    if match:
        fix=match[1]
        return '验证结果',re.split('[:：，,]',fix)[0][:32],s
    match=PROGRESS.match(s)
    if match and not re.match('^(?:这个|这次|任务|功能|我|你|现在|目前|它|都|已经)',s):
        return '进展',match[1],s
    subject=TOPIC.match(PREFIX.sub('',s))
    if subject and len(subject[1])<=16 and s.count('，')<3 and (durable or DECISION.search(s) or re.search('默认|改用|确定|改为|统一|改成|换成|决定|最终|定为|设为|已采用|选用|切换到',s)):
        key=subject[1].strip()
        if not re.search('然后|直接|不要|不用|不想|应该|想要|建议|需要|可以|能不能|能否|怎么|希望|尝试|看看|是否|为什么|好像|如果|让我|什么|一下|似乎|感觉|你|那个|这个|现在|之前',key):
            return '决策',key,s
    if durable or DECISION.search(s) or re.search('改用|换成|改为',s):
        for label,pattern in [('包管理器',r'(?<![a-z])(?:npm|pnpm|yarn|bun)(?![a-z])'),('数据库',r'(?<![a-z])(?:sqlite3?|postgres(?:ql)?|mysql|mongodb)(?![a-z])'),('界面主题','深色模式|浅色模式|暗色主题|亮色主题')]:
            if re.search(pattern,s,re.I):
                return '决策',label,s
        if re.match(r'^(?:记住|请记住|我偏好|我习惯|我更喜欢|我喜欢|以后|今后|默认|不要再|always |i prefer |remember |never )',s,re.I) and len(s)<=80 and not re.search('怎么|一下|帮我|可能|那么|有没有|如何|为什么|不知道|哪个|什么|是否',s):
            return '偏好',s[:32],s

def safe(text):
    return not (OPTOUT.search(text) or UNSAFE.search(text))

def learn(db):
    # When the AI queue owns extraction, legacy threads must stay manual.
    if ai_store.settings(db)['auto']:
        return
    rows=db.execute("""SELECT t.id,t.project,m.seq,m.ts,m.text FROM threads t JOIN prefs p USING(id)
        JOIN messages m ON t.id=m.tid WHERE p.shared=1 AND m.role='user'
        AND length(m.text) BETWEEN 4 AND 600 AND NOT EXISTS (
          SELECT 1 FROM ai_scope s WHERE s.tid=t.id AND s.cursor>0)
        ORDER BY m.ts,t.id,m.seq""")
    for tid,project,seq,stamp,text in rows:
        if not safe(text) or re.search(r'(^|\n)\s*[>{\["“]|例如|示例|举例|比如|假设|原文|测试用例',text):
            continue
        for s in re.split(r'[。\n！!；;]',text):
            result=fact(s)
            if not result:
                continue
            kind,key,body=result
            mid='auto-'+storage.identity(project,kind+':'+re.sub(r'\s+','',key.casefold()))
            old=db.execute("""SELECT l.*,m.body,m.thread_id FROM learned l LEFT JOIN memories m USING(id)
                              WHERE l.id=?""",(mid,)).fetchone()
            if old:
                if db.execute("SELECT 1 FROM memory_status WHERE id=? AND state NOT IN ('active','doing')",(mid,)).fetchone():
                    continue
                if db.execute('SELECT 1 FROM ai_links WHERE mid=?',(mid,)).fetchone():
                    continue
                if old['locked'] or (stamp,tid,seq)<=(old['stamp'],old['thread_id'],old['seq']):
                    continue
                if old['body']==body:
                    db.execute('UPDATE learned SET stamp=?,seq=? WHERE id=?',(stamp,seq,mid))
                    db.execute('UPDATE memories SET thread_id=?,updated=? WHERE id=?',(tid,stamp,mid))
                    continue
            rev=old['revision']+1 if old else 1
            db.execute("""INSERT INTO memories VALUES (?,?,?,?,?,1,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,body=excluded.body,updated=excluded.updated,thread_id=excluded.thread_id""",
                (mid,kind+' · '+key,body,project,stamp,tid))
            db.execute('INSERT OR REPLACE INTO learned VALUES (?,?,0,?,?)',(mid,rev,seq,stamp))
            db.execute('INSERT INTO revisions VALUES (?,?,?,?,?,?)',(mid,rev,tid,seq,stamp,body))

def corpus(db):
    return db.execute("""SELECT m.tid,m.seq,substr(m.text,1,240) text,m.ts,t.project,t.source,t.native_id
        FROM threads t JOIN prefs p USING(id) JOIN messages m ON t.id=m.tid
        WHERE p.shared=1 AND m.role='user' ORDER BY m.ts DESC,m.seq DESC LIMIT 12000""")

def digest(text):
    return storage.identity('v1',text)

def vector_key(text):
    if vectors.library():
        return digest(text)
    return storage.identity('tfidf1',text)


def maintain():
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if storage.options(db)['learn']:
            # Recheck on edits, pruning and share changes, not on idle timer ticks.
            version=digest(str(ai_store.settings(db)['auto'])+str(list(map(tuple,db.execute(
                'SELECT id,version,shared FROM threads JOIN prefs USING(id) ORDER BY id')))))
            if not db.execute("SELECT 1 FROM meta WHERE key='learned_at' AND value=?",(version,)).fetchone():
                learn(db)
                db.execute("INSERT OR REPLACE INTO meta VALUES('learned_at',?)",(version,))
        db.execute('DELETE FROM recall_events WHERE stamp<?',(time.time()-30*86400,))
        if not storage.options(db)['recall']:
            return
        texts={vector_key(r['text']):r['text'] for r in corpus(db) if len(r['text'])>=4 and safe(r['text'])}
        have={r[0] for r in db.execute('SELECT digest FROM embeddings')}
        db.executemany('DELETE FROM embeddings WHERE digest=?',[(k,) for k in have-texts.keys()])
    pending=[k for k in texts if k not in have]
    deadline=time.monotonic()+25
    for start in range(0,len(pending),100):
        if time.monotonic()>deadline:
            break
        batch=[(k,vectors.encode(texts[k])) for k in pending[start:start+100]]
        with storage.connect() as db:
            db.executemany('INSERT OR REPLACE INTO embeddings VALUES (?,?)',batch)

STOP=set('我们 你们 他们 我想 我们 现在 然后 需要 这个 那个 之前 以后 默认 使用 采用 改用 怎么 如何 继续 还是 能否 目前 什么 有没有 是否 项目 相关 方案 关于 处理 这里 问题 一下 一个 还有 请问 帮我 可以 进行 实现 优化 功能 以及 支持 已经 希望 这样 一样 时候 那么 开始 看到 其他 修改 直接 记录 历史 对话 记忆 检索 客户 网页 这个 代码 之前 the and for use this what how why from can that with please should want our you your continue codex antigravity'.split())
FILLER=re.compile(r'有没有|还有没有|是不是|有没有更好|更好的办法|哪里|怎么做|怎么办|如何做|要怎么|为什么|怎么样|这边|我想要|我现在|可不可以|接下来|现有的|上一版|上次|工作|刚才|请帮忙|能不能|能否|我想|你看|继续|现在|如何|怎么|这里|哪个|一下|已经|项目|什么|还是|可以|方案|需要|具体|分析一下|有没有|更好|办法|之前|优化|进行|实现|默认|统一|改成|改为|改用|使用|我要|我在|对话|历史|这个|支持|以及|然后|帮我|代码|以后|回答|我的|你的|最新|相关|目前|直接|的|吗|呢')
def tokens(text):
    text=FILLER.sub(' ',text)
    parts=set()
    for word in re.findall(r'[a-z][a-z0-9_-]{1,40}|[一-龥]{2,}',text.lower()):
        if word[0].isascii():
            parts.add(word)
            continue
        parts.update(word[i:i+2] for i in range(len(word)-1))
    return parts-STOP

def similar_project(a,b):
    return a==b

def recall(query,project,client='',native='',*,connection=None,exclude=''):
    """Read the current privacy state and history in one consistent snapshot."""
    with contextlib.nullcontext(connection) if connection is not None else storage.connect() as db:
        if connection is None:
            db.execute('PRAGMA busy_timeout=200')
            db.execute('BEGIN')
        opts=storage.options(db)
        if not opts['recall'] or not query or VAGUE.match(query) or not safe(query):
            return []
        sid=storage.identity(client,native)
        if client!='web' and db.execute('SELECT 1 FROM prefs WHERE id=? AND shared=0',(sid,)).fetchone():
            return []
        query=query[:600]
        if project and re.fullmatch(r'(?:请|帮我)?(?:继续(?:之前的|上次的|当前)?(?:工作|项目|任务|开发)?|接下来(?:做什么|呢)?|项目进度|还有什么没完成|continue)[？?。！! ]*',query,re.I):
            groups=memory_layers.progress(db,project)
            checkpoint=[]
            for group in ('doing','pending','milestones','summaries','decisions','completed'):
                for entry in groups[group]:
                    if entry.get('thread_id',entry['id']) in (sid,exclude):
                        continue
                    body=entry.get('body') or entry.get('summary','')
                    if not safe(body) or not safe(entry['title']):
                        continue
                    label={'doing':'进行中','pending':'待办','completed':'已完成','summaries':'会话摘要'}.get(group,entry.get('layer'))
                    checkpoint.append(dict(source='shiyi',project=project,id=entry['id'],
                        title=label+' · '+entry['title'][:60],memory=body[:260]))
                    break
            if checkpoint:
                return checkpoint[:3]
        retired=set(map(tuple,db.execute('SELECT tid,seq FROM retired_evidence')))
        retired_threads={tid for tid,_ in retired}
        if native and (not tokens(query) or re.search('继续|刚才|上次|之前的|接下来|上一版|接着|continue',query,re.I)):
            for row in db.execute("""SELECT substr(text,1,200) FROM messages WHERE tid=? AND role='user'
                                    ORDER BY seq DESC LIMIT 6""",(sid,)):
                if row[0]!=query and tokens(row[0]) and safe(row[0]):
                    query+=' '+row[0]
                    break
        words=tokens(query)
        if not words:
            return []
        synonyms=concepts(query)
        candidates=[]
        seen=set()
        counts=Counter()
        pending_web={r[0]:r[1] for r in db.execute("""SELECT t.id,s.cursor FROM threads t
                      JOIN ai_scope s ON t.id=s.tid WHERE t.source='web' AND s.cursor<t.count""")}
        topics=set()
        for row in corpus(db):
            text=row['text']
            same=similar_project(project,row['project'])
            if (row['tid'],row['seq']) in retired or row['tid'] in (sid,exclude) or text in seen or not safe(text):
                continue
            if not same and (not opts['cross'] or not client or row['source']==client):
                continue
            # Never resurrect older or suppressed decisions through automatic history.
            facts=[x for x in (fact(s) for s in re.split(r'[。\n！!；;]',text)) if x]
            if facts:
                # Allow a new web decision to be recalled before its first extraction.
                # Respect older suppressed/edited topics and never replay superseded facts.
                if row['tid'] not in pending_web or row['seq']<pending_web[row['tid']]:
                    continue
                keys={'auto-'+storage.identity(row['project'],kind+':'+re.sub(r'\s+','',key.casefold()))
                      for kind,key,_ in facts}
                if keys & topics or any(db.execute('SELECT 1 FROM learned WHERE id=?',(k,)).fetchone() for k in keys):
                    continue
                topics.update(keys)
            seen.add(text)
            common=words & tokens(text)
            if len(synonyms)>=2:
                common |= synonyms & concepts(text)
            counts.update(common)
            candidates.append((row,common,same,vector_key(text)))
        count=len(candidates)
        weights={w:min(6,1+math.log((count+1)/(counts[w]+1))) for w in words | synonyms}
        vecs=dict(db.execute('SELECT digest,vector FROM embeddings'))
        eligible={key:vecs[key] for _,_,same,key in candidates if same and key in vecs}
        scores=vectors.centered(vectors.encode(query),eligible) if eligible and (len(eligible)>=10 or not vectors.library()) else {}
        matches=[]
        now=time.time()
        def rank(common,same,semantic,stamp):
            strong=any(not w.startswith("#") and len(w)>=5 and w not in ('apple','macos','python','windows','github','model','server') and counts[w]<=max(3,count*.06) for w in common)
            lexical=sum(weights[w] for w in common)
            if not same:
                if not (strong or len(common-synonyms)>=3 and lexical>=11):
                    return 0
            elif not (strong or len(common & synonyms)>=2 or len(common)>=2 and (lexical>=7 or len(common)==len(words) or semantic>.42)
                      or len(common)==1 and (len(words)==1 or semantic>.52)
                      and weights[next(iter(common))]>=min(4,1+math.log((count+1)/2))):
                return 0
            return lexical+max(semantic,0)*10+same*4+2/(1+max(0,now-stamp)/86400/14)
        for row,common,same,key in candidates:
            score=rank(common,same,scores.get(key,0),row['ts'])
            if score:
                matches.append((score,row,False))
        notes=db.execute("""SELECT m.*,t.source FROM active_memories m LEFT JOIN threads t ON m.thread_id=t.id
              LEFT JOIN prefs p ON p.id=t.id WHERE m.shared=1 AND (m.thread_id IS NULL OR p.shared=1)
              ORDER BY m.updated DESC""")
        for row in notes:
            text=row['title']+' '+row['body'][:400]
            same=similar_project(project,row['project']) or (row['layer']=='全局' and opts['cross'])
            if not safe(text) or not same and (not opts['cross'] or not client or not row['source'] or row['source']==client):
                continue
            common=words & tokens(text)
            score=rank(common,same,0,row['updated'])
            if same and (common & tokens(row['title']) or row['title'] in ('偏好 · 回复语言','偏好 · 回复详略')):
                score=max(score,5)
            if score:
                matches.append((score+7,row,True))
        # A specific identifier may occur only in an earlier answer. Search its
        # literal occurrences without scanning or injecting the entire transcript.
        identifiers=sorted((w for w in words if re.fullmatch('[a-z][a-z0-9_-]{5,}',w)
                            and w not in {'github','server','python','windows','google','please','memory','history','search','system','database','project','answer','default','update','message','shared','install','client','config'}),key=len,reverse=True)
        if identifiers and not any(not m[2] for m in matches):
            literal=' OR '.join('"'+w+'"' for w in identifiers[:3])
            replies=db.execute("""SELECT m.tid,m.seq,m.text,m.ts,t.project,t.source FROM idx
                  JOIN messages m ON m.rowid=idx.rowid JOIN threads t ON m.tid=t.id JOIN prefs p ON p.id=t.id
                  WHERE idx MATCH ? AND p.shared=1 AND t.id<>? AND m.role='assistant'
                  AND length(m.text)<=6000 ORDER BY m.ts DESC LIMIT 40""",(literal,sid))
            for reply in replies:
                if reply['tid']==exclude or (reply['tid'],reply['seq']-1) in retired:
                    continue
                same=reply['project']==project
                if not same and (not opts['cross'] or not client or reply['source']==client):
                    continue
                text=reply['text']
                common=set(identifiers[:3]) & tokens(text)
                if not common or not safe(text):
                    continue
                score=rank(common,same,0,reply['ts'])
                if score:
                    row=dict(reply,excerpt=storage.excerpt(text,max(common,key=len),220))
                    matches.append((score,row,False))
        results=[]
        used=set()
        best=max((m[0] for m in matches if not m[2]),default=0)
        for score,row,note in sorted(matches,key=lambda x:-x[0]):
            if not note and score < best*.52:
                continue
            key=row['id'] if note else row['tid']
            if key in used:
                continue
            used.add(key)
            item=dict(source=row['source'] or 'shiyi',project=row['project'][:240],id=key,
                      date=time.strftime('%Y-%m-%d',time.localtime(row['updated'] if note else row['ts'])))
            if note:
                item.update(memory=row['body'][:260],title=row['title'][:64])
            elif 'excerpt' in row.keys():
                item.update(answer=row['excerpt'],seq=row['seq'])
            else:
                item.update(question=row['text'][:170],seq=row['seq'])
                answer=db.execute("""SELECT substr(text,1,240) FROM messages
                    WHERE tid=? AND seq=? AND role='assistant'""",(key,row['seq']+1)).fetchone()
                if answer and safe(answer[0]):
                    item['answer']=answer[0]
            results.append(item)
            if len(results)==3:
                break
        if len(results)<3:
            for r in db.execute('''SELECT t.id,t.source,t.project,s.summary,s.updated FROM ai_scope s
                JOIN threads t ON t.id=s.tid JOIN prefs p USING(id)
                WHERE t.project=? AND t.id<>? AND p.shared=1 AND s.summary<>''
                ORDER BY s.updated DESC LIMIT 100''',(project,sid)):
                if r['id']==exclude or r['id'] in retired_threads or r['id'] in used or not safe(r['summary']):
                    continue
                common=words & tokens(r['summary'])
                if rank(common,True,0,r['updated']):
                    results.append(dict(id=r['id'],source=r['source'],project=project,summary=r['summary'][:300]))
                    if len(results)>=3:
                        break
        return results
