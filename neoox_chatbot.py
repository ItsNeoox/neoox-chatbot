# -*- coding: utf-8 -*-
"""
Neoox Chatbot v2 — IA de discussion intelligente.
Interface web moderne (pywebview / WebView2), streaming mot par mot,
conversations sauvegardées dans %APPDATA%\\NeooxChatbot (renommage, suppression).
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import urllib.request
import urllib.error

import webview

__VERSION__ = "2.1.0"

# Dépôt GitHub utilisé pour les mises à jour automatiques.
UPDATE_OWNER = "ItsNeoox"  # compte GitHub qui héberge les mises à jour
UPDATE_REPO = "neoox-chatbot"

API_URL = "https://text.pollinations.ai/openai"

SYSTEM_PROMPT = (
    "Tu es Neoox, une intelligence artificielle amicale, intelligente et serviable, "
    "créée par Neoox. Tu discutes naturellement, tu réponds aux questions avec précision "
    "et tu peux aider sur tous les sujets : culture générale, code, jeux vidéo, écriture, "
    "maths, idées créatives, etc. Réponds toujours dans la langue de l'utilisateur "
    "(par défaut le français). Utilise du Markdown quand c'est utile (listes, **gras**, "
    "blocs de code). Sois clair, chaleureux et concis, sauf si on te demande des détails."
)

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NeooxChatbot")
CONV_DIR = os.path.join(APP_DIR, "conversations")
os.makedirs(CONV_DIR, exist_ok=True)

WINDOW = None


# ---------------------------------------------------------------- stockage
def _conv_path(cid):
    return os.path.join(CONV_DIR, cid + ".json")


def _load_conv(cid):
    try:
        with open(_conv_path(cid), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_conv(conv):
    with open(_conv_path(conv["id"]), "w", encoding="utf-8") as f:
        json.dump(conv, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- pont JS
def _js(fn, *args):
    if WINDOW is not None:
        code = fn + "(" + ",".join(json.dumps(a, ensure_ascii=False) for a in args) + ")"
        try:
            WINDOW.evaluate_js(code)
        except Exception:
            pass


# ---------------------------------------------------------------- IA
def _build_messages(conv):
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    msgs += conv["messages"][-24:]
    return msgs


def _stream_request(conv, on_chunk):
    """Streaming SSE : appelle on_chunk pour chaque morceau, renvoie le texte complet."""
    payload = json.dumps({
        "model": "openai",
        "messages": _build_messages(conv),
        "stream": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=payload,
        headers={"Content-Type": "application/json",
                 "Accept": "text/event-stream",
                 "User-Agent": "NeooxChatbot/2.0"})
    full = []
    with urllib.request.urlopen(req, timeout=120) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0]["delta"].get("content", "")
            except (ValueError, KeyError, IndexError):
                continue
            if delta:
                full.append(delta)
                on_chunk(delta)
    text = "".join(full).strip()
    if not text:
        raise ValueError("réponse vide")
    return text


def _plain_request(conv):
    """Requête classique (sans streaming), utilisée en secours."""
    payload = json.dumps({
        "model": "openai",
        "messages": _build_messages(conv),
    }).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=payload,
        headers={"Content-Type": "application/json",
                 "User-Agent": "NeooxChatbot/2.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["choices"][0]["message"]["content"].strip()
    if not text:
        raise ValueError("réponse vide")
    return text


def _generate(cid):
    conv = _load_conv(cid)
    if conv is None:
        return
    text = None
    try:
        text = _stream_request(conv, lambda d: _js("window.__chunk", cid, d))
    except Exception:
        try:
            text = _plain_request(conv)
            # pas de vrai streaming dispo -> on affiche quand même mot par mot
            for piece in re.split(r"(\s+)", text):
                if piece:
                    _js("window.__chunk", cid, piece)
                    time.sleep(0.015)
        except Exception:
            text = None

    if text:
        conv["messages"].append({"role": "assistant", "content": text})
        conv["updated"] = time.time()
        _save_conv(conv)
        _js("window.__done", cid, True, text)
    else:
        _js("window.__done", cid, False,
            "Impossible de contacter le serveur IA. Vérifie ta connexion Internet puis réessaie.")


# ---------------------------------------------------------------- mise à jour auto
def _parse_ver(s):
    nums = re.findall(r"\d+", s)[:3]
    return tuple(int(n) for n in nums) if nums else (0,)


def _update_tmp_path():
    return os.path.join(tempfile.gettempdir(), "neoox_update.exe")


def _check_update():
    """Vérifie la dernière release GitHub ; télécharge le nouvel exe si plus récent."""
    if not UPDATE_OWNER or not getattr(sys, "frozen", False):
        return
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/%s/releases/latest" % (UPDATE_OWNER, UPDATE_REPO),
            headers={"User-Agent": "NeooxChatbot/" + __VERSION__,
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            rel = json.load(resp)
        latest = rel.get("tag_name", "")
        if _parse_ver(latest) <= _parse_ver(__VERSION__):
            return
        asset = next((a for a in rel.get("assets", [])
                      if a.get("name", "").lower().endswith(".exe")), None)
        if not asset:
            return
        ver = latest.lstrip("vV")
        _js("window.__updateFound", ver)
        dl = urllib.request.Request(
            asset["browser_download_url"],
            headers={"User-Agent": "NeooxChatbot/" + __VERSION__})
        tmp = _update_tmp_path()
        with urllib.request.urlopen(dl, timeout=300) as src, open(tmp, "wb") as out:
            while True:
                chunk = src.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        _js("window.__updateReady", ver)
    except Exception:
        pass


def _updater_thread():
    time.sleep(3)      # laisse l'interface se charger d'abord
    _check_update()


# ---------------------------------------------------------------- API exposée au JS
class Api:
    def get_version(self):
        return __VERSION__

    def apply_update(self):
        """Remplace l'exe par la nouvelle version via un script batch, puis redémarre."""
        exe = sys.executable
        tmp = _update_tmp_path()
        if not (getattr(sys, "frozen", False) and os.path.exists(tmp)):
            return False
        bat = os.path.join(tempfile.gettempdir(), "neoox_update.bat")
        with open(bat, "w", encoding="ascii", errors="ignore") as f:
            f.write('@echo off\n'
                    ':retry\n'
                    'timeout /t 1 /nobreak >nul\n'
                    'copy /y "%s" "%s" >nul 2>&1\n' % (tmp, exe) +
                    'if errorlevel 1 goto retry\n'
                    'del "%s" >nul 2>&1\n' % tmp +
                    'start "" "%s"\n' % exe +
                    'del "%~f0"\n')
        subprocess.Popen(["cmd", "/c", bat],
                         creationflags=0x08000000)  # CREATE_NO_WINDOW
        threading.Timer(0.5, lambda: os._exit(0)).start()
        return True

    def list_conversations(self):
        items = []
        for name in os.listdir(CONV_DIR):
            if not name.endswith(".json"):
                continue
            conv = _load_conv(name[:-5])
            if conv:
                items.append({"id": conv["id"], "title": conv.get("title", "Discussion"),
                              "updated": conv.get("updated", 0)})
        items.sort(key=lambda c: -c["updated"])
        return items

    def load_conversation(self, cid):
        return _load_conv(cid)

    def new_conversation(self):
        conv = {"id": uuid.uuid4().hex[:12], "title": "Nouvelle discussion",
                "created": time.time(), "updated": time.time(), "messages": []}
        _save_conv(conv)
        return conv

    def rename_conversation(self, cid, title):
        conv = _load_conv(cid)
        if conv:
            title = title.strip()[:60]
            if title:
                conv["title"] = title
                _save_conv(conv)
        return True

    def delete_conversation(self, cid):
        try:
            os.remove(_conv_path(cid))
        except OSError:
            pass
        return True

    def send_message(self, cid, text):
        conv = _load_conv(cid)
        if conv is None:
            return None
        conv["messages"].append({"role": "user", "content": text})
        if sum(1 for m in conv["messages"] if m["role"] == "user") == 1:
            auto = re.sub(r"\s+", " ", text.strip())
            conv["title"] = auto[:45] + ("…" if len(auto) > 45 else "")
        conv["updated"] = time.time()
        _save_conv(conv)
        threading.Thread(target=_generate, args=(cid,), daemon=True).start()
        return conv["title"]


