"""每回合 provider usage 的只读汇总。

职责参考 Pi MIT 固定提交 a14cdf90f0a76532f3e20bc3c01872837cef24ba 的
packages/ai 用量字段（input/output/cacheRead/cacheWrite）与
packages/coding-agent/src/core/cache-stats.ts（按 assistant 消息累计、
不报告缓存的 provider 不计入）。本模块独立实现，只读取已持久的
``model_usage`` / ``context_summary_usage`` 条目，不写会话、不估算 token。

只有字段类型、取值范围与 provider 语义均可验证的记录才计入合计；
缺失、类型错误、负数、超大值、内部不一致或全零的记录单独计数并标注原因。
provider 未上报 usage 的请求持久为 ``usage: null``，除计入原因 ``missing`` 外
另以 ``unreportedRequests`` 计数，与“上报为全零”（原因 ``zero``，含旧会话里
由旧版内核把缺失写成全零的记录，不改写历史）区分。
provider / model 来源列表只保留合理长度内的前若干条，避免损坏或伪造的
持久记录放大只读响应；这不改变任何计数。
费用没有可信价目来源，始终为 ``None``。
"""
from __future__ import annotations

from typing import Any, Iterable

from boss_harness.compaction import verified_policy
from boss_harness.item_content import wire_text

# 单次请求合理上限：远大于任何已知上下文窗口，用于拒绝明显异常的中转数据。
MAX_REQUEST_TOKENS = 50_000_000
_FIELDS = ("input", "output", "cache_read", "cache_write")
# provider 实际上报的字段；未上报的字段返回 None，避免把 0 当成事实。
_REPORTED = {
    "openai": {"cacheRead": True, "cacheWrite": False, "reasoning": True},
    "anthropic": {"cacheRead": True, "cacheWrite": True, "reasoning": False},
}
SOURCE = "provider-usage"


def _int(value: Any) -> bool:
    return type(value) is int


def verify_usage(provider: Any, usage: Any) -> tuple[dict | None, str | None]:
    """Return (normalized usage, None) or (None, reason)."""
    if not isinstance(provider, str) or provider not in _REPORTED:
        return None, "unknownProvider"
    if usage is None:
        return None, "missing"
    if not isinstance(usage, dict):
        return None, "invalidType"
    values = {name: usage.get(name) for name in _FIELDS}
    reasoning = usage.get("reasoning")
    if any(not _int(v) for v in values.values()) or (reasoning is not None and not _int(reasoning)):
        return None, "invalidType"
    if any(v < 0 for v in values.values()) or (reasoning is not None and reasoning < 0):
        return None, "negative"
    if any(v > MAX_REQUEST_TOKENS for v in values.values()) or (
            reasoning is not None and reasoning > MAX_REQUEST_TOKENS):
        return None, "outOfRange"
    if provider == "openai":
        # Responses 的 input_tokens 已包含 cached_tokens；reasoning 包含在 output 内。
        if values["cache_read"] > values["input"] or (reasoning is not None and reasoning > values["output"]):
            return None, "inconsistent"
        prompt = values["input"]
        uncached = values["input"] - values["cache_read"]
    else:
        # Anthropic 的 input_tokens 不含缓存读写。
        prompt = values["input"] + values["cache_read"] + values["cache_write"]
        uncached = values["input"]
    if prompt + values["output"] == 0:
        return None, "zero"
    if prompt > MAX_REQUEST_TOKENS:
        return None, "outOfRange"
    reported = _REPORTED[provider]
    return {
        "promptTokens": prompt, "uncachedInputTokens": uncached, "outputTokens": values["output"],
        "cacheReadTokens": values["cache_read"] if reported["cacheRead"] else None,
        "cacheWriteTokens": values["cache_write"] if reported["cacheWrite"] else None,
        "reasoningTokens": reasoning if reported["reasoning"] else None,
    }, None


def _empty() -> dict:
    return {"requests": 0, "verifiedRequests": 0, "unverifiedRequests": 0, "unreportedRequests": 0,
            "unverifiedReasons": {},
            "promptTokens": 0, "uncachedInputTokens": 0, "outputTokens": 0,
            "cacheReadTokens": None, "cacheWriteTokens": None, "reasoningTokens": None,
            "costUsd": None, "costSource": "unavailable"}


# provider/model 只用于展示来源，不参与计数；上限防止损坏或伪造的持久记录
# 让 thread/usage/read 与 thread/export 的响应超过单页传输上限。
MAX_PROVENANCE_ITEMS = 8
MAX_PROVIDER_CHARS = 64
MAX_MODEL_CHARS = 200


def _provenance(values: list, value: Any, limit: int) -> None:
    if len(values) >= MAX_PROVENANCE_ITEMS or not isinstance(value, str):
        return
    # 持久记录可能含外部改写或 surrogateescape 路径留下的孤立代理项；
    # 与会话读取共用降级规则，避免一条坏来源让整个用量响应无法编码。
    value = wire_text(value)
    if not 0 < len(value) <= limit or value in values:
        return
    values.append(value)


