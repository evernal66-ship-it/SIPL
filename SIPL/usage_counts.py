"""自愿的产品改进统计。只接受预先定义的计数，不读取学习库、账号或录音。"""
from pathlib import Path
import json
import os
import re
import threading
import httpx

# SIPL 公用版接收端。另行发布请改为自己的已验证地址，或置空禁用。用户确认前不发送。
ENDPOINT = 'https://sipl-insights.sipl-learning.workers.dev/v1/counts'
CHAPTERS = (1, 2, 3, 4, 5, 7, 8)
COUNTS = ('audio', 'teacher', 'guide', 'library', 'practice', 'helpful', 'unclear') + tuple(
    f'c{ch}_{status}' for ch in CHAPTERS for status in ('right','wrong','written'))
ENDPOINT_RE = re.compile(r'https://sipl-insights(?:-[a-z0-9-]{1,24})?\.[a-z0-9-]+\.workers\.dev/v1/counts')

class UsageCounts:
    """同意后从零起算。增量仅存在进程内，最多每三分钟一次，失败丢弃，不回补历史。"""
    def __init__(self, root, *, endpoint=ENDPOINT, transport=None, delay=180):
        self.path = Path(root)/'privacy-v1.json'
        self.endpoint = endpoint if ENDPOINT_RE.fullmatch(endpoint or '') else ''
        self.transport = transport
        self.lock = threading.RLock()
        self.delay = delay
        self.timer = None
        self.closed = False
        self.version = 0
        self.queue = {}
        self.enabled = self.protected = self.seen = False
        try:
            prefs = json.loads(self.path.read_text('utf8'))
            self.seen = prefs.get('seen') is True
            self.protected = prefs.get('protected') is True
            self.enabled = bool(self.endpoint and self.seen and not self.protected
                        and prefs.get('consent') == 'counts-v1' and prefs.get('target') == self.endpoint)
        except (ValueError, AttributeError, OSError, RecursionError):
            pass

    def status(self):
        with self.lock:
            return {'intro_seen':self.seen, 'improve':self.enabled, 'protected':self.protected,
                    'available':bool(self.endpoint), 'receiver':self.endpoint.split('/')[2] if self.endpoint else ''}

    def configure(self, *, improve=None, protected=None, intro=False):
        with self.lock:
            if intro and self.seen:return self.status()
            secure = self.protected if protected is None else protected is True
            optin = self.enabled if improve is None else improve is True
            if optin and not secure and not self.endpoint:
                raise ValueError('此版本未连接统计服务，保持本机模式。')
            on = bool(optin and self.endpoint and not secure)
            prefs = dict(seen=True,protected=secure,consent='counts-v1' if on else '',
                         target=self.endpoint if on else '')
            if not on:
                self.enabled=False
                self._cancel()
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix('.part')
            tmp.write_text(json.dumps(prefs,sort_keys=True),encoding='utf8')
            os.replace(tmp,self.path)
            self.enabled, self.protected, self.seen=on, secure, True
            return self.status()

    def _cancel(self):
        self.version += 1
        if self.timer is not None:self.timer.cancel()
        self.timer=None
        self.queue.clear()

    def increment(self, key):
        with self.lock:
            if self.closed or not self.enabled or self.protected or key not in COUNTS:return
            self.queue[key] = min(500, self.queue.get(key, 0) + 1)
            if self.timer is None:
                self.timer=threading.Timer(self.delay,self.flush,(self.version,))
                self.timer.daemon=True
                self.timer.start()

    def answer(self, section, status):
        ch=str(section).split('.')[0]
        kind={'right':'right','guess':'right','fix':'right','guided':'right','wrong':'wrong','pending':'written'}.get(status)
        if kind and ch in ('1','2','3','4','5','7','8'):self.increment('c'+ch+'_'+kind)

    def flush(self,version=None):
        with self.lock:
            if version is not None and version!=self.version:return
            if not self.enabled or self.protected or not self.queue or not self.endpoint:return
            # 重建白名单，既不序列化用户对象，也不添加时间、ID、模型名等字段。
            data={k:self.queue[k] for k in COUNTS if type(self.queue.get(k)) is int and 0<self.queue[k]<=500}
            self._cancel()
            if not data:return
            try:
                with httpx.Client(transport=self.transport,trust_env=False,follow_redirects=False,
                                  timeout=httpx.Timeout(2.,connect=1.5)) as client:
                    with client.stream('POST',self.endpoint,json={'v':1,'counts':data},
                                       headers={'User-Agent':'SIPL','Accept':'application/json'}):
                        pass
            except (OSError, httpx.HTTPError, ValueError):
                pass

    def stop(self):
        with self.lock:
            self.closed=True
            self.flush()
            self._cancel()