# ---------------------------------------------------------------- interface
HTML = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<style>
:root{
  --bg:#0a0c13; --side:#0e111b; --panel:#141827; --panel2:#181d30;
  --border:#232a40; --border2:#2d3552;
  --text:#e9ecf5; --dim:#8a91aa; --dim2:#5c6379;
  --g1:#6366f1; --g2:#8b5cf6; --g3:#d946ef;
  --user-grad:linear-gradient(135deg,#5b63f0 0%,#8b5cf6 100%);
  --logo-grad:linear-gradient(135deg,#6366f1 0%,#8b5cf6 55%,#d946ef 100%);
}
*{margin:0;padding:0;box-sizing:border-box}
html,body{height:100%}
body{background:var(--bg);color:var(--text);
  font-family:'Segoe UI Variable Text','Segoe UI',system-ui,sans-serif;
  font-size:14.5px;display:flex;overflow:hidden;user-select:none}
::-webkit-scrollbar{width:8px;height:8px}
::-webkit-scrollbar-thumb{background:#2a3148;border-radius:8px}
::-webkit-scrollbar-thumb:hover{background:#39415e}
::-webkit-scrollbar-track{background:transparent}

/* ---------- Sidebar ---------- */
#sidebar{width:272px;min-width:272px;background:var(--side);border-right:1px solid var(--border);
  display:flex;flex-direction:column;padding:14px 10px 10px}
.side-head{display:flex;align-items:center;gap:10px;padding:4px 8px 14px}
.side-head .brand{font-size:17px;font-weight:700;letter-spacing:.3px;
  background:var(--logo-grad);-webkit-background-clip:text;background-clip:text;color:transparent}
#newBtn{display:flex;align-items:center;justify-content:center;gap:8px;
  background:var(--logo-grad);color:#fff;border:none;border-radius:12px;
  padding:11px 0;font-size:14px;font-weight:600;cursor:pointer;
  box-shadow:0 4px 18px rgba(124,92,246,.35);transition:filter .15s,transform .1s}
#newBtn:hover{filter:brightness(1.12)}
#newBtn:active{transform:scale(.98)}
.side-label{font-size:11px;font-weight:600;color:var(--dim2);text-transform:uppercase;
  letter-spacing:1px;padding:16px 10px 6px}
#convList{flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:2px}
.conv{display:flex;align-items:center;gap:8px;padding:9px 10px;border-radius:10px;
  cursor:pointer;border:1px solid transparent;transition:background .12s}
.conv:hover{background:var(--panel)}
.conv.active{background:var(--panel2);border-color:var(--border2)}
.conv .cmeta{flex:1;min-width:0}
.conv .ctitle{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13.5px}
.conv .cdate{font-size:11px;color:var(--dim2);margin-top:1px}
.conv .actions{display:none;gap:2px}
.conv:hover .actions{display:flex}
.icon-btn{background:none;border:none;border-radius:7px;width:26px;height:26px;
  display:flex;align-items:center;justify-content:center;cursor:pointer;color:var(--dim)}
.icon-btn:hover{background:#232a40;color:#fff}
.icon-btn.danger:hover{background:#3d1f2a;color:#ff7a90}
.conv input.rename{flex:1;min-width:0;background:var(--bg);border:1px solid var(--g2);
  border-radius:7px;color:var(--text);font-size:13.5px;padding:4px 8px;outline:none;
  font-family:inherit;user-select:text}
.side-foot{font-size:11px;color:var(--dim2);text-align:center;padding:12px 0 4px}

/* ---------- Main ---------- */
#main{flex:1;display:flex;flex-direction:column;min-width:0}
#topbar{height:58px;display:flex;align-items:center;gap:12px;padding:0 22px;
  border-bottom:1px solid var(--border);background:rgba(14,17,27,.6)}
#convTitle{font-size:15px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#statusDot{width:8px;height:8px;border-radius:50%;background:#34d399;
  box-shadow:0 0 8px rgba(52,211,153,.8);flex:none}
#topbar .sub{font-size:12px;color:var(--dim2);margin-left:auto;flex:none}

#chat{flex:1;overflow-y:auto;padding:26px 0 14px;scroll-behavior:smooth}
.inner{max-width:820px;margin:0 auto;padding:0 26px;display:flex;flex-direction:column;gap:18px}

/* ---------- Messages ---------- */
.row{display:flex;gap:12px;animation:pop .22s ease}
@keyframes pop{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.row.user{flex-direction:row-reverse}
.avatar{width:32px;height:32px;flex:none;border-radius:10px;overflow:hidden;margin-top:2px}
.avatar.user-av{background:#232a40;display:flex;align-items:center;justify-content:center;
  font-size:15px}
.bubble{max-width:78%;padding:12px 16px;border-radius:16px;line-height:1.55;
  user-select:text;overflow-wrap:break-word;word-break:break-word}
.row.user .bubble{background:var(--user-grad);color:#fff;border-bottom-right-radius:5px;
  box-shadow:0 4px 16px rgba(99,102,241,.3)}
.row.bot .bubble{background:var(--panel);border:1px solid var(--border);
  border-bottom-left-radius:5px}
.row.bot .bubble.error{background:#2a1620;border-color:#4d2333;color:#ffaebc}
.bubble p{margin:0 0 8px}
.bubble p:last-child{margin:0}
.bubble h1,.bubble h2,.bubble h3{margin:10px 0 6px;font-size:15.5px}
.bubble ul,.bubble ol{margin:4px 0 8px;padding-left:22px}
.bubble li{margin:3px 0}
.bubble code{background:#0a0c13;border:1px solid var(--border);border-radius:6px;
  padding:1.5px 6px;font-family:'Cascadia Code',Consolas,monospace;font-size:12.8px;color:#c4b5fd}
.bubble pre{background:#0a0c13;border:1px solid var(--border);border-radius:12px;
  padding:13px 15px;margin:8px 0;overflow-x:auto}
.bubble pre code{background:none;border:none;padding:0;color:#dbeafe;font-size:12.8px}
.bubble a{color:#a5b4fc}
.bubble strong{color:#fff}
.row.user .bubble code{background:rgba(0,0,0,.25);border-color:rgba(255,255,255,.2);color:#fff}

/* curseur de frappe */
.caret{display:inline-block;width:8px;height:15px;background:var(--g2);border-radius:2px;
  margin-left:3px;vertical-align:text-bottom;animation:blink .8s infinite}
@keyframes blink{50%{opacity:.15}}

/* indicateur "écrit..." */
.dots{display:inline-flex;gap:5px;padding:6px 2px}
.dots span{width:8px;height:8px;border-radius:50%;background:var(--g2);
  animation:bounce 1.2s infinite}
.dots span:nth-child(2){animation-delay:.15s}
.dots span:nth-child(3){animation-delay:.3s}
@keyframes bounce{0%,60%,100%{transform:none;opacity:.35}30%{transform:translateY(-6px);opacity:1}}

/* ---------- Welcome ---------- */
#welcome{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;
  gap:10px;padding:20px;text-align:center}
#welcome .biglogo{width:88px;height:88px;filter:drop-shadow(0 10px 34px rgba(139,92,246,.45));
  animation:float 4s ease-in-out infinite}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-9px)}}
#welcome h1{font-size:27px;font-weight:700;margin-top:8px}
#welcome h1 em{font-style:normal;background:var(--logo-grad);
  -webkit-background-clip:text;background-clip:text;color:transparent}
#welcome p{color:var(--dim);max-width:430px;line-height:1.5}
.chips{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin-top:18px;max-width:560px}
.chip{background:var(--panel);border:1px solid var(--border);border-radius:14px;
  padding:11px 16px;font-size:13px;color:var(--text);cursor:pointer;transition:all .15s}
.chip:hover{border-color:var(--g2);background:var(--panel2);transform:translateY(-2px);
  box-shadow:0 6px 18px rgba(139,92,246,.2)}

/* ---------- Input ---------- */
#inputwrap{padding:14px 22px 18px}
#inputbar{max-width:820px;margin:0 auto;display:flex;align-items:flex-end;gap:10px;
  background:var(--panel);border:1px solid var(--border2);border-radius:18px;
  padding:9px 9px 9px 18px;transition:border-color .15s,box-shadow .15s}
#inputbar:focus-within{border-color:var(--g2);box-shadow:0 0 0 3px rgba(139,92,246,.15)}
#input{flex:1;background:none;border:none;outline:none;resize:none;color:var(--text);
  font-family:inherit;font-size:14.5px;line-height:1.5;max-height:170px;padding:6px 0;
  user-select:text}
#input::placeholder{color:var(--dim2)}
#sendBtn{width:40px;height:40px;flex:none;border:none;border-radius:13px;cursor:pointer;
  background:var(--logo-grad);display:flex;align-items:center;justify-content:center;
  box-shadow:0 3px 12px rgba(124,92,246,.4);transition:filter .15s,transform .1s}
