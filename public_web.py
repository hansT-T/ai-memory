"""Small, unauthenticated reader for explicit public links in the latest question."""
import http.client
from html.parser import HTMLParser
import ipaddress
import re
import socket
import json
import queue
import threading
import time
from urllib.parse import urljoin, urlsplit, quote, parse_qs, quote_plus

import storage

LIMIT=768*1024
LINK=re.compile(r"""https?://[^\s<>"'，。！？、；：（）【】「」“”\x60]+""",re.I)
REPO=re.compile(r'/([a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100})/?')
PRIVATE_QUERY=re.compile(r'(?i)[?&](?:[^=&]*(?:token|signature|secret|password|credential|api[_-]?key)|key|auth|sig|code)=')


def parse(url):
    if (len(url)>2048 or '\\' in url or any(ord(c)<=32 or ord(c)==127 for c in url)
            or PRIVATE_QUERY.search(url) or storage.redact(url)!=url or '[已隐藏]' in url):
        raise ValueError('链接格式无效或可能含有凭据')
    p=urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username is not None:
        raise ValueError('仅允许公开网页')
    port=443 if p.scheme=='https' else 80
    if p.port is not None and p.port!=port:
        raise ValueError('仅允许标准端口')
    host=p.hostname.encode('idna').decode('ascii').lower().rstrip('.')
    if (not re.fullmatch(r'[a-z0-9.-]+',host) or '.' not in host or '..' in host or
            host.endswith(('.local','.internal','.localhost','.home','.lan','.arpa','.onion'))):
        raise ValueError('仅允许公网域名')
    try:
        ip=ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not public(ip):
            raise ValueError('不允许本机和内网地址')
    return p,host,port


def public(ip):
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback
            and not ip.is_link_local and not ip.is_unspecified and not ip.is_private
            and (ip.version==4 or (ip in ipaddress.ip_network('2000::/3')
                 and not ip.sixtofour and not ip.teredo)))


def links(question):
    # Never follow links found in retrieved memory, generated answers or page content.
    if OFFLINE.search(question):
        return []
    found=[]
    for m in LINK.finditer(question):
        url=m[0].rstrip('.,;:!?)]}').split('#',1)[0]
        try:
            p,host,_=parse(url)
        except ValueError:
            continue
        repo=REPO.fullmatch(p.path) if host=='github.com' else None
        if repo and re.search(r'默认分支|default\s+branch',question,re.I):
            url='https://api.github.com/repos/'+repo[1]
        if url not in found:
            found.append(url)
        if len(found)==2:
            break
    return found


class Text(HTMLParser):
    SKIP={'script','style','svg','noscript','template','iframe'}
    def __init__(self,search=False):
        self.search=search
        super().__init__()
        self.ignore=None
        self.parts=[]

    def handle_starttag(self,tag,attrs):
        if self.search and not self.ignore:
            fields=dict(attrs)
            if tag=='a' and 'result-link' in (fields.get('class') or '').split():
                href=fields.get('href') or ''
                try:
                    p=urlsplit(href)
                    if p.hostname=='duckduckgo.com' and p.path=='/l/':
                        href=parse_qs(p.query).get('uddg',[''])[0]
                    parse(href)
                    self.parts.append('来源 '+href[:500])
                except (ValueError,UnicodeError):
                    pass
        if not self.ignore and tag in self.SKIP:
            self.ignore=tag

    def handle_endtag(self,tag):
        if tag==self.ignore:
            self.ignore=None

    def handle_data(self,data):
        if not self.ignore and data.strip():
            self.parts.append(data.strip())


def addresses_for(host,port):
    addresses=socket.getaddrinfo(host+'.',port,type=socket.SOCK_STREAM)
    # Some VPNs synthesize benchmarking addresses for every hostname. Never
    # connect to those addresses for a user URL. Re-resolve DNS names only.
    fake=(ipaddress.ip_network('198.18.0.0/15'),ipaddress.ip_network('2001:2::/48'))
    if (addresses and re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,63}',host)
            and all(any(ipaddress.ip_address(a[4][0]) in net for net in fake) for a in addresses)):
        resolver=http.client.HTTPSConnection('dns.google',timeout=5)
        try:
            resolver.request('GET','/resolve?name='+host+'&type=A')
            with resolver.getresponse() as res:
                if res.status!=200:
                    raise ValueError('域名解析失败')
                answer=json.loads(res.read(65536))
            addresses=[(socket.AF_INET,socket.SOCK_STREAM,0,'',(str(ipaddress.IPv4Address(a['data'])),port))
                       for a in answer.get('Answer',[]) if a.get('type')==1]
        finally:
            resolver.close()
    if not addresses or not all(public(ipaddress.ip_address(a[4][0])) for a in addresses):
        raise ValueError('不允许访问本机、内网或特殊地址')
    return addresses


def search_url(query):
    return 'https://lite.duckduckgo.com/lite/?q='+quote_plus(query)


def search_query(value):
    q=storage.string(value,160)
    if q and (storage.redact(q)!=q or re.search(
            r'(?i)://|[/\\](users|home|private|etc)[/\\]|[a-z]:\\|@|已隐藏|私钥|密码|密钥|验证码|\d{11,}|\b[\w-]{36,}\b',q)):
        raise ValueError('请只填写简短的公开搜索词，不要包含网址、凭据或私人信息')
    return q


