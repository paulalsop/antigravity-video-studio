"""Unified structured self-healing errors and atomic file persistence helpers for AVT."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from redaction import make_private, private_opener, redact_obj, redact_text


class AVTError(RuntimeError):
    """Structured domain error designed for 1-turn AI Agent self-healing."""

    def __init__(
        self, error_code: str, message: str, *, retryable: bool = False,
        fix_hint: str = "", next_action: str = "", status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        safe_msg = redact_text(message)
        super().__init__(safe_msg)
        self.error_code = error_code
        self.message = safe_msg
        self.retryable = bool(retryable)
        self.fix_hint = redact_text(fix_hint)
        self.next_action = redact_text(next_action)
        self.status_code = status_code
        self.details = redact_obj(details) if details else None

    def to_response_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ok": False, "error_code": self.error_code, "message": self.message, "error": self.message,
            "retryable": self.retryable, "fix_hint": self.fix_hint, "next_action": self.next_action,
        }
        if self.status_code is not None:
            out["status_code"] = self.status_code
        if self.details:
            out["details"] = self.details
        return redact_obj(out)


_FFMPEG_HINT = "请确认本机已安装 FFmpeg/FFprobe（macOS: brew install ffmpeg）且输入媒体文件未损坏。"
_FFMPEG_NEXT = "调用 avt_doctor 检查本机 FFmpeg、滤镜支持与磁盘空间，再重试合成。"

# (predicate(exc, msg, low, sc), code, retryable, fix_hint, next_action, status_override)
_CLASSIFY_RULES: tuple[tuple[Callable[[Exception, str, str, int | None], bool], str, bool, str, str, int | None], ...] = (
    (lambda e, m, l, sc: sc == 401 or ("api key" in l and ("未配置" in m or "invalid" in l or "unauthorized" in l)),
     "AUTH_REQUIRED", False, "当前站点尚未配置有效的 aitoken API Key，或密钥已失效。",
     "调用 avt_login 或 open_video_studio 引导用户在安全面板内配置密钥（严禁让用户在聊天框粘贴明文 Key）。", 401),
    (lambda e, m, l, sc: sc == 402 or "insufficient" in l or "余额不足" in m,
     "INSUFFICIENT_BALANCE", False, "账户可用余额不足以支付本次生成任务。",
     "先使用 avt_preview_animatic 生成 $0 成本预演片，或引导用户充值 / 切至 draft=true 480p 低价模式。", 402),
    (lambda e, m, l, sc: sc == 429 or "rate_limit" in l or "too many requests" in l,
     "RATE_LIMITED", True, "上游网关触发限流，相同 Idempotency-Key 重试不会重复扣费。",
     "降低 concurrency（例如设为 1 或 2）并等待数秒后重试 avt_run_shots。", 429),
    (lambda e, m, l, sc: sc is not None and sc >= 500,
     "UPSTREAM_UNAVAILABLE", True, "上游视频网关临时不可用，断点续传已保护已完成镜头。",
     "稍后重新调用 avt_run_shots 即可从断点续跑，已成功镜头会自动跳过。", None),
    (lambda e, m, l, sc: "requires_visual_input" in l or ("reference_audio" in l and "visual" in l),
     "REQUIRES_VISUAL_INPUT", False, "使用 reference_audio 时必须至少绑定一张视觉参考图（首帧图或角色定妆图）。",
     "先调用 avt_prepare_anchor 准备一张角色/虚拟形象锚点图，再将其 anchor_id 绑定到镜头。", 422),
    (lambda e, m, l, sc: any(k in l for k in ("privacyinformation", "content_policy", "moderation")) or "审核" in m,
     "CONTENT_POLICY_REJECTED", False, "提示词或参考图触发了内容安全/真人隐私审核规则。",
     "改用卡通/风格化虚拟形象替代真人正脸，或调整敏感描述后使用 avt_update_shot + avt_run_shots(force_reroll=true) 重拍。", 422),
    (lambda e, m, l, sc: "pilot_gate_required" in l,
     "PILOT_GATE_REQUIRED", False, "多章节/长视频工程受预算护栏保护，必须先试拍第 1 章确认风格。",
     "先调用 avt_run_shots(pilot_only=true) 试拍第 1 章；待用户确认满意后再传 approve_pilot=true 放行全片。", None),
    (lambda e, m, l, sc: "min_balance_floor_reached" in l,
     "BALANCE_FLOOR_REACHED", False, "继续提交将触及用户设置的账户保底余额水位。",
     "向用户汇报当前余额与保底水位，经用户同意后调用 avt_guardrails 调低水位或先运行 avt_preview_animatic。", None),
    (lambda e, m, l, sc: "project_budget_exceeded" in l,
     "PROJECT_BUDGET_EXCEEDED", False, "预计花费已超出本工程预算上限。",
     "改用 draft=true (480p 样片) / 纯代码 motion_card 替代部分镜头，或请用户确认后调高工程 budget_limit。", None),
    (lambda e, m, l, sc: ("ffmpeg" in l or "ffprobe" in l) and (isinstance(e, FileNotFoundError) or "not found" in l),
     "FFMPEG_MISSING", False, _FFMPEG_HINT, _FFMPEG_NEXT, None),
    (lambda e, m, l, sc: "ffmpeg" in l or "ffprobe" in l,
     "FFMPEG_FAILED", False, _FFMPEG_HINT, _FFMPEG_NEXT, None),
    (lambda e, m, l, sc: isinstance(e, FileNotFoundError) and ("工程" in m or "project" in l),
     "PROJECT_NOT_FOUND", False, "指定的工程不存在或当前尚无活跃工程。",
     "调用 avt_status 查看已有工程列表，或调用 avt_create_project 创建新工程。", None),
    (lambda e, m, l, sc: isinstance(e, FileNotFoundError),
     "FILE_NOT_FOUND", False, "引用的本地素材、音频或输出文件不存在。",
     "检查路径拼写，或先通过 avt_prepare_anchor 上传/生成所需素材。", None),
    (lambda e, m, l, sc: isinstance(e, KeyError) or "未在工程中找到镜头" in m,
     "SHOT_NOT_FOUND", False, "指定的 shot_id 不存在于当前工程分镜中。",
     "调用 avt_status 或 avt_validate_storyboard 查看准确的 chapter_id 与 shot_id 列表。", None),
    (lambda e, m, l, sc: "尚无已就绪的视频片段" in m,
     "NO_READY_CLIPS", False, "当前工程还没有任何已渲染完成的镜头视频可供 FFmpeg 合成。",
     "先调用 avt_preview_animatic（$0 免费预演）或 avt_run_shots 渲染镜头后再合成。", None),
    (lambda e, m, l, sc: isinstance(e, ValueError),
     "INVALID_PARAMETER", False, "传入参数不符合工具约束或缺少必填字段。",
     "检查错误消息中的字段要求并修正参数后重试。", 400),
    (lambda e, m, l, sc: any(k in l for k in ("timeout", "connect")) or "超时" in m or "网络" in m,
     "NETWORK_ERROR", True, "网络波动或远端超时，本地已保存已完成断点。",
     "调用 avt_doctor(test_connectivity=true) 检查连通性，或直接重试当前操作。", None),
)


def classify_exception(exc: Exception) -> AVTError:
    """Convert any raw Python / HTTP / FFmpeg exception into a structured self-healing AVTError."""
    if isinstance(exc, AVTError):
        return exc
    msg = redact_text(str(exc))
    low = msg.lower()
    sc: int | None = getattr(exc, "status_code", None)
    for pred, code, retryable, hint, nxt, sc_ovr in _CLASSIFY_RULES:
        if pred(exc, msg, low, sc):
            return AVTError(code, msg, retryable=retryable, fix_hint=hint, next_action=nxt, status_code=sc or sc_ovr)
    return AVTError(
        "INTERNAL_ERROR", msg, retryable=False,
        fix_hint="发生未预期错误，请查看诊断信息。",
        next_action="调用 avt_doctor 检查运行环境状态，并核对输入参数。",
        status_code=sc,
    )


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def atomic_write_text(path: Path, content: str, *, private: bool = False) -> Path:
    """Atomically write UTF-8 text via sibling temp file + fsync + os.replace."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        kwargs: dict[str, Any] = {"encoding": "utf-8", **({"opener": private_opener} if private else {})}
        with open(tmp_path, "w", **kwargs) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if private:
            make_private(tmp_path)
        os.replace(tmp_path, dest)
        if private:
            make_private(dest)
        return dest
    except BaseException:
        _unlink_quietly(tmp_path)
        raise