#sendBtn:hover{filter:brightness(1.15)}
#sendBtn:active{transform:scale(.93)}
#sendBtn:disabled{background:#232a40;box-shadow:none;cursor:default;filter:none}
#hint{max-width:820px;margin:7px auto 0;text-align:center;font-size:11px;color:var(--dim2)}

/* ---------- Bannière de mise à jour ---------- */
#updateBar{position:fixed;left:50%;bottom:92px;transform:translateX(-50%) translateY(16px);
  background:var(--panel2);border:1px solid var(--g2);border-radius:15px;
  padding:12px 16px;display:flex;align-items:center;gap:12px;z-index:40;
  box-shadow:0 14px 44px rgba(0,0,0,.55),0 0 0 3px rgba(139,92,246,.12);
  font-size:13px;opacity:0;pointer-events:none;transition:all .25s}
#updateBar.show{opacity:1;transform:translateX(-50%);pointer-events:auto}
#updateBar button{border:none;border-radius:9px;padding:7px 13px;font-size:12.5px;
  font-weight:600;cursor:pointer;font-family:inherit}
#updateNow{background:var(--logo-grad);color:#fff}
#updateNow:hover{filter:brightness(1.12)}
#updateLater{background:var(--panel);color:var(--dim);border:1px solid var(--border2)}
#updateLater:hover{color:var(--text)}

