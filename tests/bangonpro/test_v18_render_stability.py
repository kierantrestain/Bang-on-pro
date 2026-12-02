"""V1.8 render stability unit tests — MLT consumer-side resize stall guard.

MLT 7's avformat consumer stalls/crashes on 4K60 + qtblend/kdenlivetitle timelines when
output dimensions (``width=``, ``height=``, ``s=WxH``) are passed directly to ``melt``.
``render_kdenlive_project_with_melt`` strips resize props before calling ``melt`` and
applies the resize cleanly via ``ffmpeg`` afterwards.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from bangonpro.ai_engine import project_builder as pb


def test_extract_consumer_resize_parses_dimensions_and_preserves_safe_props():
    safe, size = pb._extract_consumer_resize(["real_time=-2", "s=1280x720", "threads=4"])
    assert safe == ["real_time=-2", "threads=4"]
    assert size == (1280, 720)

    safe2, size2 = pb._extract_consumer_resize(["width=360", "height=640", "real_time=-2"])
    assert safe2 == ["real_time=-2"]
    assert size2 == (360, 640)

    safe3, size3 = pb._extract_consumer_resize(["width=1920"])
    assert safe3 == []
    assert size3 == (1920, -2)

    safe4, size4 = pb._extract_consumer_resize(["height=1080"])
    assert safe4 == []
    assert size4 == (-2, 1080)

    safe5, size5 = pb._extract_consumer_resize(["real_time=-2"])
    assert safe5 == ["real_time=-2"]
    assert size5 is None


def test_render_with_resize_strips_melt_dims_and_post_scales_with_ffmpeg(tmp_path: Path, monkeypatch):
    proj = tmp_path / "draft.kdenlive"
    proj.write_text("<mlt/>", encoding="utf-8")
    out = tmp_path / "out.mp4"

    seen_melt: list[list[str]] = []
    seen_ffmpeg: list[list[str]] = []

    def fake_melt(cmd: list[str], *, env: dict[str, str], stall_sec: float | None = None):
        seen_melt.append(list(cmd))
        # Ensure consumer resize props were stripped from the melt invocation
        assert not any(
            arg.startswith(("s=", "width=", "height=")) for arg in cmd
        ), f"Resize prop leaked to melt: {cmd}"
        # Create the native temp file that melt would write
        avf = next(a for a in cmd if a.startswith("avformat:"))
        target = Path(avf.split("avformat:", 1)[1])
        target.write_bytes(b"fake-native-mp4")
        return 0, ""

    def fake_run(cmd: list[str], **kwargs):
        seen_ffmpeg.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"fake-scaled-mp4")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def fake_probe(path: Path):
        return {
            "width": 1280,
            "height": 720,
            "duration_sec": 10.0,
            "video_codec": "h264",
            "audio_codec": "aac",
            "fps": 59.94,
        }

    monkeypatch.setattr(pb, "run_melt_watched", fake_melt)
    monkeypatch.setattr(pb.subprocess, "run", fake_run)
    monkeypatch.setattr(pb, "probe_media_file", fake_probe)

    probe = pb.render_kdenlive_project_with_melt(
        proj,
        out,
        video_codec="libx264",
        video_bitrate="4M",
        preset="ultrafast",
        consumer_props=["s=1280x720", "real_time=-2"],
    )

    assert len(seen_melt) == 1
    assert "real_time=-2" in seen_melt[0]
    assert len(seen_ffmpeg) == 1
    assert "scale=1280:720" in seen_ffmpeg[0]
    assert "-preset" in seen_ffmpeg[0]
    # Native temp file must be cleaned up after post-scale
    assert not out.with_name(out.stem + ".native_tmp" + out.suffix).exists()
    assert out.is_file()
    assert probe["width"] == 1280 and probe["height"] == 720


def test_parse_peak_rss_mb_supports_macos_and_linux_time_output():
    from tests.bangonpro.acceptance.bench_4k_memory import _parse_peak_rss_mb

    mac_stderr = "       118.42 real       190.12 user        14.22 sys\n          3858759680  maximum resident set size\n"
    assert _parse_peak_rss_mb(mac_stderr) == 3680.0

    linux_stderr = "\tMaximum resident set size (kbytes): 2097152\n"
    assert _parse_peak_rss_mb(linux_stderr) == 2048.0


def test_t6_live_view_verifier_checks_pause_playhead_and_single_step_undo():
    from tests.bangonpro.acceptance.run_t6_live_view import verify_live_view

    class FakeLiveClient:
        def __init__(self) -> None:
            self.rev = 10
            self.playhead = 0
            self.running = False
            self.paused = False
            self.step = 0
            self.total = 0
            self.undo_depth = 0

        def seek_playhead(self, frame: int) -> dict:
            self.playhead = frame
            return {"status": "ok", "playhead_frame": frame}

        def get_playhead(self) -> int:
            return self.playhead

        def state(self) -> dict:
            return {"revision": self.rev, "project_id": "proj-uuid", "sequence_id": "seq_main"}

        def live_execute(self, batch: dict, *, step_delay_ms: int = 300) -> dict:
            self.running = True
            self.paused = False
            self.step = 1
            self.total = len(batch.get("operations", []))
            return {"status": "ok"}

        def live_pause(self) -> dict:
            self.paused = True
            return {"status": "ok"}

        def live_resume(self) -> dict:
            self.paused = False
            self.running = False
            self.step = self.total
            self.playhead = 240
            self.rev += self.total
            self.undo_depth += self.total
            return {"status": "ok"}

        def live_stop(self) -> dict:
            self.running = False
            return {"status": "ok"}

        def live_status(self) -> dict:
            return {
                "status": "ok",
                "live": {
                    "running": self.running,
                    "paused": self.paused,
                    "completed_steps": self.step,
                    "total_steps": self.total,
                    "undo_depth": self.undo_depth,
                },
            }

        def undo(self, *, actor: str = "test") -> dict:
            self.rev += 1
            self.undo_depth = max(0, self.undo_depth - 1)
            return {"status": "ok", "current_revision": self.rev}

    res = verify_live_view(FakeLiveClient())
    assert res["pass"] is True
    assert len(res["checks"]) == 5


def test_snap_cut_to_silence_pushes_edges_out_of_sustained_sound():
    import numpy as np

    from bangonpro.ai_engine.department.editorial_pacing import _snap_cut_to_silence

    # 10 ms windows over 2.0 s: sound runs [0.00..0.30] and [1.50..2.00], silence in (0.30..1.50)
    sustained = np.zeros(200, dtype=bool)
    sustained[0:30] = True
    sustained[150:200] = True

    # Proposed cut [0.25, 1.55] starts inside sound and ends inside sound; must snap cleanly into silence
    s, e = _snap_cut_to_silence(0.25, 1.55, sustained=sustained, offset=0.0, margin_w=4, g_lo=0.20, g_hi=1.60)
    assert s >= 0.34, f"cut_s stayed too close to sound: {s}"
    assert e <= 1.46, f"cut_e stayed too close to sound: {e}"
    assert e - s > 1.0


