#!/usr/bin/env python3
"""NPD AI workshop LAN server. Python standard library plus qrcode for QR generation."""
from __future__ import annotations
import hmac
import json
import os
import random
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", "3000"))
REGION = os.environ.get("LANGDOCK_REGION", "eu").lower()
API_KEY = os.environ.get("LANGDOCK_API_KEY", "")
HOST_PIN = os.environ.get("HOST_PIN") or str(secrets.randbelow(900000) + 100000)
PHASES = [
    {"id": "context", "minutes": 10}, {"id": "problem", "minutes": 25},
    {"id": "needs", "minutes": 40}, {"id": "specs", "minutes": 30},
    {"id": "concept", "minutes": 50}, {"id": "prototype", "minutes": 105},
    {"id": "reality", "minutes": 45}, {"id": "pitch", "minutes": 30},
    {"id": "retro", "minutes": 20},
]
CONTEXTS = ["hospital", "workshop", "logistics", "cleanroom", "care"]
ROLES = ["Facilitator", "Evidence lead", "Prototype lead", "Critical friend"]
LOCK = threading.RLock()
HOST_TOKENS: set[str] = set()
LOGIN_FAILURES: dict[str, tuple[int, float]] = {}
MODEL_CACHE: dict[str, object] = {"at": 0.0, "models": []}
CHAT_TIMES: dict[str, list[float]] = {}
PRIVATE_MATERIALS = {"hospital_interviews": "", "phase06_card": ""}
for _private_key, _private_path in {
    "hospital_interviews": ROOT / "data" / "interviews_hospital.md",
    "phase06_card": ROOT / "data" / "reality_card.md",
}.items():
    try:
        if _private_path.is_file():
            PRIVATE_MATERIALS[_private_key] = _private_path.read_text(encoding="utf-8")
    except OSError:
        pass


def make_code(length: int = 6) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def fresh_session(code: str | None = None) -> dict:
    return {
        "code": code or make_code(), "createdAt": time.time(), "registrationOpen": True,
        "running": False, "phaseIndex": 0, "phaseEndsAt": None, "pausedRemaining": None,
        "participants": [], "teams": [], "drawn": False, "version": 1,
        "sessionNote": "", "hostMessage": "", "teamSize": 3,
    }


STATE = fresh_session()


def local_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        sock.close()


def phase_seconds(index: int) -> int:
    index = max(0, min(index, len(PHASES) - 1))
    return PHASES[index]["minutes"] * 60


def fetch_models(key: str, region: str) -> list[dict]:
    url = f"https://api.langdock.com/openai/{region}/v1/models"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=18) as response:
        payload = json.loads(response.read().decode("utf-8"))
    models = payload.get("data", [])
    if not isinstance(models, list):
        raise ValueError("Langdock returned an unexpected model-list response.")
    return sorted((m for m in models if isinstance(m, dict) and m.get("id")), key=lambda m: m["id"].lower())


def public_team(team: dict, include_chat: bool = True) -> dict:
    result = {k: v for k, v in team.items() if k not in {"chat"}}
    result["members"] = list(team.get("members", []))
    result["chat"] = list(team.get("chat", [])) if include_chat else []
    return result