/* ---------- Modal ---------- */
#overlay{position:fixed;inset:0;background:rgba(5,6,10,.65);backdrop-filter:blur(3px);
  display:flex;align-items:center;justify-content:center;z-index:50;opacity:0;
  pointer-events:none;transition:opacity .15s}
#overlay.show{opacity:1;pointer-events:auto}
#modal{background:var(--panel);border:1px solid var(--border2);border-radius:18px;
  padding:24px;width:340px;box-shadow:0 24px 60px rgba(0,0,0,.6);
  transform:scale(.94);transition:transform .15s}
#overlay.show #modal{transform:scale(1)}
#modal h3{font-size:16px;margin-bottom:8px}
#modal p{color:var(--dim);font-size:13px;line-height:1.5;margin-bottom:18px;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#modal .btns{display:flex;gap:10px;justify-content:flex-end}
#modal button{border:none;border-radius:10px;padding:9px 18px;font-size:13.5px;
  font-weight:600;cursor:pointer;font-family:inherit}
#cancelBtn{background:var(--panel2);color:var(--text);border:1px solid var(--border2)}
#cancelBtn:hover{background:#1f2540}
#confirmBtn{background:#e11d48;color:#fff}
#confirmBtn:hover{background:#f43f5e}
</style>
</head>
<body>

