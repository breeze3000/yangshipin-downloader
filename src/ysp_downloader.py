# -*- coding: utf-8 -*-
"""
央视频 / 央视网视频下载器 v1.4（绿色便携版）
=====================
粘贴央视频（yangshipin.cn）或央视网（tv.cctv.com）视频链接，自动识别剧集，勾选下载，显示进度。
v1.2 新增：清晰度选择（央视频 720P/480P，央视网 360P/270P），下载后显示实际分辨率。
v1.3 修复：剧集标题带《书名号》时（如《门捷列夫很忙》第1集）无法识别多集的问题。
v1.4 绿色便携：程序数据写在 exe 同目录 ysp_data（不可写时回退临时目录），
    默认下载目录改为程序目录下 下载\，ffmpeg/ffprobe 优先使用 exe 同目录 bin\ 内的文件。

运行依赖：
    - websocket-client（与浏览器 CDP 通信）
    - Microsoft Edge 或 Google Chrome（本机已安装）
    - ffmpeg / ffprobe（仅央视网链接需要；可放在 exe 同目录 bin\ 下实现免安装）

用法：
    python ysp_downloader.py            启动图形界面
    python ysp_downloader.py --selftest  命令行自检（不开窗口）
"""

import os
import re
import sys
import json
import time
import queue
import shutil
import threading
import subprocess
import urllib.parse
import urllib.request

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "央视频 / 央视网下载器 v1.4"