def public_state(mode: str, client_id: str = "") -> dict:
    with LOCK:
        s = STATE
        base = {
            "code": s["code"], "createdAt": s["createdAt"], "registrationOpen": s["registrationOpen"],
            "running": s["running"], "phaseIndex": s["phaseIndex"], "phaseEndsAt": s["phaseEndsAt"],
            "pausedRemaining": s["pausedRemaining"], "drawn": s["drawn"], "version": s["version"],
            "participantCount": len(s["participants"]), "teamCount": len(s["teams"]),
            "hostMessage": s.get("hostMessage", ""), "now": time.time(),
            "aiEnabled": bool(API_KEY), "phaseCount": len(PHASES),
        }
        if mode == "host":
            base["participants"] = list(s["participants"])
            base["teams"] = [public_team(t) for t in s["teams"]]
            base["sessionNote"] = s.get("sessionNote", "")
            base["teamSize"] = s.get("teamSize", 3)
            base["region"] = REGION
            base["privateMaterials"] = {"hospitalInterviewsLoaded": bool(PRIVATE_MATERIALS["hospital_interviews"]),
                                        "phase06CardLoaded": bool(PRIVATE_MATERIALS["phase06_card"])}
            return base
        if mode == "beamer":
            base["teams"] = [{"id": t["id"], "name": t["name"], "contextId": t["contextId"],
                              "members": [{"name": m["name"]} for m in t["members"]],
                              "phaseOverride": t.get("phaseOverride")} for t in s["teams"]]
            return base
        person = next((p for p in s["participants"] if p["id"] == client_id), None)
        team = next((t for t in s["teams"] if any(m["id"] == client_id for m in t["members"])), None)
        base["person"] = {"id": person["id"], "name": person["name"], "teamId": person.get("teamId"),
                           "role": person.get("role")} if person else None
        base["team"] = public_team(team) if team else None
        if team:
            effective_phase = team.get("phaseOverride") if team.get("phaseOverride") is not None else s["phaseIndex"]
            if int(effective_phase) >= 6:
                base["realityCard"] = PRIVATE_MATERIALS["phase06_card"] or "The host has not loaded the local Phase 06 reality card yet."
        return base