def _add(bucket: dict, provider: Any, model: Any, usage: Any) -> dict | None:
    """Accumulate one request and return its verified usage for callers that need it."""
    bucket["requests"] += 1
    if "providers" in bucket:
        _provenance(bucket["providers"], provider, MAX_PROVIDER_CHARS)
    if "models" in bucket:
        _provenance(bucket["models"], model, MAX_MODEL_CHARS)
    normalized, reason = verify_usage(provider, usage)
    if normalized is None:
        bucket["unverifiedRequests"] += 1
        if reason == "missing":
            # unverifiedRequests 的子集：provider 没有给出 usage，不是上报为 0。
            bucket["unreportedRequests"] += 1
        bucket["unverifiedReasons"][reason] = bucket["unverifiedReasons"].get(reason, 0) + 1
        return None
    bucket["verifiedRequests"] += 1
    for key in ("promptTokens", "uncachedInputTokens", "outputTokens"):
        bucket[key] += normalized[key]
    for key in ("cacheReadTokens", "cacheWriteTokens", "reasoningTokens"):
        if normalized[key] is not None:
            bucket[key] = (bucket[key] or 0) + normalized[key]
    return normalized


def _merge(total: dict, part: dict) -> None:
    for key in ("requests", "verifiedRequests", "unverifiedRequests", "unreportedRequests",
                "promptTokens", "uncachedInputTokens", "outputTokens"):
        total[key] += part[key]
    for reason, count in part["unverifiedReasons"].items():
        total["unverifiedReasons"][reason] = total["unverifiedReasons"].get(reason, 0) + count
    for key in ("cacheReadTokens", "cacheWriteTokens", "reasoningTokens"):
        if part[key] is not None:
            total[key] = (total[key] or 0) + part[key]


MAX_SUMMARY_JOBS = 50
_BRANCH_SUMMARY = "branch_summary"
# 缓存未命中噪声下限：与 Pi cache-stats.ts 的 NOISE_FLOOR_TOKENS 一致，
# 只统计严格大于该值的未命中，避免每轮少量不可避免的前缀差异被算作浪费。
CACHE_MISS_FLOOR = 1024


def bounded_identifier(value: Any) -> str | None:
    """有界标识的共享规范化：先校验长度，再按会话读取规则降级文本。"""
    if not isinstance(value, str) or not 0 < len(value) <= 128:
        return None
    value = wire_text(value)
    return value if value else None


def _job_metadata(entry_type: str, payload: dict) -> dict:
    """只取摘要任务与回合、原因的已验证关联；缺失字段保持 None。"""
    if entry_type == _BRANCH_SUMMARY:
        return {"kind": "branchSummary", "turnId": bounded_identifier(payload.get("targetTurnId")),
                "throughTurnId": None, "reason": None, "origin": "model"}
    reason = payload.get("reason")
    origin = payload.get("origin")
    return {"kind": "compaction", "turnId": bounded_identifier(payload.get("turnId")),
            "throughTurnId": bounded_identifier(payload.get("throughTurnId")),
            "reason": reason if isinstance(reason, str) and reason in {"threshold", "budget", "overflow"} else None,
            "origin": origin if isinstance(origin, str) and origin in {"user", "model"} else None}