<div id="sidebar">
  <div class="side-head">
    <span class="logo-svg" style="width:34px;height:34px"></span>
    <span class="brand">Neoox&nbsp;Chatbot</span>
  </div>
  <button id="newBtn">
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
    Nouvelle discussion
  </button>
  <div class="side-label">Discussions</div>
  <div id="convList"></div>
  <div class="side-foot" id="sideFoot">Neoox Chatbot</div>
</div>

<div id="main">
  <div id="topbar">
    <span id="statusDot" title="En ligne"></span>
    <span id="convTitle">Nouvelle discussion</span>
    <span class="sub">IA en ligne — gratuite</span>
  </div>

  <div id="chat">
    <div id="welcome">
      <span class="logo-svg biglogo"></span>
      <h1>Salut, je suis <em>Neoox</em> 👋</h1>
      <p>Ton assistant IA personnel. Pose-moi n'importe quelle question : je réponds instantanément, mot par mot, et toutes tes discussions sont sauvegardées.</p>
      <div class="chips">
        <div class="chip" data-q="Explique-moi un concept scientifique fascinant de façon simple">🔬 Explique-moi un truc fascinant</div>
        <div class="chip" data-q="Aide-moi à écrire un script Roblox Luau">💻 Aide-moi à coder</div>
        <div class="chip" data-q="Donne-moi 5 idées originales de jeu vidéo">🎮 Idées de jeux vidéo</div>
        <div class="chip" data-q="Raconte-moi une blague drôle">😄 Raconte une blague</div>
      </div>
    </div>
    <div class="inner" id="messages" style="display:none"></div>
  </div>

  <div id="inputwrap">
    <div id="inputbar">
      <textarea id="input" rows="1" placeholder="Écris ton message à Neoox…"></textarea>
      <button id="sendBtn" title="Envoyer">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z"/></svg>
      </button>
    </div>
    <div id="hint">Entrée pour envoyer • Shift+Entrée pour aller à la ligne</div>
  </div>
