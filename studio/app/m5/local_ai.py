"""On-demand, pinned Windows Ollama service and private loopback transport."""
from contextlib import asynccontextmanager
import httpcore
import httpx

import atexit
import hashlib
import http.client
import tempfile
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time

class AssistantUnavailable(Exception):
    """Safe operator message for known startup failures."""


class BundledClient:
    """Stream exactly two private HTTP operations without proxy or TLS discovery.

    The general HTTPX transport eagerly builds an SSL context even for plain
    loopback HTTP. Some frozen Python runtimes need external CA policy files
    for that constructor. Use the pinned HTTP/1.1 engine directly here.
    """

    base = 'http://127.0.0.1:11435'
    routes = {('GET', '/api/tags'), ('POST', '/api/chat')}

    def __init__(self, timeout, compact=False):
        self.timeout = timeout
        self.compact = compact

    @asynccontextmanager
    async def stream(self, method, path, *, json=None):
        if (method, path) not in self.routes:
            raise ValueError('Unexpected local model endpoint.')
        request = httpx.Request(method, self.base + path, json=json)
        limits = dict(connect=2, read=self.timeout, write=5, pool=2)
        async with httpcore.AsyncConnectionPool(max_connections=1) as pool:
            async with pool.stream(method, str(request.url), headers=request.headers.raw,
                                   content=request.content, extensions={'timeout': limits}) as response:
                if response.status != 200:
                    raise AssistantUnavailable(
                        f'Local Ollama returned HTTP {response.status}. Check memory and retry.')
                # Keep the same bounded parser and evidence checks as source Studio.
                yield httpx.Response(response.status, request=request, content=response.aiter_stream())


class InstalledClient(BundledClient):
    base = 'http://127.0.0.1:11434'
    routes = BundledClient.routes | {('GET', '/api/version'), ('GET', '/api/ps')}


class LocalAssistant:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.child = None
        self.scratch = None
        self.lock = threading.RLock()
        atexit.register(self.close)

    @staticmethod
    def tags():
        conn = http.client.HTTPConnection("127.0.0.1",11435,timeout=1.5)
        try:
            conn.request("GET","/api/tags")
            resp = conn.getresponse()
            data = resp.read(262145)
            if resp.status != 200 or len(data)>262144:
                raise ValueError("Check the local Ollama service.")
            return json.loads(data)["models"]
        finally:
            conn.close()

    def _verified_inventory(self, expected_tag, digest):
        # The HTTP listener may accept requests before the catalog is ready.
        # An empty catalog can be transient. A conflicting identity is not.
        deadline=time.monotonic()+18
        empty_since=None
        while True:
            if self.child is None or self.child.poll() is not None:
                raise AssistantUnavailable("Bundled Ollama stopped during startup.")
            try:
                tags=self.tags()
            except (OSError,http.client.HTTPException):
                tags=None
            now=time.monotonic()
            if tags:
                matches=[t for t in tags if t.get("name")==expected_tag]
                if len(matches)!=1 or matches[0].get("digest")!=digest or any(
                        matches[0].get(k) for k in ("remote_model","remote_host")) or matches[0].get("size",0)<=0:
                    raise AssistantUnavailable("Ollama reported a different or unverified model. Check the complete release.")
                return
            if tags==[]:
                if empty_since is None:
                    empty_since=now
                if now-empty_since>=3 or now>=deadline:
                    raise AssistantUnavailable(
                        "The packaged Qwen catalog is present but Ollama cannot read it. "
                        "Open the full extracted application from a local folder accessible to both programs.")
            if now>=deadline:
                raise AssistantUnavailable("Bundled Ollama did not finish starting on port 11435.")
            time.sleep(.25)

    @staticmethod
    def _catalog(ai, digest):
        # Check the selected release itself before starting the child. Never
        # pull, repair or switch models in response to a missing inventory.
        models=ai/"models"
        manifest=models/"manifests/registry.ollama.ai/library/qwen3.5/0.8b"
        try:
            data=manifest.read_bytes()
            if hashlib.sha256(data).hexdigest()!=digest:
                raise AssistantUnavailable("The Qwen manifest has changed. Restore the verified ZIP.")
            doc=json.loads(data)
            for part in [doc["config"],*doc["layers"]]:
                blob=models/"blobs"/part["digest"].replace(":","-")
                if not blob.is_file() or blob.stat().st_size!=part["size"]:
                    raise AssistantUnavailable("Qwen model files are missing or incomplete. Extract the full ZIP.")
        except FileNotFoundError as error:
            raise AssistantUnavailable("Qwen model catalog missing. Extract the full ZIP.") from error
        except PermissionError as error:
            raise AssistantUnavailable("Studio cannot read the local Qwen folder. Check its read permissions.") from error

    def ensure(self, expected_tag, *, enabled, strict_offline):
        if not enabled or strict_offline or os.environ.get("VIBRASENSE_OFFLINE")=="1":
            raise ValueError("Local AI is disabled. Keep the built-in report.")
        with self.lock:
            settings=json.loads((self.root/"KIT-CONTENTS.json").read_bytes())
            info=settings["targets"]["model"]
            if (info["tag"]!=expected_tag or
                    info["runtime"]!="b91248a9e876752508393051555c231888c8a7929260b513698c7b7560f393c8" or
                    info["manifest_sha256"]!="f3eb2993071cd9a7cc3094328d0909428112a78d005371a8ef29a63e33d90244"):
                raise ValueError("Selected model differs from the packaged model.")
            ai=self.root/"OfflineAI"
            exe=ai/"ollama.exe"
            self._catalog(ai,info["manifest_sha256"])
            reuse=self.child is not None and self.child.poll() is None
            if self.child is None or self.child.poll() is not None:
                self.close()
                with socket.socket() as s:
                    s.settimeout(1)
                    reuse=s.connect_ex(("127.0.0.1",11435))==0
                if reuse:
                    raise AssistantUnavailable("Private Ollama port 11435 is busy. Close any other copy of Studio and retry.")
                if not reuse:
                    if exe.resolve()!=exe or os.name!="nt":
                        raise ValueError("Check the Windows AI runtime.")
                    with exe.open("rb") as f:
                        if hashlib.file_digest(f,"sha256").hexdigest()!=info["runtime"]:
                            raise ValueError("AI executable changed.")
                    env={k:v for k,v in os.environ.items() if not k.upper().startswith("OLLAMA_")}
                    env.update(OLLAMA_HOST="127.0.0.1:11435",OLLAMA_MODELS=str(ai/"models"),
                               OLLAMA_NO_CLOUD="1",OLLAMA_NOPRUNE="1",OLLAMA_NUM_PARALLEL="1")
                    self.scratch=tempfile.TemporaryDirectory(prefix="vs-assistant-",ignore_cleanup_errors=True)
                    env.update(HOME=self.scratch.name,USERPROFILE=self.scratch.name)
                    self.child=subprocess.Popen([str(exe),"serve"],cwd=ai,env=env,stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self._verified_inventory(expected_tag,info["manifest_sha256"])
                return "existing local service" if reuse else "bundled service"
            except Exception:
                self.close()
                raise

    def close(self):
        with self.lock:
            if self.child is not None and self.child.poll() is None:
                self.child.terminate()
                try:
                    self.child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=5)
            self.child=None
            if self.scratch:
                self.scratch.cleanup()
                self.scratch=None