def summarize_usage(entries: Iterable[dict], active_turn_ids: set[str] | None = None,
                    turn_policies: dict[str, Any] | None = None,
                    active_job_id: str | None = None) -> dict:
    """Aggregate persisted usage records per turn (file order) plus summary-task totals.

    ``turn_policies`` maps a turn to its recorded compaction policy; only policies
    that pass the same validation as ``thread/export`` are attached, and turns
    without a valid record keep no ``compactionPolicy`` field.

    Summary-task usage is also grouped by ``jobId`` (last ``MAX_SUMMARY_JOBS``)
    with the turn, summarized-through turn, reason and origin recorded on the
    matching checkpoint or branch-summary entry. Usage records without a job id
    still count in totals.
    ``active_job_id`` marks that job with ``active: True`` when it is among the
    reported jobs; it is the caller's validated current-branch checkpoint job,
    never inferred from the usage records themselves.

    In the log view (``active_turn_ids`` is None) the same scan also estimates
    cache misses following Pi's ``cache-stats.ts``: each verified request is
    compared with the previous one, ``min(previousPrompt, prompt) - cacheRead``
    is charged when it exceeds ``CACHE_MISS_FLOOR``, invalid records neither
    count nor become the baseline, and ``context_checkpoint`` / branch-summary
    entries reset the baseline while recording the before/after prompt and cache
    read tokens of the first valid request on each side as ``compaction``.
    The branch view is a projection with
    interleaved abandoned requests, so a linear baseline is not meaningful
    there and no miss estimate is reported.
    """
    turns: dict[str, dict] = {}
    summary = _empty()
    jobs: dict[str, dict] = {}
    job_meta: dict[str, dict] = {}
    track_cache = active_turn_ids is None
    cache_prev_prompt: int | None = None
    cache_prev_read = 0
    cache_reported = False
    cache_missed_tokens = 0
    cache_miss_count = 0
    cache_compaction = {
        "count": 0,
        "beforePromptTokens": 0, "beforeCacheReadTokens": 0,
        "afterPromptTokens": 0, "afterCacheReadTokens": 0,
    }
    cache_compaction_before: dict[str, int] | None = None
    for entry in entries:
        kind = entry.get("type")
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            continue
        if kind in ("context_checkpoint", _BRANCH_SUMMARY):
            job_id = bounded_identifier(payload.get("summaryJobId"))
            if job_id is not None:
                meta = job_meta.get(job_id)
                if meta is None:
                    meta = job_meta[job_id] = _job_metadata(kind, payload)
                else:
                    for key, value in _job_metadata(kind, payload).items():
                        if meta.get(key) is None:
                            meta[key] = value
            if track_cache:
                # 上下文被摘要替换后，相邻请求的前缀不再可比；
                # 记录边界前后的首个有效请求，量化压缩对缓存命中的影响。
                if cache_prev_prompt is not None:
                    cache_compaction_before = {
                        "promptTokens": cache_prev_prompt,
                        "cacheReadTokens": cache_prev_read,
                    }
                cache_prev_prompt = None
                cache_prev_read = 0
                cache_reported = False
        elif kind == "turn":
            if (track_cache and payload.get("status") == "running"
                    and bounded_identifier(payload.get("continuedFromTurnId")) is not None):
                # 续接回合从新的上下文边界开始，前序区间的请求基线不再可比。
                cache_prev_prompt = None
                cache_reported = False
        elif kind == "model_usage":
            turn_id = bounded_identifier(payload.get("turnId"))
            if turn_id is None:
                continue
            if active_turn_ids is not None and turn_id not in active_turn_ids:
                continue
            bucket = turns.get(turn_id)
            if bucket is None:
                bucket = turns[turn_id] = {"turnId": turn_id, "providers": [], "models": [], **_empty()}
                policy = verified_policy((turn_policies or {}).get(turn_id))
                if policy is not None:
                    # 持久压缩策略的 model 只校验长度与空白，可能含损坏代理项；
                    # 用量响应仍须可编码，展示值与来源字段使用同一降级规则。
                    policy = {key: wire_text(value) if isinstance(value, str) else value
                              for key, value in policy.items()}
                    bucket["compactionPolicy"] = policy
            normalized = _add(bucket, payload.get("provider"), payload.get("model"), payload.get("usage"))
            if not track_cache or normalized is None:
                continue
            prompt = normalized["promptTokens"]
            if prompt <= 0:
                # 没有 prompt 的请求不能作为下一次比较的基线。
                continue
            cache_read = normalized["cacheReadTokens"] or 0
            cache_write = normalized["cacheWriteTokens"] or 0
            # 只有此前出现过缓存活动时才把零读取算作未命中；
            # 完全不支持缓存的 provider 不应被计入。
            if cache_prev_prompt is not None and (cache_read + cache_write > 0 or cache_reported):
                missed = min(cache_prev_prompt, prompt) - cache_read
                if missed > CACHE_MISS_FLOOR:
                    cache_missed_tokens += missed
                    cache_miss_count += 1
            if cache_compaction_before is not None:
                cache_compaction["count"] += 1
                cache_compaction["beforePromptTokens"] += cache_compaction_before["promptTokens"]
                cache_compaction["beforeCacheReadTokens"] += cache_compaction_before["cacheReadTokens"]
                cache_compaction["afterPromptTokens"] += prompt
                cache_compaction["afterCacheReadTokens"] += cache_read
                cache_compaction_before = None
            cache_prev_prompt = prompt
            cache_prev_read = cache_read
            cache_reported = cache_reported or cache_read + cache_write > 0
        elif kind == "context_summary_usage":
            _add(summary, payload.get("provider"), payload.get("model"), payload.get("usage"))
            job_id = bounded_identifier(payload.get("jobId"))
            if job_id is not None:
                bucket = jobs.get(job_id)
                if bucket is None:
                    bucket = jobs[job_id] = {"jobId": job_id, "providers": [], "models": [], **_empty()}
                _add(bucket, payload.get("provider"), payload.get("model"), payload.get("usage"))
    for job_id, bucket in jobs.items():
        for key in ("kind", "turnId", "throughTurnId", "reason", "origin"):
            bucket[key] = (job_meta.get(job_id) or {}).get(key)
        if active_job_id is not None and job_id == active_job_id:
            bucket["active"] = True
    totals = _empty()
    for bucket in turns.values():
        _merge(totals, bucket)
    _merge(totals, summary)
    result = {"turns": list(turns.values()), "summaryTasks": summary, "totals": totals,
              "summaryJobs": list(jobs.values())[-MAX_SUMMARY_JOBS:], "summaryJobCount": len(jobs),
              "summaryJobsTruncated": len(jobs) > MAX_SUMMARY_JOBS}
    if track_cache:
        cache_waste: dict[str, Any] = {
            "missedTokens": cache_missed_tokens, "missCount": cache_miss_count,
        }
        if cache_compaction["count"] > 0:
            cache_waste["compaction"] = cache_compaction
        result["cacheWaste"] = cache_waste
    return result