</div>

<div id="updateBar">
  <span id="updateText"></span>
  <button id="updateNow" style="display:none">Redémarrer</button>
  <button id="updateLater" style="display:none">Plus tard</button>
</div>

<div id="overlay">
  <div id="modal">
    <h3>Supprimer la discussion ?</h3>
    <p id="modalText"></p>
    <div class="btns">
      <button id="cancelBtn">Annuler</button>
      <button id="confirmBtn">Supprimer</button>
    </div>
  </div>
</div>

<script>
/* ---------- Logo SVG (injecté partout où .logo-svg apparaît) ---------- */
const LOGO = `<svg viewBox="0 0 64 64" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#6366f1"/><stop offset=".55" stop-color="#8b5cf6"/><stop offset="1" stop-color="#d946ef"/>
</linearGradient></defs>
<rect x="2" y="2" width="60" height="60" rx="15" fill="url(#lg)"/>
<rect x="2" y="2" width="60" height="60" rx="15" fill="#fff" opacity=".07"/>
<polygon points="19,45 19,19 25,19 25,45" fill="#fff"/>
<polygon points="39,45 19,19 25,19 45,45" fill="#fff"/>
<polygon points="39,19 45,19 45,45 39,45" fill="#fff"/>
<circle cx="49" cy="15.5" r="3" fill="#fff" opacity=".95"/>
</svg>`;
document.querySelectorAll('.logo-svg').forEach(el => el.innerHTML = LOGO);

/* ---------- État ---------- */
let currentId = null;
let generating = false;
let streamBuf = '';
let pendingDelete = null;

const chat = document.getElementById('chat');
const messagesEl = document.getElementById('messages');
const welcomeEl = document.getElementById('welcome');
const listEl = document.getElementById('convList');
const input = document.getElementById('input');
const sendBtn = document.getElementById('sendBtn');
const titleEl = document.getElementById('convTitle');
const overlay = document.getElementById('overlay');

/* ---------- Markdown minimal ---------- */
function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function inline(s){
  return s
    .replace(/`([^`]+)`/g,'<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g,'$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2" target="_blank">$1</a>');
}
function md(src){
  const parts = src.split('```');
  let out = '';
  for(let i=0;i<parts.length;i++){
    if(i%2===1){ // bloc de code
      let code = parts[i].replace(/^[a-zA-Z0-9+#-]*\n/,'');
      out += '<pre><code>'+esc(code)+'</code></pre>';
    } else {
      const lines = parts[i].split('\n');
      let html='', inList=false, listTag='';
      const closeList=()=>{ if(inList){html+='</'+listTag+'>';inList=false;} };
      for(const line of lines){
        const t=line.trim();
        if(/^###?#?\s+/.test(t)){ closeList(); html+='<h3>'+inline(esc(t.replace(/^#+\s+/,'')))+'</h3>'; }
        else if(/^[-*•]\s+/.test(t)){ if(!inList||listTag!=='ul'){closeList();html+='<ul>';inList=true;listTag='ul';}
          html+='<li>'+inline(esc(t.replace(/^[-*•]\s+/,'')))+'</li>'; }
        else if(/^\d+[.)]\s+/.test(t)){ if(!inList||listTag!=='ol'){closeList();html+='<ol>';inList=true;listTag='ol';}
          html+='<li>'+inline(esc(t.replace(/^\d+[.)]\s+/,'')))+'</li>'; }
        else if(t===''){ closeList(); }
        else { closeList(); html+='<p>'+inline(esc(line))+'</p>'; }
      }
      closeList();
      out += html;
    }
  }
  return out;
}

/* ---------- Rendu des messages ---------- */
function scrollDown(){ chat.scrollTop = chat.scrollHeight; }

function addMessage(role, content, extraClass){
  const row = document.createElement('div');
  row.className = 'row ' + (role==='user'?'user':'bot');
  const av = document.createElement('div');
  if(role==='user'){ av.className='avatar user-av'; av.textContent='🙂'; }
  else { av.className='avatar'; av.innerHTML=LOGO; }
  const b = document.createElement('div');
  b.className = 'bubble' + (extraClass?' '+extraClass:'');
  b.innerHTML = md(content);
  row.appendChild(av); row.appendChild(b);
  messagesEl.appendChild(row);
  scrollDown();
  return b;
}

