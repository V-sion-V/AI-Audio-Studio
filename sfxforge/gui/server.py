"""Zero-dependency Python HTTP server backing SFXForge's REAPER-inspired Web Studio GUI."""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from sfxforge.core.audio_utils import save_wav
from sfxforge.core.engine import SFXEngine
from sfxforge.core.models import SFXProject
from sfxforge.core.registry import get_registry


class StudioState:
    def __init__(self, workspace_root: Path, initial_project: Path | None = None) -> None:
        self.workspace_root = workspace_root.resolve()
        self.registry = get_registry(self.workspace_root)
        self.engine = SFXEngine(registry=self.registry, workspace_root=self.workspace_root)
        self.render_dir = self.workspace_root / ".sfxforge_cache" / "gui_renders"
        self.render_dir.mkdir(parents=True, exist_ok=True)
        self.initial_project = str(initial_project.resolve()) if initial_project else ""
        self.lock = threading.Lock()

    def list_projects(self) -> list[str]:
        found = sorted(self.workspace_root.rglob("*.sfxproj.json"))
        rels = []
        for p in found:
            if ".venv" in p.parts or ".sfxforge_cache" in p.parts:
                continue
            rels.append(p.relative_to(self.workspace_root).as_posix())
        return rels

    def resolve_project_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        return p.resolve() if p.is_absolute() else (self.workspace_root / p).resolve()


def _make_handler(state: StudioState):
    static_html = (Path(__file__).parent / "static" / "index.html").resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, content_type: str) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)

            if parsed.path in ("/", "/index.html"):
                self._send_bytes(static_html.read_bytes(), "text/html; charset=utf-8")
                return

            if parsed.path == "/api/projects":
                self._send_json(
                    {
                        "workspace": str(state.workspace_root),
                        "initial": state.initial_project,
                        "projects": state.list_projects(),
                    }
                )
                return

            if parsed.path == "/api/plugins":
                self._send_json({"plugins": state.registry.list_plugins()})
                return

            if parsed.path == "/api/project":
                rel = qs.get("path", [""])[0]
                if not rel:
                    self._send_json({"error": "Missing path query param"}, status=400)
                    return
                try:
                    fp = state.resolve_project_path(rel)
                    proj = SFXProject.load(fp)
                    self._send_json(
                        {
                            "path": fp.relative_to(state.workspace_root).as_posix()
                            if str(fp).startswith(str(state.workspace_root))
                            else str(fp),
                            "mtime": fp.stat().st_mtime,
                            "project": proj.model_dump(),
                        }
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if parsed.path.startswith("/api/media/"):
                fname = Path(parsed.path.replace("/api/media/", "")).name
                target = state.render_dir / fname
                if not target.exists():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                ctype = "audio/wav" if target.suffix == ".wav" else "image/png"
                self._send_bytes(target.read_bytes(), ctype)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json({"error": f"Invalid JSON: {exc}"}, status=400)
                return

            if parsed.path == "/api/plugins/reload":
                with state.lock:
                    counts = state.registry.reload()
                    state.engine.clear_cache()
                self._send_json({"counts": counts, "plugins": state.registry.list_plugins()})
                return

            if parsed.path == "/api/project/save":
                try:
                    fp = state.resolve_project_path(body["path"])
                    proj = SFXProject.model_validate(body["project"])
                    proj.save(fp)
                    self._send_json({"status": "saved", "path": body["path"], "mtime": fp.stat().st_mtime})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if parsed.path == "/api/render":
                try:
                    proj = SFXProject.model_validate(body["project"])
                    var_idx = int(body.get("variation_index", 0))
                    solo_id = body.get("solo_track_id")
                    with state.lock:
                        res = state.engine.render(
                            proj,
                            variation_index=var_idx,
                            solo_track_id=solo_id,
                            collect_waveforms=True,
                        )
                        qa = state.registry.get_analyzer("telemetry_qa").analyze(
                            res.audio,
                            res.sample_rate,
                            {
                                "target_lufs": proj.spec.target_lufs,
                                "true_peak_max_dbtp": proj.spec.true_peak_ceiling_dbtp + 0.5,
                                "hit_point_ms": proj.spec.hit_point_ms if proj.spec.hit_point_ms is not None else -1.0,
                                "is_loop": proj.spec.asset_type in ("loop", "ambience"),
                            },
                        )
                        rid = f"render_{int(time.time() * 1000)}"
                        wav_file = state.render_dir / f"{rid}.wav"
                        png_file = state.render_dir / f"{rid}.png"
                        save_wav(
                            wav_file,
                            res.audio,
                            res.sample_rate,
                            bit_depth=proj.spec.bit_depth,
                            mono=(proj.spec.spatial_mode == "3d_mono"),
                        )
                        state.registry.get_analyzer("visual_report").analyze(
                            res.audio,
                            res.sample_rate,
                            {
                                "output_path": str(png_file),
                                "title": f"{proj.asset_id} (v{var_idx + 1})",
                                "hit_point_ms": proj.spec.hit_point_ms if proj.spec.hit_point_ms is not None else -1.0,
                            },
                        )
                    self._send_json(
                        {
                            "audio_url": f"/api/media/{wav_file.name}",
                            "spectrogram_url": f"/api/media/{png_file.name}",
                            "duration_ms": round(res.duration_ms, 1),
                            "qa": qa,
                            "clip_waveforms": res.clip_waveforms,
                            "provenance": res.provenance,
                        }
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if parsed.path == "/api/render_variations":
                try:
                    proj = SFXProject.model_validate(body["project"])
                    count = max(2, int(body.get("count", proj.variation_rules.count)))
                    wav_paths = []
                    with state.lock:
                        rid = f"reel_{int(time.time() * 1000)}"
                        for v in range(count):
                            res = state.engine.render(proj, variation_index=v)
                            wp = state.render_dir / f"{rid}_v{v + 1}.wav"
                            save_wav(wp, res.audio, res.sample_rate, bit_depth=proj.spec.bit_depth, mono=(proj.spec.spatial_mode == "3d_mono"))
                            wav_paths.append(str(wp))
                        reel_wav = state.render_dir / f"{rid}_reel.wav"
                        div = state.registry.get_analyzer("variation_diversity").analyze(
                            res.audio,
                            proj.spec.sample_rate,
                            {"file_paths": ",".join(wav_paths), "reel_output_path": str(reel_wav)},
                        )
                    self._send_json({"reel_url": f"/api/media/{reel_wav.name}", "diversity": div})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def launch_gui(
    workspace_root: Path,
    initial_project: Path | None = None,
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    state = StudioState(workspace_root=workspace_root, initial_project=initial_project)
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(state))
    url = f"http://127.0.0.1:{port}/"
    print(f"[SFXForge Studio] Running at {url} (workspace={state.workspace_root})")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SFXForge Studio] Shutting down.")
        server.server_close()