# 清晰度选项：界面显示名 → 内部代码
QUALITY_OPTIONS = [
    ("自动（最高可用）", "auto"),
    ("超清 720P", "shd"),
    ("高清 480P", "hd"),
    ("流畅 270P", "sd"),
]
# 央视频直链里的码率标识 → 清晰度名
YSP_CODES = {"10002": "480p", "10003": "720p", "10004": "1080p"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
REFERER = "https://www.yangshipin.cn/"


# ============================ 绿色便携化 ============================
def app_dir():
    """程序所在目录（打包后是 exe 所在目录，源码运行是脚本目录）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _pick_work_dir():
    """优先把运行数据放在程序目录下（绿色、可随 U 盘搬走）；不可写时回退临时目录"""
    cand = os.path.join(app_dir(), "ysp_data")
    try:
        os.makedirs(cand, exist_ok=True)
        probe = os.path.join(cand, ".write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return cand
    except Exception:
        fallback = os.path.join(os.environ.get("TEMP", "."), "ysp_downloader")
        os.makedirs(fallback, exist_ok=True)
        return fallback


WORK = _pick_work_dir()
PORTABLE = os.path.normcase(WORK).startswith(os.path.normcase(app_dir()))


# ============================ 依赖加载 ============================
def load_websocket():
    try:
        import websocket
        return websocket
    except Exception:
        pass
    base = app_dir()
    for cand in (os.path.join(base, "pylibs"),
                 os.path.join(base, "_internal", "pylibs"),
                 os.path.join(WORK, "pylibs")):
        if os.path.isdir(cand) and cand not in sys.path:
            sys.path.insert(0, cand)
    try:
        import websocket
        return websocket
    except Exception:
        return None


ws_lib = load_websocket()


# ============================ 工具函数 ============================
def find_browser():
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(p):
            return p
    return None


def parse_link(url):
    """从链接里取出 vid / cid"""
    vid = re.search(r"[?&]vid=([0-9a-zA-Z]+)", url or "")
    cid = re.search(r"[?&]cid=([0-9a-zA-Z]+)", url or "")
    return (vid.group(1) if vid else None, cid.group(1) if cid else None)


def safe_name(s, limit=60):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "", s or "").strip()
    return s[:limit] or "video"


# ---------------------- 央视网（tv.cctv.com）支持 ----------------------
CCTV_REFERER = "https://tv.cctv.com/"


def is_cctv_link(url):
    """是否是央视网站点（tv.cctv.com / tv.cctv.cn 等）"""
    try:
        host = (urllib.parse.urlparse(url or "").netloc or "").lower()
    except Exception:
        return False
    return any(k in host for k in ("cctv.com", "cctv.cn", "cntv.cn"))


def _local_tool(name):
    """绿色版：优先用程序目录 / bin 目录里自带的可执行文件"""
    base = app_dir()
    for c in (os.path.join(base, "bin", name),
              os.path.join(base, name),
              os.path.join(WORK, "bin", name)):
        if os.path.exists(c):
            return c
    return None


def find_ffmpeg():
    p = _local_tool("ffmpeg.exe")
    if p:
        return p
    p = shutil.which("ffmpeg")
    if p:
        return p
    for c in (r"C:\WINDOWS\system32\ffmpeg.exe",
              r"C:\Windows\System32\ffmpeg.exe",
              r"C:\ffmpeg\bin\ffmpeg.exe"):
        if os.path.exists(c):
            return c
    return None


def find_ffprobe():
    p = _local_tool("ffprobe.exe")
    if p:
        return p
    p = shutil.which("ffprobe")
    if p:
        return p
    for c in (r"C:\WINDOWS\system32\ffprobe.exe",
              r"C:\Windows\System32\ffprobe.exe",
              r"C:\ffmpeg\bin\ffprobe.exe"):
        if os.path.exists(c):
            return c
    return None


def probe_resolution(path):
    """读取成片实际分辨率，如 1280×720；没有 ffprobe 时返回空串"""
    ff = find_ffprobe()
    if not ff:
        return ""
    try:
        r = subprocess.run([ff, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        s = (r.stdout or "").strip().splitlines()[0] if (r.stdout or "").strip() else ""
        s = s.replace(",", "×").strip()
        return s if "×" in s else ""
    except Exception:
        return ""


def http_text(url, referer=CCTV_REFERER, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")


def cctv_hls_for(guid, page_url, quality="auto", log=None):
    """按清晰度偏好挑选央视网 m3u8：850 → 640×360，450 → 480×270"""
    order = ("450",) if quality == "sd" else ("850", "450")
    for br in order:
        cand = "https://hls.cntv.lxdns.com/asp/hls/%s/0303000a/3/default/%s/%s.m3u8" % (br, guid, br)
        try:
            if "#EXTM3U" in http_text(cand, referer=page_url, timeout=20):
                if log:
                    log("选用码率档：%s（%s）" % (br, "640×360" if br == "850" else "480×270"))
                return cand
        except Exception:
            continue
    return None


def analyze_cctv(url, log, quality="auto"):
    """央视网视频页：抓 guid → 调官方接口 → 得到 m3u8 与标题

    央视网免费点播源只有两档：850 → 640×360，450 → 480×270（实测 1200/2000 会回退到 270P）
    """
    html = http_text(url, referer="https://tv.cctv.com/")
    guid = None
    for pat in (r'var\s+guid\s*=\s*"([0-9a-fA-F]{32})"',
                r'videoCenterId\s*[=:]\s*["\']([0-9a-fA-F]{32})["\']',
                r'guid\s*[=:]\s*["\']([0-9a-fA-F]{32})["\']'):
        m = re.search(pat, html)
        if m:
            guid = m.group(1)
            break
    if not guid:
        raise RuntimeError("页面里没有找到视频 ID（guid），可能不是视频详情页")

    log("video id: %s" % guid)
    api = "https://vdn.apps.cntv.cn/api/getHttpVideoInfo.do?pid=%s" % guid
    data = json.loads(http_text(api, referer=url))
    if data.get("ack") != "yes":
        raise RuntimeError("官方接口返回失败：%s" % (data.get("tip_msg") or data.get("ack")))

    title = (data.get("title") or "").strip() or "央视网视频"
    try:
        total = float(((data.get("video") or {}).get("totalLength") or 0) or 0)
    except (TypeError, ValueError):
        total = 0.0
    dur = ""
    if total:
        sec = int(total)
        dur = "%d:%02d" % (sec // 60, sec % 60)

    # 选码率：央视网免费源只有 850（640×360）和 450（480×270）两档
    hls = cctv_hls_for(guid, url, quality, log)
    if not hls:
        hls = data.get("hls_url")
    if not hls:
        raise RuntimeError("未取到可用的播放地址")
    if quality != "sd":
        log("提示：央视网免费源最高只有 640×360；如需 720P，请改用央视频（yangshipin.cn）链接下载")

    log("识别到 1 个视频（%s）" % title)
    return {"kind": "cctv", "series": "", "page_url": url, "guid": guid,
            "episodes": [{"no": 1, "title": title, "dur": dur,
                          "hls": hls, "total": total}],
            "first_media": []}


def download_hls(m3u8, dest, total_sec=0, progress=None, stop_flag=None):
    """用 ffmpeg 边拉边封，处理 m3u8"""
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("未找到 ffmpeg，无法处理 m3u8 视频。请把 ffmpeg.exe 放到本程序同目录的 bin\\ 文件夹里")
    tmp = dest + ".part.mp4"
    cmd = [ff, "-y", "-loglevel", "error", "-nostdin",
           "-headers", "Referer: %s\r\nUser-Agent: %s\r\n" % (CCTV_REFERER, UA),
           "-i", m3u8, "-c", "copy", "-bsf:a", "aac_adtstoasc", tmp]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    cancelled = False
    try:
        while True:
            if stop_flag is not None and stop_flag():
                cancelled = True
                break
            if proc.poll() is not None:
                break
            if total_sec and progress and os.path.exists(tmp):
                try:
                    progress(os.path.getsize(tmp), 0)
                except Exception:
                    pass
            time.sleep(1.0)
        if cancelled:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
            time.sleep(0.5)
            try:
                os.remove(tmp)
            except Exception:
                pass
            raise RuntimeError("已取消")
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
    if proc.returncode not in (0, None) or not os.path.exists(tmp):
        err = ""
        try:
            err = (proc.stderr.read() or b"").decode("utf-8", "ignore")[-300:]
        except Exception:
            pass
        raise RuntimeError("ffmpeg 处理失败：%s" % err.strip())
    os.replace(tmp, dest)
    return os.path.getsize(dest)


# ============================ 浏览器控制 ============================
JS_EXPAND = """(function(){
  var els = document.querySelectorAll('div,span,a,li');
  for (var i=0;i<els.length;i++){
    var t = (els[i].innerText||'').trim();
    if (t === '选集' || t === '选集 ') { els[i].click(); return 'opened'; }
  }
  return 'no-tab';
})()"""

# 定位“选集”容器：取同时包含第1集、第2集文本的最小节点，避开推荐位干扰
JS_CONTAINER_FN = """
  function __pickContainer(){
    var nodes = document.querySelectorAll('div,section,ul,ol');
    var best = null, bestLen = 1e9;
    for (var i=0;i<nodes.length;i++){
      var t = nodes[i].innerText || '';
      if (t.indexOf('第1集') >= 0 && t.indexOf('第2集') >= 0){
        if (t.length < bestLen){ bestLen = t.length; best = nodes[i]; }
      }
    }
    return best;
  }
"""

JS_LIST = """(function(){
""" + JS_CONTAINER_FN + """
  var best = __pickContainer();
  if (!best) return '[]';
  var cand = [], all = best.querySelectorAll('div,span,li,a,p');
  for (var i=0;i<all.length;i++){
    var t = (all[i].innerText||'').trim().replace(/\\s+/g,' ');
    t = t.replace(/《[^》]*》/g, '').trim();
    if (t.length > 140) continue;
    var m = t.match(/^(\\d{1,2}:\\d{2})?\\s*第\\s*(\\d+)\\s*集[：:]?\\s*(.*)$/);
    if (!m) continue;
    var title = (m[3]||'').replace(/\\s*\\d{1,2}:\\d{2}\\s*$/,'').trim();
    cand.push({no: parseInt(m[2],10), dur: m[1]||'', title: title, len: t.length});
  }
  var map = {};
  for (var i=0;i<cand.length;i++){
    var k = cand[i].no;
    if (!map[k] || cand[i].len < map[k].len) map[k] = cand[i];
  }
  var out = [];
  for (var k in map) out.push({no: map[k].no, title: map[k].title, dur: map[k].dur});
  out.sort(function(a,b){ return a.no - b.no; });
  return JSON.stringify(out);
})()"""

JS_INFO = """(function(){
  var t = document.body ? document.body.innerText : '';
  return JSON.stringify({title: document.title, text: t.slice(0,800)});
})()"""


def js_click_episode(no):
    return """(function(){
""" + JS_CONTAINER_FN + """
  var best = __pickContainer();
  var scope = best || document;
  var all = scope.querySelectorAll('div,span,li,a,p');
  for (var i=0;i<all.length;i++){
    var t = (all[i].innerText||'').trim().replace(/\\s+/g,' ');
    t = t.replace(/《[^》]*》/g, '').trim();
    if (t.length > 140) continue;
    var m = t.match(/^(\\d{1,2}:\\d{2})?\\s*第\\s*%d\\s*集[：:]?/);
    if (m){ all[i].scrollIntoView(); all[i].click(); return 'OK'; }
  }
  return 'NOTFOUND';
})()""" % no


class Browser(object):
    """通过 CDP 驱动无头浏览器，抓取媒体直链"""

    def __init__(self, port, log=None):
        self.port = port
        self.log = log or (lambda m: None)
        self.proc = None
        self.ws = None
        self.sid = None
        self.mid = 0

    # ---------- 生命周期 ----------
    def start(self):
        if ws_lib is None:
            raise RuntimeError("缺少依赖 websocket-client，请先安装：pip install websocket-client")
        exe = find_browser()
        if not exe:
            raise RuntimeError("未找到 Edge 或 Chrome，请先安装浏览器")
        profile = os.path.join(WORK, "profile_%s" % self.port)
        os.makedirs(profile, exist_ok=True)
        args = [exe, "--headless=new",
                "--remote-debugging-port=%d" % self.port,
                "--user-data-dir=%s" % profile,
                "--no-first-run", "--no-default-browser-check",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-blink-features=AutomationControlled",
                "--mute-audio", "about:blank"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ws_url = None
        for _ in range(60):
            try:
                raw = urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/version" % self.port, timeout=3).read().decode()
                ws_url = json.loads(raw)["webSocketDebuggerUrl"]
                break
            except Exception:
                time.sleep(0.5)
        if not ws_url:
            self.close()
            raise RuntimeError("浏览器启动失败：调试端口未就绪")

        self.ws = ws_lib.create_connection(ws_url, timeout=5, max_size=64 * 1024 * 1024)

    def close(self):
        try:
            if self.ws:
                self.send("Browser.close", {}, wait=2)
        except Exception:
            pass
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ws = None
        try:
            if self.proc:
                self.proc.kill()
        except Exception:
            pass
        self.proc = None

    # ---------- CDP 基础 ----------
    def send(self, method, params=None, session=None, wait=8):
        self.mid += 1
        msg = {"id": self.mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                r = json.loads(self.ws.recv())
            except Exception:
                continue
            if r.get("id") == self.mid:
                return r
        return None

    def open_page(self, url):
        self.send("Target.setDiscoverTargets", {"discover": True})
        r = self.send("Target.createTarget", {"url": "about:blank"})
        tid = (r or {}).get("result", {}).get("targetId")
        r = self.send("Target.attachToTarget", {"targetId": tid, "flatten": True})
        self.sid = (r or {}).get("result", {}).get("sessionId")
        for m in ("Network.enable", "Page.enable", "Runtime.enable"):
            self.send(m, {}, self.sid)
        self.send("Page.navigate", {"url": url}, self.sid, wait=5)

    def navigate(self, url):
        if self.sid:
            self.send("Page.navigate", {"url": url}, self.sid, wait=5)

    def eval(self, expr, wait=10):
        r = self.send("Runtime.evaluate",
                      {"expression": expr, "returnByValue": True}, self.sid, wait=wait)
        try:
            return r["result"]["result"]["value"]
        except Exception:
            return None

    def drain(self, seconds):
        """收集网络请求中的视频流地址"""
        media = []
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                msg = json.loads(self.ws.recv())
            except Exception:
                continue
            if msg.get("method") == "Network.requestWillBeSent":
                u = msg.get("params", {}).get("request", {}).get("url", "")
                if re.search(r"\.(mp4|m3u8|flv)(\?|$)", u):
                    media.append(u)
        seen, out = set(), []
        for u in media:
            k = u.split("?")[0]
            if k in seen:
                continue
            seen.add(k)
            out.append(u)
        return out


# ============================ 抓取流程 ============================
def analyze(browser, url, log):
    """打开页面，读出系列名与剧集清单"""
    browser.open_page(url)
    first = browser.drain(13)

    info_raw = browser.eval(JS_INFO)
    page_text = ""
    try:
        info = json.loads(info_raw or "{}")
        page_text = info.get("text", "") or ""
    except Exception:
        pass

    skip_words = {"推荐", "电视", "赛事", "更多", "首页", "直播", "会员", "登录",
                  "搜索", "我的", "关注", "收藏", "简介", "选集", "看点",
                  "推荐视频", "换一换", "分享", "评论", "下载", "央视频"}
    series = ""
    for line in page_text.split("\n"):
        s = line.strip()
        if not s or len(s) < 2 or len(s) > 30:
            continue
        if s in skip_words or s.endswith("次观看"):
            continue
        if re.match(r"^\d[\d\.]*万?次", s):
            continue
        series = s
        break

    browser.eval(JS_EXPAND)
    browser.drain(3)
    try:
        items = json.loads(browser.eval(JS_LIST) or "[]")
    except Exception:
        items = []

    episodes = []
    for i, it in enumerate(items):
        no = it.get("no") or (i + 1)
        title = it.get("title") or ""
        if title.startswith("：") or title.startswith(":"):
            title = title[1:].strip()
        if not title:
            title = "第%d集" % no
        episodes.append({"no": no, "title": title, "dur": it.get("dur") or ""})

    if not episodes:
        vid, _ = parse_link(url)
        episodes = [{"no": 1, "title": series or (vid or "视频"), "dur": ""}]

    episodes.sort(key=lambda x: x["no"])
    log("识别到 %d 集%s" % (len(episodes), ("（%s）" % series) if series else ""))
    return {"series": series, "episodes": episodes, "page_url": url,
            "first_media": [u for u in first if ".mp4" in u]}


# ---------------------- 清晰度切换（央视频播放器） ----------------------
# 播放器控制条上的清晰度按钮（文本形如“超清”“高清”“蓝光”）
JS_CTRL_BTN = r"""(function(){
  var all = document.querySelectorAll('span,div,a,li');
  var best = null;
  for (var i=0;i<all.length;i++){
    var e = all[i];
    if (e.children.length > 0) continue;
    var t = (e.innerText || e.textContent || '').trim();
    if (t.length > 7) continue;
    if (!/^(蓝光|超清|高清|标清|自动)(\s*\d{3,4}P)?$/.test(t)) continue;
    var r = e.getBoundingClientRect();
    if (r.width <= 0 || r.y < 150) continue;
    best = {t: t, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2)};
  }
  return best ? JSON.stringify(best) : 'NONE';
})()"""


def _js_menu_item(words):
    """在已展开的清晰度菜单里找目标档位（文本如“高清 480P”）"""
    return """(function(){
  var words = %s;
  var all = document.querySelectorAll('span,div,a,li');
  for (var i=0;i<all.length;i++){
    var e = all[i];
    if (e.children.length > 0) continue;
    var t = (e.innerText || e.textContent || '').trim();
    if (!t || t.length > 16) continue;
    for (var k=0;k<words.length;k++){
      if (t.indexOf(words[k]) >= 0){
        var r = e.getBoundingClientRect();
        if (r.width <= 0) continue;
        return JSON.stringify({t: t,
          x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2)});
      }
    }
  }
  return 'NONE';
})()""" % json.dumps(words, ensure_ascii=False)


def _mouse(browser, typ, x, y, button="none", clicks=0):
    browser.send("Input.dispatchMouseEvent",
                 {"type": typ, "x": x, "y": y, "button": button, "clickCount": clicks},
                 browser.sid, wait=3)


def _click(browser, x, y):
    _mouse(browser, "mouseMoved", x, y)
    time.sleep(0.3)
    _mouse(browser, "mousePressed", x, y, "left", 1)
    _mouse(browser, "mouseReleased", x, y, "left", 1)


def current_src(browser):
    """当前播放器 video 元素的 src（带完整 vkey 的直链）"""
    s = browser.eval("(document.querySelector('video')||{}).src||''") or ""
    return s.replace("&amp;", "&")


def quality_of_url(url):
    """从央视频直链文件名判断清晰度"""
    for code, name in YSP_CODES.items():
        if code in (url or ""):
            return name
    return ""


JS_HOVER_VIDEO = r"""(function(){
  var v = document.querySelector('video');
  if (!v) return 'NOV';
  var r = v.getBoundingClientRect();
  var x = r.x + r.width / 2, y = r.y + r.height / 2;
  var node = v;
  for (var i=0;i<4 && node;i++){
    var evs = ['mouseenter','mouseover','mousemove'];
    for (var k=0;k<evs.length;k++){
      node.dispatchEvent(new MouseEvent(evs[k], {bubbles:true, clientX:x, clientY:y}));
    }
    node = node.parentElement;
  }
  return JSON.stringify([Math.round(x), Math.round(y)]);
})()"""


def switch_quality(browser, target, log):
    """点击播放器清晰度菜单切到目标档（target: 'hd' 480P / 'shd' 720P）

    返回切换后的直链；失败返回 None。1080P（fhd）需购买/登录会员，不在此处尝试。
    """
    words = ["高清 480P", "高清480P"] if target == "hd" else ["超清 720P", "超清720P"]
    size = browser.eval("JSON.stringify([window.innerWidth, window.innerHeight])") or "[754,487]"
    try:
        w, h = json.loads(size)
    except Exception:
        w, h = 754, 487

    btn = None
    for attempt in range(3):
        # 让控制条出现：多种轨迹移动鼠标 + 向 video 容器派发事件兜底
        for fx, fy in ((0.4, 0.5), (0.5, 0.62), (0.55, 0.72), (0.45, 0.66)):
            _mouse(browser, "mouseMoved", int(w * fx), int(h * fy))
            time.sleep(0.3)
        pos = browser.eval(JS_HOVER_VIDEO)
        try:
            vx, vy = json.loads(pos or "[]")
            _mouse(browser, "mouseMoved", vx, vy)
        except Exception:
            pass
        time.sleep(0.8)
        raw = browser.eval(JS_CTRL_BTN)
        if raw and raw != "NONE":
            try:
                btn = json.loads(raw)
                break
            except Exception:
                btn = None
        log("清晰度按钮暂未出现，重试 %d/3" % (attempt + 1))
    if not btn:
        log("未找到播放器清晰度按钮，保持默认档")
        return None

    _click(browser, btn["x"], btn["y"])
    time.sleep(1.4)

    raw2 = browser.eval(_js_menu_item(words))
    if not raw2 or raw2 == "NONE":
        log("清晰度菜单未展开或没有目标档位")
        return None
    try:
        item = json.loads(raw2)
    except Exception:
        return None
    _click(browser, item["x"], item["y"])
    log("已点击清晰度：%s" % item["t"])
    time.sleep(3.0)
    src = current_src(browser)
    return src if src.startswith("http") else None


def fetch_episode(browser, page_url, ep, total, log, quality="auto"):
    """切换到指定集并抓取其 mp4 直链（可按需切换清晰度）"""
    if total > 1:
        r = browser.eval(js_click_episode(ep["no"]))
        if r != "OK":
            log("第%d集：选集点击失败，改用直接打开" % ep["no"])
            browser.navigate(page_url)
            media = browser.drain(14)
        else:
            media = browser.drain(16)
    else:
        browser.navigate(page_url)
        media = browser.drain(14)

    mp4 = [u for u in media if ".mp4" in u]
    url = None
    cur = current_src(browser)
    if ".mp4" in cur:
        url = cur
    elif mp4:
        url = mp4[0]
    else:
        m3u8 = [u for u in media if ".m3u8" in u]
        if m3u8:
            raise RuntimeError("仅获取到 HLS(m3u8) 加密流，暂不支持")
        raise RuntimeError("未捕获到视频地址，可能是网络慢或页面结构变化")

    # 清晰度调整：央视频只有 720P（默认）/480P 免登录，270P 与 1080P 不可选
    if quality == "sd" and "270p" not in url:
        log("央视频没有 270P 档，改用 480P")
    want = "hd" if quality in ("hd", "sd") else None
    if want and "10002" not in url:
        new = switch_quality(browser, want, log)
        if new and "10002" in new:
            url = new
        elif quality == "hd":
            log("480P 切换未生效，保持原档下载")

    q = quality_of_url(url)
    if q:
        log("当前清晰度：%s" % q)
    return url


def download(url, dest, progress=None, stop_flag=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": REFERER})
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if stop_flag is not None and stop_flag():
                raise RuntimeError("已取消")
            chunk = r.read(512 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(tmp, dest)
    return os.path.getsize(dest)


# ============================ 图形界面 ============================
class App(object):
    def __init__(self, root):
        self.root = root
        self.browser = None
        self.parsed = None
        self.checked = {}
        self.q = queue.Queue()
        self.busy = False
        self.stop_req = False
        default_out = (os.path.join(app_dir(), "下载") if PORTABLE
                       else os.path.join(os.path.expanduser("~"), "Desktop"))
        try:
            os.makedirs(default_out, exist_ok=True)
        except Exception:
            default_out = os.path.expanduser("~")
        self.out_dir = tk.StringVar(value=default_out)
        self.url_var = tk.StringVar()
        self.quality_var = tk.StringVar(value=QUALITY_OPTIONS[0][0])
        self.status_var = tk.StringVar(value="就绪")
        self._build()
        if PORTABLE:
            self.log("绿色便携模式：数据目录 %s" % WORK)
        else:
            self.log("程序目录不可写，已改用临时数据目录 %s" % WORK)
        self.log("ffmpeg：%s" % (find_ffmpeg() or "未找到（央视网链接需要，可放到程序同目录 bin\\ 下）"))
        self.root.after(120, self._pump)

    # ---------- 界面 ----------
    def _build(self):
        self.root.title(APP_TITLE)
        self.root.geometry("880x640")
        self.root.minsize(760, 560)

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Treeview", rowheight=26)

        pad = dict(padx=10, pady=6)

        # 顶部：链接
        top = ttk.LabelFrame(self.root, text="视频链接")
        top.pack(fill="x", **pad)
        self.entry = ttk.Entry(top, textvariable=self.url_var)
        self.entry.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=10)
        self.btn_parse = ttk.Button(top, text="解析", width=10, command=self.on_parse)
        self.btn_parse.pack(side="left", padx=(0, 10), pady=10)

        # 输出目录
        mid = ttk.Frame(self.root)
        mid.pack(fill="x", padx=10)
        ttk.Label(mid, text="保存到：").pack(side="left")
        ttk.Entry(mid, textvariable=self.out_dir).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(mid, text="选择", width=8, command=self.on_pick_dir).pack(side="left")

        # 剧集列表
        box = ttk.LabelFrame(self.root, text="剧集（点击左侧方框勾选）")
        box.pack(fill="both", expand=True, **pad)
        cols = ("sel", "no", "title", "dur", "status")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", height=10)
        heads = {"sel": ("选择", 52), "no": ("集数", 60), "title": ("标题", 430),
                 "dur": ("时长", 70), "status": ("状态", 130)}
        for c in cols:
            self.tree.heading(c, text=heads[c][0])
            self.tree.column(c, width=heads[c][1],
                             anchor="center" if c in ("sel", "no", "dur") else "w")
        vs = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        vs.pack(side="right", fill="y", pady=8, padx=(0, 8))
        self.tree.bind("<Button-1>", self.on_tree_click)

        # 操作区
        ops = ttk.Frame(self.root)
        ops.pack(fill="x", padx=10)
        ttk.Button(ops, text="全选", width=8, command=lambda: self.set_all(True)).pack(side="left")
        ttk.Button(ops, text="全不选", width=8, command=lambda: self.set_all(False)).pack(side="left", padx=6)
        self.btn_start = ttk.Button(ops, text="开始下载", width=12, command=self.on_start)
        self.btn_start.pack(side="left", padx=(16, 6))
        self.btn_stop = ttk.Button(ops, text="停止", width=8, command=self.on_stop, state="disabled")
        self.btn_stop.pack(side="left")

        # 清晰度
        ttk.Label(ops, text="清晰度：").pack(side="left", padx=(18, 2))
        self.cb_quality = ttk.Combobox(ops, textvariable=self.quality_var, width=15,
                                       state="readonly",
                                       values=[o[0] for o in QUALITY_OPTIONS])
        self.cb_quality.pack(side="left")
        self.cb_quality.bind("<<ComboboxSelected>>", self.on_quality_hint)

        self.pb = ttk.Progressbar(self.root, mode="determinate", maximum=100)
        self.pb.pack(fill="x", padx=10, pady=(8, 2))
        ttk.Label(self.root, textvariable=self.status_var, anchor="w").pack(fill="x", padx=12)

        # 日志
        logbox = ttk.LabelFrame(self.root, text="日志")
        logbox.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(logbox, height=8, wrap="word", state="disabled")
        ls = ttk.Scrollbar(logbox, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=ls.set)
        self.log_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        ls.pack(side="right", fill="y", pady=8, padx=(0, 8))

    # ---------- 日志与线程通信 ----------
    def log(self, msg):
        self.q.put(("log", msg))

    def _pump(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log_text.configure(state="normal")
                    self.log_text.insert("end", "%s  %s\n" % (time.strftime("%H:%M:%S"), payload))
                    self.log_text.see("end")
                    self.log_text.configure(state="disabled")
                elif kind == "status":
                    self.status_var.set(payload)
                elif kind == "progress":
                    done, total = payload
                    if total:
                        self.pb["value"] = done * 100.0 / total
                        self.status_var.set("下载中 %.1f%%（%.1f / %.1f MB）" %
                                            (done * 100.0 / total, done / 1048576.0, total / 1048576.0))
                elif kind == "episodes":
                    self._fill_episodes(payload)
                elif kind == "ep_status":
                    item, text = payload
                    self.tree.set(item, "status", text)
                elif kind == "enable_parse":
                    self.btn_parse.configure(state="normal")
                    self.btn_start.configure(state="normal")
                elif kind == "done":
                    self._finish(payload[0], payload[1])
        except queue.Empty:
            pass
        self.root.after(120, self._pump)

    # ---------- 列表 ----------
    def _fill_episodes(self, parsed):
        self.parsed = parsed
        self.checked = {}
        for i in self.tree.get_children():
            self.tree.delete(i)
        for ep in parsed["episodes"]:
            item = self.tree.insert("", "end", values=(
                "☑", "第%d集" % ep["no"], ep["title"], ep.get("dur") or "—", "待下载"))
            self.checked[item] = True

    def on_tree_click(self, event):
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        item = self.tree.identify_row(event.y)
        if not item:
            return
        cur = not self.checked.get(item, True)
        self.checked[item] = cur
        self.tree.set(item, "sel", "☑" if cur else "☐")

    def set_all(self, flag):
        for item in self.tree.get_children():
            self.checked[item] = flag
            self.tree.set(item, "sel", "☑" if flag else "☐")

    # ---------- 事件 ----------
    def on_pick_dir(self):
        d = filedialog.askdirectory(initialdir=self.out_dir.get() or os.path.expanduser("~"))
        if d:
            self.out_dir.set(d)

    def on_parse(self):
        if self.busy:
            return
        url = self.url_var.get().strip()
        if not url.startswith("http"):
            messagebox.showwarning("提示", "请粘贴完整的视频链接（以 http 开头）")
            return
        if is_cctv_link(url):
            pass
        elif not parse_link(url)[0]:
            messagebox.showwarning("提示", "链接里没有识别到视频 ID（vid），请确认是从央视频页面复制")
            return
        self.busy = True
        self.stop_req = False
        self.btn_parse.configure(state="disabled")
        self.btn_start.configure(state="disabled")
        self.status_var.set("正在解析页面…")
        self.pb["value"] = 0
        threading.Thread(target=self._parse_worker, args=(url, self._quality_code()),
                         daemon=True).start()

    def _parse_worker(self, url, quality="auto"):
        try:
            if is_cctv_link(url):
                self.log("检测到央视网链接，使用官方接口解析")
                parsed = analyze_cctv(url, self.log, quality)
                self.q.put(("episodes", parsed))
                self.q.put(("status", "解析完成，可勾选后开始下载"))
            else:
                if self.browser:
                    try:
                        self.browser.close()
                    except Exception:
                        pass
                    self.browser = None
                self.browser = Browser(port=9341, log=self.log)
                self.browser.start()
                parsed = analyze(self.browser, url, self.log)
                self.q.put(("episodes", parsed))
                self.q.put(("status", "解析完成，可勾选后开始下载"))
        except Exception as e:
            self.q.put(("log", "解析失败：%s" % e))
            self.q.put(("status", "解析失败"))
        finally:
            self.busy = False
            self.q.put(("enable_parse", None))

    def on_start(self):
        if self.busy:
            return
        if not self.parsed:
            messagebox.showinfo("提示", "请先点“解析”")
            return
        all_items = self.tree.get_children()
        eps = (self.parsed or {}).get("episodes") or []
        targets = [(item, eps[i]) for i, item in enumerate(all_items)
                   if self.checked.get(item) and i < len(eps)]
        if not targets:
            messagebox.showinfo("提示", "请至少勾选一集")
            return
        out_dir = self.out_dir.get().strip()
        if not out_dir or not os.path.isdir(out_dir):
            messagebox.showwarning("提示", "保存目录不存在，请重新选择")
            return

        self.busy = True
        self.stop_req = False
        self.btn_start.configure(state="disabled")
        self.btn_parse.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        threading.Thread(target=self._download_worker,
                         args=(targets, out_dir, self._quality_code()), daemon=True).start()

    def _quality_code(self):
        name = self.quality_var.get()
        for label, code in QUALITY_OPTIONS:
            if label == name:
                return code
        return "auto"

    def on_quality_hint(self, event=None):
        code = self._quality_code()
        if code == "auto":
            self.log("清晰度：自动（央视频 720P / 央视网 640×360，均为免费最高档）")
        elif code == "shd":
            self.log("清晰度：超清 720P（央视频可用；央视网只有 640×360）")
        elif code == "hd":
            self.log("清晰度：高清 480P（央视频会切到 480P；央视网仍是 640×360）")
        else:
            self.log("清晰度：流畅 270P（央视网 480×270；央视频没有该档，改用 480P）")
        self.log("说明：央视频蓝光 1080P 需购买或登录会员，工具不代填凭据，故不提供该档")

    def on_stop(self):
        self.stop_req = True
        self.status_var.set("正在停止…")

    def _finish(self, ok, fail):
        self.busy = False
        self.btn_parse.configure(state="normal")
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.pb["value"] = 100 if ok else 0
        self.status_var.set("完成：成功 %d，失败 %d" % (ok, fail))
        self.log("任务结束：成功 %d，失败 %d" % (ok, fail))
        if ok and fail == 0:
            messagebox.showinfo("完成", "全部下载完成，共 %d 个文件" % ok)

    # ---------- 下载线程 ----------
    def _ensure_browser(self, page_url):
        """确保浏览器会话可用（首次下载复用解析时的会话）"""
        if self.browser is not None and getattr(self.browser, "ws", None) is not None:
            return
        self.log("重建浏览器会话…")
        self.browser = Browser(port=9341, log=self.log)
        self.browser.start()
        self.browser.open_page(page_url)
        self.browser.drain(10)
        self.browser.eval(JS_EXPAND)
        self.browser.drain(2)

    def _download_worker(self, items, out_dir, quality="auto"):
        """items: [(tree_item, episode), ...]，tree_item 仅作状态回传的键，不在此线程访问 Tk"""
        ok = fail = 0
        total_eps = self.parsed["episodes"]
        total = len(total_eps)
        series = self.parsed.get("series") or ""
        page_url = self.parsed["page_url"]
        kind = self.parsed.get("kind") or "ysp"
        guid = self.parsed.get("guid") or ""

        try:
            if kind != "cctv":
                self._ensure_browser(page_url)
            for idx, (item, ep) in enumerate(items):
                if self.stop_req:
                    break
                if not ep:
                    continue
                label = "第%d集 %s" % (ep["no"], ep["title"])
                self.q.put(("ep_status", (item, "抓取中…")))
                self.q.put(("status", "[%d/%d] 正在抓取 %s" % (idx + 1, len(items), label)))
                try:
                    if kind == "cctv":
                        hls = ep.get("hls")
                        if guid:
                            want = cctv_hls_for(guid, page_url, quality, self.log)
                            if want and want != hls:
                                self.log("按当前清晰度设置重新选择央视网码率")
                                hls = want
                        name = "%s.mp4" % safe_name(ep["title"], 70)
                        dest = os.path.join(out_dir, name)
                        base, ext = os.path.splitext(dest)
                        n = 1
                        while os.path.exists(dest):
                            dest = "%s(%d)%s" % (base, n, ext)
                            n += 1
                        self.q.put(("ep_status", (item, "下载中…")))
                        self.log("开始下载：%s" % ep["title"])
                        est = int((ep.get("total") or 0) * 110000)  # 按约 880kbps 估算体积
                        download_hls(hls, dest, ep.get("total") or 0,
                                     progress=lambda d, t: self.q.put(("progress", (d, est or 0))),
                                     stop_flag=lambda: self.stop_req)
                        size = os.path.getsize(dest) / 1048576.0
                        res = probe_resolution(dest)
                        self.q.put(("progress", (1, 1)))
                        self.q.put(("ep_status", (item, "完成 %.1f MB %s" % (size, res))))
                        self.log("完成：%s（%.1f MB%s）" %
                                 (name, size, ("，" + res) if res else ""))
                        ok += 1
                        continue

                    url = fetch_episode(self.browser, page_url, ep, total, self.log, quality)
                    self.q.put(("ep_status", (item, "下载中…")))
                    tag = quality_of_url(url) or "720p"
                    name = "%s_第%02d集_%s_%s.mp4" % (
                        safe_name(series or "央视频", 30), ep["no"], safe_name(ep["title"], 50), tag)
                    dest = os.path.join(out_dir, name)
                    base, ext = os.path.splitext(dest)
                    n = 1
                    while os.path.exists(dest):
                        dest = "%s(%d)%s" % (base, n, ext)
                        n += 1
                    download(url, dest,
                             progress=lambda d, t: self.q.put(("progress", (d, t))),
                             stop_flag=lambda: self.stop_req)
                    size = os.path.getsize(dest) / 1048576.0
                    res = probe_resolution(dest)
                    self.q.put(("ep_status", (item, "完成 %.1f MB %s" % (size, res))))
                    self.log("完成：%s（%.1f MB%s）" %
                             (name, size, ("，" + res) if res else ""))
                    ok += 1
                except Exception as e:
                    self.q.put(("ep_status", (item, "失败")))
                    self.log("失败：%s — %s" % (label, e))
                    fail += 1
        finally:
            try:
                if self.browser:
                    self.browser.close()
            except Exception:
                pass
            self.browser = None
            self.q.put(("done", (ok, fail)))


# ============================ 自检 ============================
def selftest():
    print("websocket-client:", "OK" if ws_lib else "MISSING")
    print("browser:", find_browser() or "NOT FOUND")
    print("程序目录:", app_dir())
    print("便携模式:", "是" if PORTABLE else "否（数据目录不可写，已回退临时目录）")
    print("数据目录:", WORK)
    print("ffmpeg:", find_ffmpeg() or "未找到（仅影响央视网链接）")
    print("ffprobe:", find_ffprobe() or "未找到")
    for u in ("https://www.yangshipin.cn/video/home?vid=x000027tf9z&cid=3ltadn3ajukbmwj",
              "https://example.com/a.mp4"):
        print(u, "->", parse_link(u))
    if ws_lib and find_browser():
        b = Browser(port=9343, log=print)
        b.start()
        try:
            parsed = analyze(b, "https://www.yangshipin.cn/video/home?vid=x000027tf9z&cid=3ltadn3ajukbmwj", print)
            print("series:", parsed["series"])
            for ep in parsed["episodes"]:
                print("  ", ep)
        finally:
            b.close()


def main():
    if "--selftest" in sys.argv:
        selftest()
        return
    root = tk.Tk()
    app = App(root)

    def on_close():
        try:
            if app.browser:
                app.browser.close()
        except Exception:
            pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
