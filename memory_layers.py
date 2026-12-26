"""Non-destructive memory classification, expiry and project checkpoints."""
import time

LAYERS=('全局','项目','技术知识','决策','进展','临时','待办')
STATES=('active','doing','done','archived')
WEEK=7*86400

# Keep the existing memories, learned keys, source links and revisions intact.
# The clock is evaluated on every read, even while the worker is paused.
SCHEMA="""
CREATE TABLE IF NOT EXISTS memory_profile(
 id TEXT PRIMARY KEY,layer TEXT NOT NULL,state TEXT NOT NULL,expires REAL,changed REAL NOT NULL
);
CREATE VIEW IF NOT EXISTS memory_catalog AS
 SELECT m.*,coalesce(p.layer,CASE
    WHEN title LIKE '待办%' THEN '待办'
    WHEN title LIKE '进展 · %' THEN '进展'
    WHEN title LIKE '决策 · %' THEN '决策'
    WHEN title LIKE '临时 · %' THEN '临时'
    WHEN title LIKE '技术知识 · %' OR title LIKE '解决方案 · %' OR title LIKE '经验 · %'
         OR title LIKE '环境 · %' THEN '技术知识'
    ELSE '项目' END) layer,
    coalesce(p.state,'active') saved_state,
    CASE WHEN p.id IS NULL AND title LIKE '临时 · %' THEN m.updated+604800 ELSE p.expires END expires,
    coalesce(p.changed,m.updated) changed
 FROM memories m LEFT JOIN memory_profile p ON p.id=m.id;
CREATE VIEW IF NOT EXISTS memory_status AS
 SELECT *,CASE WHEN saved_state='archived' THEN 'archived'
               WHEN expires<=CAST(strftime('%s','now') AS INTEGER) THEN 'expired'
               ELSE saved_state END state FROM memory_catalog;
CREATE VIEW IF NOT EXISTS visible_memories AS
 SELECT c.* FROM memory_status c JOIN shared_memories s USING(id)
 WHERE c.state IN ('active','doing','done');
CREATE VIEW IF NOT EXISTS active_memories AS
 SELECT * FROM visible_memories WHERE state<>'done';
CREATE VIEW IF NOT EXISTS retired_evidence AS
 SELECT r.tid,r.seq FROM revisions r JOIN learned l USING(id)
 LEFT JOIN active_memories a USING(id) WHERE r.revision<>l.revision OR a.id IS NULL
 UNION SELECT thread_id,seq FROM memories JOIN learned USING(id)
 WHERE id NOT IN (SELECT id FROM active_memories);
"""


def update(db,mid,values):
    row=db.execute('SELECT * FROM memory_status WHERE id=?',(mid,)).fetchone()
    if not row:
        raise ValueError('记忆已移除')
    layer=values.get('layer',row['layer'])
    state=values.get('state',row['saved_state'])
    if layer not in LAYERS or state not in STATES:
        raise ValueError('无效的记忆分类或状态')
    if layer!='待办' and state in ('doing','done'):
        raise ValueError('仅待办可设置工作状态')
    expires=row['expires']
    now=time.time()
    if 'days' in values:
        days=values['days']
        if type(days)!=int or not 0<=days<=3650:
            raise ValueError('有效期应为 0–3650 天')
        expires=now+days*86400 if days else None
    elif layer!=row['layer']:
        expires=now+WEEK if layer=='临时' else None
    elif row['state']=='expired' and state=='active':
        expires=now+WEEK if layer=='临时' else None
    if layer=='临时' and not expires:
        expires=now+WEEK
    db.execute('INSERT OR REPLACE INTO memory_profile VALUES(?,?,?,?,?)',
               (mid,layer,state,expires,now))


def progress(db,project):
    """Build a live project view without caching copies of private material."""
    result=dict(doing=[],pending=[],completed=[],decisions=[],milestones=[],summaries=[])
    for row in db.execute("""SELECT id,thread_id,title,substr(body,1,400) body,layer,state,
                    max(updated,changed) stamp FROM visible_memories
                    WHERE project=? AND layer IN ('待办','进展','决策') ORDER BY stamp DESC""",(project,)):
        group={'决策':'decisions','进展':'milestones'}.get(row['layer'])
        if not group:
            group={'active':'pending','doing':'doing','done':'completed'}[row['state']]
        if len(result[group])<12:
            result[group].append(dict(row))
    result['summaries']=[dict(r) for r in db.execute("""SELECT t.id,t.title,t.source,s.updated stamp,s.summary
        FROM ai_scope s JOIN threads t ON t.id=s.tid JOIN prefs p USING(id)
        WHERE p.shared=1 AND t.project=? AND s.summary<>''
        AND NOT EXISTS(SELECT 1 FROM retired_evidence r WHERE r.tid=t.id)
        ORDER BY s.updated DESC LIMIT 6""",(project,))]
    return result
