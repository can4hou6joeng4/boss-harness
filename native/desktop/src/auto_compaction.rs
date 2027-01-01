use serde_json::{Value, json};

pub(super) const DEFAULT_TRIGGER_PERCENT: u32 = 80;
pub(super) const DEFAULT_KEEP_RECENT_TOKENS: u32 = 20_000;

const TRIGGER_ERROR: &str = "触发阈值必须是 1 到 100 的整数百分比。";
const KEEP_ERROR: &str = "近期保留目标必须是 1 到 1000000 的整数 token。";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct CompactionOverride {
    pub(super) enabled: bool,
    pub(super) trigger_percent: u32,
    pub(super) keep_recent_tokens: u32,
}

impl CompactionOverride {
    pub(super) fn default_policy() -> Self {
        Self {
            enabled: true,
            trigger_percent: DEFAULT_TRIGGER_PERCENT,
            keep_recent_tokens: DEFAULT_KEEP_RECENT_TOKENS,
        }
    }

    pub(super) fn to_json(self) -> Value {
        json!({
            "enabled": self.enabled,
            "triggerPercent": self.trigger_percent,
            "keepRecentTokens": self.keep_recent_tokens,
        })
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct CompactionDraft {
    pub(super) enabled: bool,
    pub(super) trigger_percent: String,
    pub(super) keep_recent_tokens: String,
}

impl CompactionDraft {
    fn from_policy(policy: CompactionOverride) -> Self {
        Self {
            enabled: policy.enabled,
            trigger_percent: policy.trigger_percent.to_string(),
            keep_recent_tokens: policy.keep_recent_tokens.to_string(),
        }
    }

    pub(super) fn validate(&self) -> Result<CompactionOverride, &'static str> {
        let trigger = parse_bounded(&self.trigger_percent, 1, 100).ok_or(TRIGGER_ERROR)?;
        let keep = parse_bounded(&self.keep_recent_tokens, 1, 1_000_000).ok_or(KEEP_ERROR)?;
        Ok(CompactionOverride {
            enabled: self.enabled,
            trigger_percent: trigger,
            keep_recent_tokens: keep,
        })
    }
}

fn parse_bounded(text: &str, min: u32, max: u32) -> Option<u32> {
    let trimmed = text.trim();
    if trimmed.is_empty() || !trimmed.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    let value: u32 = trimmed.parse().ok()?;
    (min..=max).contains(&value).then_some(value)
}

/// 下一回合自动压缩覆盖：草稿只影响「应用到下一条」之后的一次发送。
///
/// 覆盖在发送请求发起时立即消耗；明确拒绝时凭取出时的标记恢复，
/// 期间重新应用、清除或再次取用则不再恢复；未知结果不恢复、不自动重试。
#[derive(Clone, Debug)]
pub(super) struct AutoCompactionState {
    pub(super) draft: CompactionDraft,
    pub(super) applied: Option<CompactionOverride>,
    pub(super) error: Option<String>,
    pub(super) dirty: bool,
    defaults: CompactionOverride,
    stamp: u64,
    consumed_stamp: Option<u64>,
}

impl Default for AutoCompactionState {
    fn default() -> Self {
        let defaults = CompactionOverride::default_policy();
        Self {
            draft: CompactionDraft::from_policy(defaults),
            applied: None,
            error: None,
            dirty: false,
            defaults,
            stamp: 0,
            consumed_stamp: None,
        }
    }
}

impl AutoCompactionState {
    fn bump(&mut self) -> u64 {
        self.stamp = self.stamp.wrapping_add(1);
        self.stamp
    }

    /// 内核能力摘要到达后同步默认值；未手改草稿且没有待应用覆盖时跟随更新。
    pub(super) fn sync_defaults(&mut self, defaults: Option<CompactionOverride>) {
        let Some(defaults) = defaults else {
            return;
        };
        self.defaults = defaults;
        if !self.dirty && self.applied.is_none() {
            self.draft = CompactionDraft::from_policy(defaults);
        }
    }

    pub(super) fn apply(&mut self) -> bool {
        match self.draft.validate() {
            Ok(policy) => {
                self.applied = Some(policy);
                self.error = None;
                self.dirty = false;
                self.consumed_stamp = None;
                self.bump();
                self.draft = CompactionDraft::from_policy(policy);
                true
            }
            Err(message) => {
                self.error = Some(message.to_owned());
                false
            }
        }
    }

    pub(super) fn clear(&mut self) {
        self.applied = None;
        self.error = None;
        self.dirty = false;
        self.consumed_stamp = None;
        self.bump();
        self.draft = CompactionDraft::from_policy(self.defaults);
    }

    pub(super) fn reset(&mut self) {
        self.applied = None;
        self.error = None;
        self.dirty = false;
        self.consumed_stamp = None;
        self.bump();
        self.draft = CompactionDraft::from_policy(self.defaults);
    }

    pub(super) fn take(&mut self) -> Option<(CompactionOverride, u64)> {
        let policy = self.applied.take()?;
        self.dirty = false;
        self.consumed_stamp = Some(self.bump());
        Some((policy, self.stamp))
    }

    pub(super) fn restore(&mut self, policy: CompactionOverride, stamp: u64) {
        if self.applied.is_none() && self.consumed_stamp == Some(stamp) {
            self.applied = Some(policy);
            self.consumed_stamp = None;
            self.draft = CompactionDraft::from_policy(policy);
        }
    }