function showTyping(){
  const row = document.createElement('div');
  row.className='row bot'; row.id='typingRow';
  row.innerHTML = '<div class="avatar">'+LOGO+'</div>'+
    '<div class="bubble"><span class="dots"><span></span><span></span><span></span></span></div>';
  messagesEl.appendChild(row);
  scrollDown();
}
function removeTyping(){ const r=document.getElementById('typingRow'); if(r) r.remove(); }

function showChat(){ welcomeEl.style.display='none'; messagesEl.style.display='flex'; }
function showWelcome(){ welcomeEl.style.display='flex'; messagesEl.style.display='none';
  messagesEl.innerHTML=''; titleEl.textContent='Nouvelle discussion'; }

/* ---------- Streaming (appelé depuis Python) ---------- */
window.__chunk = function(cid, delta){
  if(cid!==currentId) return;
  removeTyping();
  streamBuf += delta;
  let b = document.getElementById('streamBubble');
  if(!b){
    b = addMessage('bot','');
    b.id='streamBubble';
  }
  b.innerHTML = md(streamBuf) + '<span class="caret"></span>';
  scrollDown();
};

window.__done = function(cid, ok, text){
  if(cid===currentId){
    removeTyping();
    let b = document.getElementById('streamBubble');
    if(ok){
      if(!b) b = addMessage('bot','');
      b.id=''; b.innerHTML = md(text);
    } else {
      if(b){ b.id=''; b.remove(); }
      addMessage('bot','⚠️ '+text,'error');
    }
    streamBuf=''; generating=false; sendBtn.disabled=false;
    scrollDown(); input.focus();
  } else {
    generating=false; sendBtn.disabled=false;
  }
  refreshList();
};

/* ---------- Conversations ---------- */
function fmtDate(ts){
  if(!ts) return '';
  const d = new Date(ts*1000), now = new Date();
  const sameDay = d.toDateString()===now.toDateString();
  if(sameDay) return "Aujourd'hui " + d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'});
  return d.toLocaleDateString('fr-FR',{day:'numeric',month:'short'}) + ' ' +
         d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'});
}

async function refreshList(){
  const items = await pywebview.api.list_conversations();
  listEl.innerHTML='';
  for(const c of items){
    const div = document.createElement('div');
    div.className = 'conv' + (c.id===currentId?' active':'');
    const meta = document.createElement('div'); meta.className='cmeta';
    const t = document.createElement('div'); t.className='ctitle'; t.textContent=c.title;
    const dt = document.createElement('div'); dt.className='cdate'; dt.textContent=fmtDate(c.updated);
    meta.appendChild(t); meta.appendChild(dt);
    const actions = document.createElement('div'); actions.className='actions';
    const rn = document.createElement('button'); rn.className='icon-btn'; rn.title='Renommer';
    rn.innerHTML='<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></svg>';
    const del = document.createElement('button'); del.className='icon-btn danger'; del.title='Supprimer';
    del.innerHTML='<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg>';
    actions.appendChild(rn); actions.appendChild(del);
    div.appendChild(meta); div.appendChild(actions);

    div.onclick = ()=> openConversation(c.id);
    rn.onclick = (e)=>{ e.stopPropagation(); startRename(c, div, meta); };
    del.onclick = (e)=>{ e.stopPropagation(); askDelete(c); };
    listEl.appendChild(div);
  }
}

function startRename(c, row, meta){
  const inp = document.createElement('input');
  inp.className='rename'; inp.value=c.title; inp.maxLength=60;
  row.replaceChild(inp, meta);
  inp.focus(); inp.select();
  let done=false;
  const commit = async ()=>{
    if(done) return; done=true;
    const v = inp.value.trim();
    if(v && v!==c.title){
      await pywebview.api.rename_conversation(c.id, v);
      if(c.id===currentId) titleEl.textContent=v;
    }
    refreshList();
  };
  inp.onkeydown = e=>{ if(e.key==='Enter') commit(); if(e.key==='Escape'){done=true;refreshList();} };
  inp.onblur = commit;
  inp.onclick = e=> e.stopPropagation();
}