QUALIFIERS=set('latest release stable version official download today weather news date 最新 版本 官网 官方 下载 稳定版 今天 天气 新闻'.split())
SENSITIVE=re.compile(r'(?i)已隐藏|口令|私钥|密码|密钥|验证码|身份证|银行卡|\b(?:password|token|secret|bearer|api[_ -]?key)\b|[\w.+-]+@[\w.-]+|\d{11,}|[/\\](?:users|home|private|etc)[/\\]|[a-z]:\\')
OFFLINE=re.compile(r'(?:不要|不用|禁止|别|无需|不必|不许|勿).{0,5}(?:联网|上网|搜[索一下]|查网)|(?:do not|don.t|no|without) (?:use )?(?:the )?(?:web|internet|search|browse)',re.I)


def keywords(value,question):
    """No free-form model text or retrieved context in host-side searches."""
    query=search_query(value)
    text=LINK.sub(' ',question).casefold()
    words=query.casefold().split()
    if (not words or len(words)>12 or OFFLINE.search(question) or SENSITIVE.search(question)
            or not re.fullmatch(r'[\w .+#-]+',query)
            or not any(w in text and len(w)>1 for w in words)
            or any(w not in text and w not in QUALIFIERS for w in words)):
        raise ValueError('请使用本轮问题中的公开关键词')
    return query


def relevant(query,body):
    # Exclude the search form itself. Require a topic match in the results.
    terms=re.findall(r'[a-z0-9][a-z0-9_.+-]*|[一-鿿]+',query.casefold())
    topics=[t for t in terms if t not in QUALIFIERS and len(t)>1] or terms
    text=body.casefold()
    return any(t in text or (re.fullmatch('[一-鿿]{3,}',t) and
               any(t[i:i+2] in text for i in range(len(t)-1))) for t in topics)


def request(url):
    p,host,port=parse(url)
    addresses=addresses_for(host,port)
    # Connect to the checked numeric address. HTTPS still authenticates the original hostname.
    cls=http.client.HTTPSConnection if p.scheme=='https' else http.client.HTTPConnection
    conn=cls(host,port,timeout=7)
    deadline=time.monotonic()+12
    def dial(*args,**kwargs):
        for family,kind,proto,_,addr in addresses[:4]:
            sock=socket.socket(family,kind,proto)
            try:
                sock.settimeout(max(.1,min(7,deadline-time.monotonic())))
                sock.connect(addr)
                return sock
            except OSError:
                sock.close()
        raise OSError('无法建立公开连接')
    conn._create_connection=dial
    try:
        path=quote(p.path or '/',safe="/%:@-._~!$&'()*+,;=")
        if p.query:
            path+='?'+quote(p.query,safe="/%:@-._~!$&'()*+,;=?")
        conn.request('GET',path,headers={'User-Agent':'ai-memory/1.0','Accept-Encoding':'identity',
            'Accept':'text/html, text/plain, application/json, application/xhtml+xml'})
        with conn.getresponse() as response:
            if response.status in (301,302,303,307,308):
                return urljoin(url,response.getheader('Location') or ''),None
            kind=response.headers.get_content_type()
            if response.status!=200 or kind not in ('text/html','application/xhtml+xml','application/json','text/plain'):
                raise ValueError('网页不可读')
            raw=bytearray()
            while len(raw)<LIMIT:
                if time.monotonic()>deadline:
                    raise TimeoutError()
                chunk=response.read1(min(32768,LIMIT-len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            charset=response.headers.get_content_charset() or 'utf-8'
            body=raw.decode(charset if charset in ('utf-8','gbk','gb18030','big5','windows-1252','iso-8859-1') else 'utf-8','replace')
            if kind in ('text/html','application/xhtml+xml'):
                search=host=='lite.duckduckgo.com' and p.path=='/lite/'
                parser=Text(search)
                parser.feed(body)
                body=' '.join(parser.parts)
                if search:
                    if '来源 https://' not in body and '来源 http://' not in body:
                        raise ValueError('未取得可核验的搜索结果')
                    body=body[body.find('来源 http'):]
                    query=parse_qs(p.query).get('q',[''])[0]
                    if not relevant(query,body):
                        raise ValueError('搜索结果可能与问题无关')
            elif host=='api.github.com' and p.path.startswith('/repos/'):
                data=json.loads(body)
                if isinstance(data,dict) and data.get('default_branch'):
                    body='GitHub 公开仓库 '+data['full_name']+' 的默认分支为 '+data['default_branch']+'。仓库地址 '+data['html_url']
            body=storage.redact(' '.join(body.split())[:12000])
            if not body:
                raise ValueError('未读取到文字')
            return url,body[:6000]
    finally:
        conn.close()


def read(url,active):
    for _ in range(4):
        if not active():
            raise ValueError('已停止')
        nxt,body=request(url)
        if body is not None:
            return nxt,body
        if nxt==url or (urlsplit(url).scheme=='https' and urlsplit(nxt).scheme!='https'):
            break
        url=nxt
    raise ValueError('重定向不可用')


def pages(question,active,query=''):
    """Bound total latency even for a slow resolver or a stalled response."""
    urls=links(question)
    if query:
        urls.insert(0,search_url(search_query(query)))
    if not urls:
        return []
    results=queue.Queue()
    stop=threading.Event()
    def collect(url):
        try:
            for attempt in range(2):
                try:
                    final,body=read(url,lambda:not stop.is_set())
                    results.put((url,final,body))
                    return
                except (OSError,http.client.HTTPException):
                    if stop.is_set():
                        break
            results.put((url,url,''))
        except Exception:
            results.put((url,url,''))
    for url in urls:
        threading.Thread(target=collect,args=(url,),daemon=True).start()
    try:
        deadline=time.monotonic()+30
        done={}
        while len(done)<len(urls) and time.monotonic()<deadline and active():
            try:
                url,final,body=results.get(timeout=.35)
                done[url]=(final,body)
            except queue.Empty:
                pass
        return [done.get(url,(url,'')) for url in urls]
    finally:
        stop.set()