def safe_json_bytes(obj: object) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "NPDWorkshop/1.0"

    def log_message(self, fmt: str, *args) -> None:
        # Avoid logging bodies, PINs, API keys, or chat content.
        print(f"[{self.log_date_time_string()}] {self.address_string()} {fmt % args}")

    def _send(self, code: int, body: bytes, content_type: str = "application/json; charset=utf-8", headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: object, headers: dict | None = None) -> None:
        self._send(code, safe_json_bytes(obj), headers=headers)

    def _body(self) -> dict:
        size = min(int(self.headers.get("Content-Length", "0") or 0), 1_500_000)
        raw = self.rfile.read(size)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _cookie(self, name: str) -> str:
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
            return jar[name].value if name in jar else ""
        except Exception:
            return ""

    def _is_host(self) -> bool:
        token = self._cookie("npd_host")
        return bool(token and token in HOST_TOKENS)

    def _host_required(self) -> bool:
        if self._is_host():
            return True
        self._json(401, {"error": "Host login required."})
        return False

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/host", "/index.html"):
            self._serve(ROOT / "index.html", "text/html; charset=utf-8")
            return
        if path == "/api/health":
            self._json(200, {"ok": True, "aiEnabled": bool(API_KEY), "region": REGION,
                             "sessionCode": STATE["code"], "hostAuthRequired": True})
            return
        if path == "/api/state":
            mode = query.get("mode", ["team"])[0]
            if mode not in ("team", "host", "beamer"):
                mode = "team"
            if mode == "host" and not self._is_host():
                self._json(401, {"error": "Host login required."})
                return
            self._json(200, public_state(mode, query.get("clientId", [""])[0]))
            return
        if path == "/api/models":
            if not API_KEY:
                self._json(503, {"error": "Host has not configured a Langdock API key."})
                return
            try:
                if time.time() - float(MODEL_CACHE["at"]) > 60:
                    MODEL_CACHE["models"] = fetch_models(API_KEY, REGION)
                    MODEL_CACHE["at"] = time.time()
                self._json(200, {"data": MODEL_CACHE["models"]})
            except urllib.error.HTTPError as e:
                self._json(e.code, {"error": f"Langdock model list returned HTTP {e.code}. Check key scope and region."})
            except Exception as e:
                self._json(502, {"error": f"Could not load Langdock models: {str(e)[:240]}"})
            return
        if path == "/api/evidence/preview":
            client_id = query.get("clientId", [""])[0][:80]
            code = query.get("code", [""])[0].upper()[:12]
            with LOCK:
                person, team = self._team_auth({"clientId": client_id, "code": code})
                if not person or not team:
                    self._json(403, {"error": "Team membership required."})
                    return
                effective = team.get("phaseOverride") if team.get("phaseOverride") is not None else STATE["phaseIndex"]
                if int(effective) != 2:
                    self._json(403, {"error": "Interview evidence is available in Phase 02."})
                    return
                context_id = team["contextId"]
            self._json(200, {"content": load_evidence(context_id, "needs"), "context": context_id})
            return
        if path == "/api/qr.png":
            code = query.get("code", [STATE["code"]])[0][:12]
            try:
                import qrcode
                host = self.headers.get("Host", f"{local_ip()}:{PORT}")
                join_url = f"http://{host}/?s={urllib.parse.quote(code)}"
                qr = qrcode.QRCode(box_size=8, border=2)
                qr.add_data(join_url)
                qr.make(fit=True)
                img = qr.make_image(fill_color="#1A1A2E", back_color="#FFFFFF")
                import io
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                self._send(200, buf.getvalue(), "image/png")
            except ImportError:
                self._send(503, b"Install qrcode[pil] to enable QR images.", "text/plain; charset=utf-8")
            return
        if path.startswith("/static/"):
            self._static(path[len("/static/"):], ROOT / "static")
            return
        if path.startswith("/data/"):
            relative = path[len("/data/"):]
            allowed = relative == "research_packs_synthetic.json" or (relative.startswith("pilot_feedback_") and relative.endswith("_synthetic.csv") and "/" not in relative)
            if not allowed:
                self._json(404, {"error": "Not found"})
                return
            self._static(relative, ROOT / "data")
            return
        if path.startswith("/firmware/"):
            self._static(path[len("/firmware/"):], ROOT / "firmware")
            return
        self._json(404, {"error": "Not found"})

    def _serve(self, target: Path, content_type: str) -> None:
        try:
            self._send(200, target.read_bytes(), content_type)
        except OSError:
            self._json(404, {"error": "Not found"})

    def _static(self, relative: str, base: Path) -> None:
        target = (base / relative).resolve()
        try:
            target.relative_to(base.resolve())
        except ValueError:
            self._json(403, {"error": "Forbidden"})
            return
        if not target.is_file():
            self._json(404, {"error": "Not found"})
            return
        suffix = target.suffix.lower()
        types = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".json": "application/json; charset=utf-8", ".md": "text/markdown; charset=utf-8",
                 ".csv": "text/csv; charset=utf-8", ".ino": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8"}
        self._send(200, target.read_bytes(), types.get(suffix, "application/octet-stream"))

    def do_POST(self) -> None:
        global API_KEY, REGION, STATE
        path = urllib.parse.urlparse(self.path).path
        data = self._body()
        if path == "/api/host/login":
            ip = self.client_address[0]
            attempts, until = LOGIN_FAILURES.get(ip, (0, 0.0))
            if time.time() < until:
                self._json(429, {"error": "Too many attempts. Wait a minute and try again."})
                return
            pin = str(data.get("pin", ""))
            if not hmac.compare_digest(pin, HOST_PIN):
                attempts += 1
                LOGIN_FAILURES[ip] = (attempts, time.time() + 60 if attempts >= 6 else 0.0)
                self._json(401, {"error": "Incorrect host PIN."})
                return
            LOGIN_FAILURES.pop(ip, None)
            token = secrets.token_urlsafe(32)
            HOST_TOKENS.add(token)
            self._json(200, {"ok": True}, {"Set-Cookie": f"npd_host={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=14400"})
            return
        if path == "/api/host/logout":
            token = self._cookie("npd_host")
            HOST_TOKENS.discard(token)
            self._json(200, {"ok": True}, {"Set-Cookie": "npd_host=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            return
        if path.startswith("/api/host/") and not self._host_required():
            return
        if path == "/api/host/config":
            new_key = str(data.get("apiKey", "")).strip()
            new_region = str(data.get("region", "eu")).lower()
            if new_region not in ("eu", "us"):
                self._json(400, {"error": "Region must be eu or us."})
                return
            if not new_key:
                API_KEY = ""
                REGION = new_region
                MODEL_CACHE.update({"at": 0.0, "models": []})
                self._json(200, {"ok": True, "aiEnabled": False, "modelCount": 0})
                return
            try:
                models = fetch_models(new_key, new_region)
            except urllib.error.HTTPError as e:
                self._json(e.code, {"error": f"Langdock returned HTTP {e.code}. Verify the key, Completion API scope, and region."})
                return
            except Exception as e:
                self._json(502, {"error": f"Could not validate the key: {str(e)[:240]}"})
                return
            API_KEY = new_key
            REGION = new_region
            MODEL_CACHE.update({"at": time.time(), "models": models})
            self._json(200, {"ok": True, "aiEnabled": True, "modelCount": len(models)})
            return
        if path == "/api/host/private_materials":
            hospital = str(data.get("hospitalInterviews", ""))[:240000]
            card = str(data.get("phase06Card", ""))[:20000]
            with LOCK:
                if hospital.strip():
                    PRIVATE_MATERIALS["hospital_interviews"] = hospital
                if card.strip():
                    PRIVATE_MATERIALS["phase06_card"] = card
                STATE["version"] += 1
            self._json(200, {"ok": True, "hospitalInterviewsLoaded": bool(PRIVATE_MATERIALS["hospital_interviews"]),
                             "phase06CardLoaded": bool(PRIVATE_MATERIALS["phase06_card"])})
            return
        if path == "/api/host/action":
            self._host_action(data)
            return
        if path == "/api/join":
            self._join(data)
            return
        if path == "/api/team/output":
            self._team_output(data)
            return
        if path == "/api/team/chat":
            self._team_chat(data)
            return
        self._json(404, {"error": "Not found"})

    def _host_action(self, data: dict) -> None:
        global STATE
        action = str(data.get("action", ""))
        with LOCK:
            s = STATE
            if action == "new_session":
                code = "".join(c for c in str(data.get("code", "")).upper() if c.isalnum())[:12] or make_code()
                STATE = fresh_session(code)
            elif action == "start":
                s["registrationOpen"] = True
                s["running"] = True
                s["phaseIndex"] = 0
                s["phaseEndsAt"] = time.time() + phase_seconds(0)
                s["pausedRemaining"] = None
            elif action == "randomize":
                people = list(s["participants"])
                if not people:
                    self._json(400, {"error": "No participants have joined yet."})
                    return
                random.SystemRandom().shuffle(people)
                target = max(1, int(round(len(people) / max(1, int(s.get("teamSize", 3))))))
                target = min(target, len(people))
                sizes = [len(people) // target + (1 if i < len(people) % target else 0) for i in range(target)]
                teams = []
                cursor = 0
                context_order = CONTEXTS[:]
                random.SystemRandom().shuffle(context_order)
                for i, size in enumerate(sizes):
                    members = people[cursor:cursor + size]
                    cursor += size
                    team_id = secrets.token_hex(5)
                    roles = ROLES[:]
                    random.SystemRandom().shuffle(roles)
                    for j, member in enumerate(members):
                        member["teamId"] = team_id
                        member["role"] = roles[j % len(roles)]
                    teams.append({"id": team_id, "name": f"Team {i + 1}",
                                  "contextId": context_order[i % len(context_order)],
                                  "members": members, "outputs": {}, "chat": [], "phaseOverride": None,
                                  "hardwarePlan": "", "updatedAt": time.time()})
                s["teams"] = teams
                s["drawn"] = True
                s["registrationOpen"] = False
            elif action == "team_size":
                size = int(data.get("value", 3))
                if size not in (2, 3, 4, 5):
                    self._json(400, {"error": "Target team size must be 2, 3, 4, or 5."})
                    return
                s["teamSize"] = size
            elif action == "open_registration":
                s["registrationOpen"] = True
            elif action == "close_registration":
                s["registrationOpen"] = False
            elif action in ("next", "previous"):
                delta = 1 if action == "next" else -1
                s["phaseIndex"] = max(0, min(len(PHASES) - 1, int(s["phaseIndex"]) + delta))
                s["running"] = True
                s["pausedRemaining"] = None
                s["phaseEndsAt"] = time.time() + phase_seconds(s["phaseIndex"])
            elif action == "set_phase":
                idx = max(0, min(len(PHASES) - 1, int(data.get("phaseIndex", 0))))
                s["phaseIndex"] = idx
                s["running"] = True
                s["pausedRemaining"] = None
                s["phaseEndsAt"] = time.time() + phase_seconds(idx)
            elif action == "pause":
                if s["running"]:
                    s["pausedRemaining"] = max(0, (s.get("phaseEndsAt") or time.time()) - time.time())
                    s["phaseEndsAt"] = None
                    s["running"] = False
                else:
                    s["phaseEndsAt"] = time.time() + float(s.get("pausedRemaining") or phase_seconds(s["phaseIndex"]))
                    s["pausedRemaining"] = None
                    s["running"] = True
            elif action == "add_time":
                seconds = max(0, min(3600, int(data.get("seconds", 120))))
                if s["running"] and s.get("phaseEndsAt"):
                    s["phaseEndsAt"] += seconds
                else:
                    s["pausedRemaining"] = float(s.get("pausedRemaining") or 0) + seconds
            elif action == "team_phase":
                team = next((t for t in s["teams"] if t["id"] == data.get("teamId")), None)
                if team:
                    val = data.get("phaseIndex")
                    team["phaseOverride"] = None if val in (None, "", "global") else max(0, min(len(PHASES) - 1, int(val)))
            elif action == "team_context":
                team = next((t for t in s["teams"] if t["id"] == data.get("teamId")), None)
                if team and data.get("contextId") in CONTEXTS:
                    team["contextId"] = data["contextId"]
            elif action == "team_role":
                person = next((p for p in s["participants"] if p["id"] == data.get("clientId")), None)
                if person and data.get("role") in ROLES:
                    person["role"] = data["role"]
            elif action == "host_message":
                s["hostMessage"] = str(data.get("message", ""))[:280]
            elif action == "session_note":
                s["sessionNote"] = str(data.get("note", ""))[:4000]
            elif action == "reset":
                code = s["code"]
                STATE = fresh_session(code)
            else:
                self._json(400, {"error": "Unknown host action."})
                return
            if action not in ("new_session", "reset"):
                s["version"] += 1
        self._json(200, {"ok": True, "state": public_state("host")})

    def _join(self, data: dict) -> None:
        client_id = str(data.get("clientId", ""))[:80]
        name = " ".join(str(data.get("name", "")).split())[:32]
        code = str(data.get("code", "")).upper()[:12]
        if not client_id or len(name) < 1:
            self._json(400, {"error": "Enter a name to join."})
            return
        with LOCK:
            if code != STATE["code"]:
                self._json(403, {"error": "This session code is not active."})
                return
            if not STATE["registrationOpen"]:
                self._json(403, {"error": "Registration is closed. Ask the host to reopen it."})
                return
            existing = next((p for p in STATE["participants"] if p["id"] == client_id), None)
            if existing:
                existing["name"] = name
            else:
                person = {"id": client_id, "name": name, "teamId": None, "role": None, "joinedAt": time.time()}
                if STATE["drawn"] and STATE["teams"]:
                    team = min(STATE["teams"], key=lambda t: len(t["members"]))
                    assigned = [m.get("role") for m in team["members"]]
                    role = next((r for r in ROLES if r not in assigned), ROLES[len(team["members"]) % len(ROLES)])
                    person["teamId"] = team["id"]
                    person["role"] = role
                    team["members"].append(person)
                STATE["participants"].append(person)
            STATE["version"] += 1
        self._json(200, {"ok": True})

    def _team_auth(self, data: dict) -> tuple[dict | None, dict | None]:
        client_id = str(data.get("clientId", ""))[:80]
        if str(data.get("code", "")).upper()[:12] != STATE["code"]:
            return None, None
        person = next((p for p in STATE["participants"] if p["id"] == client_id), None)
        team = next((t for t in STATE["teams"] if any(m["id"] == client_id for m in t["members"])), None)
        return person, team

    def _team_output(self, data: dict) -> None:
        with LOCK:
            person, team = self._team_auth(data)
            if not person or not team:
                self._json(403, {"error": "You must be assigned to a team before saving work."})
                return
            phase_id = str(data.get("phaseId", ""))[:30]
            if phase_id not in {p["id"] for p in PHASES}:
                self._json(400, {"error": "Unknown phase."})
                return
            team.setdefault("outputs", {})[phase_id] = str(data.get("text", ""))[:12000]
            team["updatedAt"] = time.time()
            STATE["version"] += 1
        self._json(200, {"ok": True})

    def _team_chat(self, data: dict) -> None:
        with LOCK:
            person, team = self._team_auth(data)
            if not person or not team:
                self._json(403, {"error": "You must be assigned to a team before using the shared AI chat."})
                return
            if not API_KEY:
                self._json(503, {"error": "The host has not configured Langdock yet."})
                return
            model = str(data.get("model", ""))[:180]
            text = str(data.get("message", "")).strip()[:8000]
            include_materials = bool(data.get("includeMaterials", False))
            if not model or not text:
                self._json(400, {"error": "Choose a model and enter a message."})
                return
            now = time.time()
            recent = [t for t in CHAT_TIMES.get(person["id"], []) if now - t < 10]
            if len(recent) >= 3:
                self._json(429, {"error": "Please wait a few seconds before sending another message."})
                return
            recent.append(now)
            CHAT_TIMES[person["id"]] = recent
            if time.time() - float(MODEL_CACHE["at"]) > 60:
                try:
                    MODEL_CACHE["models"] = fetch_models(API_KEY, REGION)
                    MODEL_CACHE["at"] = time.time()
                except Exception as e:
                    self._json(502, {"error": f"Could not validate available models: {str(e)[:200]}"})
                    return
            allowed_models = {m.get("id") for m in MODEL_CACHE.get("models", []) if isinstance(m, dict)}
            if allowed_models and model not in allowed_models:
                self._json(400, {"error": "That model is not in the current Langdock model list. Reload the selector."})
                return
            phase_id = PHASES[team.get("phaseOverride") if team.get("phaseOverride") is not None else STATE["phaseIndex"]]["id"]
            team["chat"] = team.get("chat", [])[-40:]
            team["chat"].append({"role": "user", "content": text, "name": person["name"],
                                 "at": time.time(), "model": model})
            team["updatedAt"] = time.time()
            STATE["version"] += 1
            history = [{"role": m["role"], "content": m["content"]} for m in team["chat"][-20:]]
            team_context = team["contextId"]
            team_name = team["name"]
        context_title = {
            "hospital": "Hospital patient and equipment transport",
            "workshop": "Workshop tool cart and shared equipment movement",
            "logistics": "Warehouse/logistics movement in mixed pedestrian traffic",
            "cleanroom": "Cleanroom and ESD-sensitive material movement",
            "care": "Care and service work with carts in busy spaces",
        }.get(team_context, team_context)
        system = ("You are a practical workshop coach for an AI-supported Proximity Guard product-development workshop. "
                  "Reply in the user's language; the workshop UI can be German or English. Be concise, concrete, and beginner-friendly. "
                  "Act primarily as analyst and critic. Never invent interview quotes, customer findings, pilot results, or empirical evidence. "
                  "Clearly label any supplied synthetic/fictional material as synthetic. Separate evidence, inference, and recommendation. "
                  "Challenge vague claims, identify tensions and uncertainty, and ask useful questions. Do not propose sensors or technologies before the team has articulated needs, measurable specifications, and concepts. "
                  "When asked for Arduino code, give compile-conscious beginner-level C++ and explain wiring assumptions; do not claim it was tested on hardware. "
                  f"Current team: {team_name}. Context: {context_title}. Current phase: {phase_id}.")
        if include_materials:
            material = load_evidence(team_context, phase_id)
            history.insert(0, {"role": "system", "content": "Attached workshop material for analysis; its provenance label is part of the data. Do not treat synthetic data as empirical.\n\n" + material[:26000]})
        messages = [{"role": "system", "content": system}] + history
        url = f"https://api.langdock.com/openai/{REGION}/v1/chat/completions"
        payload = safe_json_bytes({"model": model, "messages": messages, "temperature": 0.3, "max_completion_tokens": 1200})
        req = urllib.request.Request(url, data=payload, headers={"Authorization": f"Bearer {API_KEY}",
                                      "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
            answer = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            if not answer:
                raise ValueError("Langdock returned no text response.")
            with LOCK:
                fresh_team = next((t for t in STATE["teams"] if t["id"] == team["id"]), None)
                if fresh_team:
                    fresh_team["chat"].append({"role": "assistant", "content": answer[:16000], "name": "AI", "at": time.time(), "model": model})
                    fresh_team["chat"] = fresh_team["chat"][-50:]
                    fresh_team["updatedAt"] = time.time()
                    STATE["version"] += 1
            self._json(200, {"ok": True, "reply": answer})
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:500]
            with LOCK:
                fresh_team = next((t for t in STATE["teams"] if t["id"] == team["id"]), None)
                if fresh_team and fresh_team["chat"] and fresh_team["chat"][-1].get("role") == "user":
                    fresh_team["chat"].pop()
                    STATE["version"] += 1
            self._json(e.code, {"error": f"Langdock request failed (HTTP {e.code}): {detail}"})
        except Exception as e:
            self._json(502, {"error": f"AI request failed: {str(e)[:400]}"})


def load_evidence(context_id: str, phase_id: str) -> str:
    if phase_id == "reality":
        path = ROOT / "data" / f"pilot_feedback_{context_id}_synthetic.csv"
        if not path.exists():
            path = ROOT / "data" / "pilot_feedback_hospital_synthetic.csv"
        try:
            csv_text = path.read_text(encoding="utf-8-sig")
        except OSError:
            csv_text = "No pilot feedback CSV is available for this context."
        card = PRIVATE_MATERIALS["phase06_card"] or "The host has not uploaded the local Phase 06 reality card."
        return "SYNTHETIC PILOT PRACTICE DATA\n" + csv_text + "\n\nHOST-ONLY PHASE 06 REALITY CARD\n" + card
    if context_id == "hospital":
        return PRIVATE_MATERIALS["hospital_interviews"] or "The host has not uploaded the local hospital interview pack. Do not invent interview evidence."
    path = ROOT / "data" / "research_packs_synthetic.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return json.dumps(data.get(context_id, data), ensure_ascii=False, indent=2)
    except OSError:
        return "No evidence pack file is available for this context. Use only information supplied by the team."


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    ip = local_ip()
    print("\nNPD AI workshop server is ready")
    print(f"Teams:    http://{ip}:{PORT}/?s={STATE['code']}")
    print(f"Host:     http://{ip}:{PORT}/host")
    print(f"Beamer:   http://{ip}:{PORT}/?view=beamer&s={STATE['code']}")
    print(f"Host PIN: {HOST_PIN}")
    print("The Langdock API key is entered in the host page and held in memory only.")
    print("Keep this server on a trusted workshop Wi-Fi; do not expose port 3000 to the public internet.")
    print("Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping workshop server.")
    finally:
        server.server_close()

if __name__ == "__main__":
    main()