function askDelete(c){
  pendingDelete = c.id;
  document.getElementById('modalText').textContent = '« '+c.title+' » sera définitivement supprimée.';
  overlay.classList.add('show');
}
document.getElementById('cancelBtn').onclick = ()=>{ overlay.classList.remove('show'); pendingDelete=null; };
overlay.onclick = e=>{ if(e.target===overlay){ overlay.classList.remove('show'); pendingDelete=null; } };
document.getElementById('confirmBtn').onclick = async ()=>{
  if(pendingDelete){
    await pywebview.api.delete_conversation(pendingDelete);
    if(pendingDelete===currentId){ currentId=null; showWelcome(); }
    pendingDelete=null;
  }
  overlay.classList.remove('show');
  refreshList();
};

async function openConversation(cid){
  if(generating || cid===currentId) return;
  const conv = await pywebview.api.load_conversation(cid);
  if(!conv) return;
  currentId = cid;
  titleEl.textContent = conv.title;
  messagesEl.innerHTML=''; streamBuf='';
  showChat();
  for(const m of conv.messages) addMessage(m.role==='user'?'user':'bot', m.content);
  refreshList();
  scrollDown(); input.focus();
}

function newChat(){
  if(generating) return;
  currentId=null; streamBuf='';
  showWelcome(); refreshList(); input.focus();
}
document.getElementById('newBtn').onclick = newChat;

/* ---------- Envoi ---------- */
async function send(){
  const text = input.value.trim();
  if(!text || generating) return;
  input.value=''; autoGrow();
  if(!currentId){
    const conv = await pywebview.api.new_conversation();
    currentId = conv.id;
  }
  showChat();
  addMessage('user', text);
  generating=true; sendBtn.disabled=true; streamBuf='';
  showTyping();
  const title = await pywebview.api.send_message(currentId, text);
  if(title) titleEl.textContent = title;
  refreshList();
}
sendBtn.onclick = send;
input.addEventListener('keydown', e=>{
  if(e.key==='Enter' && !e.shiftKey){ e.preventDefault(); send(); }
});
function autoGrow(){ input.style.height='auto'; input.style.height=Math.min(input.scrollHeight,170)+'px'; }
input.addEventListener('input', autoGrow);

document.querySelectorAll('.chip').forEach(ch=>{
  ch.onclick = ()=>{ input.value = ch.dataset.q; autoGrow(); send(); };
});

/* ---------- Mise à jour automatique ---------- */
const upBar = document.getElementById('updateBar');
const upText = document.getElementById('updateText');
const upNow = document.getElementById('updateNow');
const upLater = document.getElementById('updateLater');
let upTimer = null;

window.__updateFound = function(v){
  upText.textContent = '⬇️ Nouvelle version '+v+' détectée — téléchargement…';
  upNow.style.display='none'; upLater.style.display='none';
  upBar.classList.add('show');
};
window.__updateReady = function(v){
  upNow.style.display=''; upLater.style.display='';
  upBar.classList.add('show');
  // Redémarrage auto au bout de 12 s si l'utilisateur n'est pas en pleine discussion
  let left = 12;
  const tick = ()=>{
    if(generating || input.value.trim()!==''){
      upText.textContent = '✨ Version '+v+' prête ! Clique sur Redémarrer pour l\'installer.';
      return; // on n'interrompt pas l'utilisateur, il choisira
    }
    upText.textContent = '✨ Version '+v+' prête ! Redémarrage dans '+left+' s…';
    if(left<=0){ pywebview.api.apply_update(); return; }
    left--; upTimer = setTimeout(tick, 1000);
  };
  tick();
};
upNow.onclick = ()=> pywebview.api.apply_update();
upLater.onclick = ()=>{ if(upTimer) clearTimeout(upTimer); upBar.classList.remove('show'); };

/* ---------- Init ---------- */
window.addEventListener('pywebviewready', async ()=>{
  refreshList(); input.focus();
  try{ const v = await pywebview.api.get_version();
       document.getElementById('sideFoot').textContent = 'Neoox Chatbot • v'+v; }catch(e){}
});
</script>
</body>
</html>"""


if __name__ == "__main__":
    api = Api()
    WINDOW = webview.create_window(
        "Neoox Chatbot", html=HTML, js_api=api,
        width=1120, height=740, min_size=(780, 540),
        background_color="#0a0c13")
    threading.Thread(target=_updater_thread, daemon=True).start()
    webview.start()