    pub(super) fn discard_consumed(&mut self) {
        self.consumed_stamp = None;
    }

    pub(super) fn status_text(&self) -> Option<String> {
        self.applied.map(|policy| {
            format!(
                "已应用：{} · 阈值 {}% · 近期保留 {} token（仅下一条发送）",
                if policy.enabled { "开启" } else { "关闭" },
                policy.trigger_percent,
                policy.keep_recent_tokens
            )
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn draft(enabled: bool, trigger: &str, keep: &str) -> CompactionDraft {
        CompactionDraft {
            enabled,
            trigger_percent: trigger.to_owned(),
            keep_recent_tokens: keep.to_owned(),
        }
    }

    #[test]
    fn serializes_only_supported_override_fields() {
        let policy = CompactionOverride {
            enabled: false,
            trigger_percent: 55,
            keep_recent_tokens: 4096,
        };
        assert_eq!(
            policy.to_json(),
            json!({"enabled": false, "triggerPercent": 55, "keepRecentTokens": 4096})
        );
    }

    #[test]
    fn validates_bounds_and_integer_text() {
        assert_eq!(
            draft(true, "1", "1").validate(),
            Ok(CompactionOverride {
                enabled: true,
                trigger_percent: 1,
                keep_recent_tokens: 1
            })
        );
        assert_eq!(
            draft(false, "100", "1000000").validate(),
            Ok(CompactionOverride {
                enabled: false,
                trigger_percent: 100,
                keep_recent_tokens: 1_000_000
            })
        );
        for (trigger, keep, message) in [
            ("0", "10", TRIGGER_ERROR),
            ("101", "10", TRIGGER_ERROR),
            ("8.5", "10", TRIGGER_ERROR),
            ("", "10", TRIGGER_ERROR),
            ("-1", "10", TRIGGER_ERROR),
            ("+5", "10", TRIGGER_ERROR),
            ("80", "0", KEEP_ERROR),
            ("80", "1000001", KEEP_ERROR),
            ("80", "1e3", KEEP_ERROR),
            ("80", "", KEEP_ERROR),
        ] {
            assert_eq!(draft(true, trigger, keep).validate(), Err(message));
        }
    }

    #[test]
    fn apply_validates_then_marks_applied_and_clear_restores_defaults() {
        let mut state = AutoCompactionState::default();
        state.draft = draft(false, "0", "10");
        assert!(!state.apply());
        assert!(state.applied.is_none());
        assert_eq!(state.error.as_deref(), Some(TRIGGER_ERROR));

        state.draft = draft(false, "60", "5000");
        assert!(state.apply());
        assert_eq!(
            state.applied,
            Some(CompactionOverride {
                enabled: false,
                trigger_percent: 60,
                keep_recent_tokens: 5000
            })
        );
        assert!(state.error.is_none());
        state.clear();
        assert!(state.applied.is_none());
        assert_eq!(
            state.draft,
            CompactionDraft::from_policy(CompactionOverride::default_policy())
        );
    }

    #[test]
    fn take_consumes_and_restore_requires_matching_stamp() {
        let mut state = AutoCompactionState::default();
        state.draft = draft(true, "50", "1000");
        assert!(state.apply());
        let (policy, stamp) = state.take().expect("applied override");
        assert_eq!(policy.trigger_percent, 50);
        assert!(state.take().is_none());
        state.restore(policy, stamp);
        assert_eq!(state.applied, Some(policy));

        // 取出后重新应用：旧回执不再恢复
        let (old, old_stamp) = state.take().expect("applied override");
        state.draft = draft(false, "40", "2000");
        assert!(state.apply());
        state.restore(old, old_stamp);
        assert_eq!(state.applied.map(|p| p.trigger_percent), Some(40));

        // 取出后清除：旧回执不再恢复
        let (old, old_stamp) = state.take().expect("applied override");
        state.clear();
        state.restore(old, old_stamp);
        assert!(state.applied.is_none());

        // 未知结果不恢复：丢弃取出标记后 restore 无效
        state.draft = draft(true, "70", "3000");
        assert!(state.apply());
        let (old, old_stamp) = state.take().expect("applied override");
        state.discard_consumed();
        state.restore(old, old_stamp);
        assert!(state.applied.is_none());
    }

    #[test]
    fn reset_clears_applied_draft_and_error() {
        let mut state = AutoCompactionState::default();
        state.draft = draft(true, "999", "3000");
        assert!(!state.apply());
        state.draft = draft(true, "70", "3000");
        assert!(state.apply());
        state.reset();
        assert!(state.applied.is_none());
        assert!(state.error.is_none());
        assert!(!state.dirty);
        assert_eq!(
            state.draft,
            CompactionDraft::from_policy(CompactionOverride::default_policy())
        );
    }

    #[test]
    fn defaults_follow_capability_summary_until_user_edits() {
        let mut state = AutoCompactionState::default();
        let defaults = CompactionOverride {
            enabled: false,
            trigger_percent: 65,
            keep_recent_tokens: 12_000,
        };
        state.sync_defaults(Some(defaults));
        assert_eq!(state.draft, CompactionDraft::from_policy(defaults));
        state.dirty = true;
        let other = CompactionOverride {
            enabled: true,
            trigger_percent: 90,
            keep_recent_tokens: 30_000,
        };
        state.sync_defaults(Some(other));
        assert_eq!(state.draft.trigger_percent, "65");
        state.sync_defaults(None);
        assert_eq!(state.draft.trigger_percent, "65");
    }
}