def atomic_write_json(path: Path, data: Any, *, private: bool = False) -> Path:
    return atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False), private=private)


def atomic_copy_file(src: Path, dest: Path) -> Path:
    """Stream-copy a potentially huge media file atomically without loading it into RAM."""
    src_p, dest_p = Path(src), Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if src_p.resolve() == dest_p.resolve():
        return dest_p
    tmp_path = dest_p.parent / f".{dest_p.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        shutil.copy2(src_p, tmp_path)
        os.replace(tmp_path, dest_p)
        return dest_p
    except BaseException:
        _unlink_quietly(tmp_path)
        raise


def make_sibling_tmp_path(dest: Path, suffix: str | None = None) -> Path:
    """Return a unique sibling temp path preserving extension for FFmpeg muxer detection."""
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    ext = suffix if suffix is not None else (dest_p.suffix or ".tmp")
    return dest_p.parent / f".{dest_p.stem}.{os.getpid()}.{secrets.token_hex(4)}.tmp{ext}"


def cleanup_stale_tmp_files(root: Path, *, max_age_seconds: float = 0.0) -> list[str]:
    """Remove orphaned AVT temp files (.*.tmp*, *.part.tmp, _sub_pngs) under a project or data dir."""
    base = Path(root)
    if not base.exists():
        return []
    now, removed = time.time(), []
    for p in list(base.rglob("*")):
        name = p.name
        is_tmp_file = p.is_file() and (name.endswith(".tmp") or name.endswith(".part.tmp") or (name.startswith(".") and ".tmp." in name))
        is_tmp_dir = p.is_dir() and name == "_sub_pngs"
        if not (is_tmp_file or is_tmp_dir):
            continue
        try:
            if max_age_seconds > 0 and (now - p.stat().st_mtime) < max_age_seconds:
                continue
            if is_tmp_dir:
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
            removed.append(str(p))
        except OSError:
            continue
    return removed


def safe_temp_dir(prefix: str = "avt_") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))
