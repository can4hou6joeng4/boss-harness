use std::collections::HashSet;

use cpui::Ui;
use serde_json::Value;

use crate::{accepts_event, valid_display_char, valid_display_text};

const MAX_ENTRIES: usize = 100;
const MAX_CATALOG_BYTES: usize = 1024 * 1024;

pub(super) struct Skill {
    id: String,
    name: String,
    description: String,
    digest: String,
    writable: bool,
    origin: &'static str,
}

impl Skill {
    pub(super) fn id(&self) -> &str {
        &self.id
    }

    pub(super) fn name(&self) -> &str {
        &self.name
    }

    #[cfg(test)]
    pub(super) fn for_test(id: &str) -> Self {
        Self {
            id: id.to_owned(),
            name: id.to_owned(),
            description: String::new(),
            digest: "0".repeat(64),
            writable: false,
            origin: "测试",
        }
    }
}

pub(super) const MAX_SKILL_BYTES: usize = 64 * 1024;
pub(super) const MAX_ROOT_CHARS: usize = 4096;

pub(super) struct SkillBody {
    id: String,
    content: String,
    digest: String,
    bytes: usize,
    limit_bytes: usize,
}

impl std::fmt::Debug for SkillBody {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("SkillBody")
            .field("id", &self.id)
            .field("content", &"[redacted]")
            .field("digest", &self.digest)
            .field("bytes", &self.bytes)
            .field("limit_bytes", &self.limit_bytes)
            .finish()
    }
}

impl SkillBody {
    pub(super) fn content(&self) -> &str {
        &self.content
    }

    pub(super) fn digest(&self) -> &str {
        &self.digest
    }
}

pub(super) struct Catalog {
    skills: Vec<Skill>,
    problems: usize,
    skills_truncated: bool,
    problems_truncated: bool,
    candidates_truncated: bool,
}

fn flag(row: &Value, key: &str) -> Option<bool> {
    match row.get(key) {
        None => Some(false),
        Some(value) => value.as_bool(),
    }
}

fn origin(row: &Value) -> Option<&'static str> {
    let user = flag(row, "user")?;
    let builtin = flag(row, "builtin")?;
    let source = match row.get("source") {
        Some(value) => value.as_str()?,
        None if user => "user",
        None if builtin => "builtin",
        None => "workspace",
    };
    if (row.get("user").is_some() && user != (source == "user"))
        || (row.get("builtin").is_some() && builtin != (source == "builtin"))
    {
        return None;
    }
    let overrides = match row.get("overrides") {
        None => &[][..],
        Some(values) => values.as_array()?.as_slice(),
    };
    match (source, overrides) {
        ("workspace", []) => Some("工作区"),
        ("workspace", [layer]) if layer == "user" => Some("工作区 · 覆盖用户级"),
        ("workspace", [layer]) if layer == "builtin" => Some("工作区 · 覆盖内置"),
        ("workspace", [first, second]) if first == "user" && second == "builtin" => {
            Some("工作区 · 覆盖用户级、内置")
        }
        ("user", []) => Some("用户级"),
        ("user", [layer]) if layer == "builtin" => Some("用户级 · 覆盖内置"),
        ("builtin", []) => Some("内置"),
        _ => None,
    }
}

fn redact_paths(text: &str) -> String {
    const BOUNDARIES: &[char] = &[
        '，', '。', '；', '：', '、', '“', '”', '「', '」', '"', '（', '）',
    ];
    let mut output = String::new();
    for part in text.split_inclusive(BOUNDARIES) {
        let clause = part.strip_suffix(BOUNDARIES).unwrap_or(part);
        let tokens: Vec<&str> = clause.split_inclusive(char::is_whitespace).collect();
        let is_path_word = |word: &str| {
            word.contains('\\')
                || word.contains("/.")
                || word
                    .rsplit_once('/')
                    .is_some_and(|(_, file)| file.contains('.'))
                || word.match_indices('/').any(|(index, _)| {
                    word.len() > 1
                        && word[..index]
                            .chars()
                            .next_back()
                            .is_none_or(|previous| !previous.is_alphanumeric())
                })
        };
        let mut index = 0;
        while index < tokens.len() {
            let word = tokens[index].trim_end();
            if is_path_word(word) {
                let mut end = index;
                let absolute_path = word.starts_with(['/', '\\', '~'])
                    || word.get(1..3).is_some_and(|drive| {
                        drive.starts_with(':') && drive.ends_with(['/', '\\'])
                    });
                let lookahead_limit = (index + 3).min(tokens.len().saturating_sub(1));
                if absolute_path {
                    for candidate in (index + 1)..=lookahead_limit {
                        let candidate_word = tokens[candidate].trim_end();
                        if candidate_word.contains(['/', '\\']) {
                            end = candidate;
                            break;
                        }
                    }
                }
                if end == index && is_path_word(word) {
                    for candidate in (index + 1)..=lookahead_limit {
                        if is_path_word(tokens[candidate].trim_end()) {
                            end = candidate;
                            break;
                        }
                    }
                }
                if end > index {
                    let final_token = tokens[end];
                    let final_word = final_token.trim_end();
                    output.push_str("已隐藏路径");
                    output.push_str(&final_token[final_word.len()..]);
                    index = end + 1;
                } else {
                    let trailing = &tokens[index][word.len()..];
                    output.push_str("已隐藏路径");
                    output.push_str(trailing);
                    index += 1;
                }
            } else {
                output.push_str(tokens[index]);
                index += 1;
            }
        }
        output.push_str(&part[clause.len()..]);
    }
    output
}

fn display_text(row: &Value, key: &str, limit: usize, truncated: bool) -> Option<String> {
    let value = row.get(key)?.as_str()?;
    if value.chars().count() > limit {
        return None;
    }
    let cleaned: String = value
        .chars()
        .filter(|character| {
            valid_display_char(*character) && !matches!(character, '\u{2028}' | '\u{2029}')
        })
        .collect();
    if key == "name" && cleaned.trim().is_empty() {
        return Some("未命名技能".into());
    }
    let mut text = redact_paths(&cleaned);
    if let Some((end, _)) = text.char_indices().nth(limit) {
        text.truncate(end);
        text.push('…');
    } else if truncated {
        text.push('…');
    }
    Some(text)
}

pub(super) fn parse_catalog(response: &Value) -> Option<Catalog> {
    if serde_json::to_vec(response).ok()?.len() > MAX_CATALOG_BYTES {
        return None;
    }
    let rows = response.get("skills")?.as_array()?;
    let problems = match response.get("problems") {
        None => &[][..],
        Some(values) => values.as_array()?.as_slice(),
    };
    let skills_truncated = flag(response, "skillsTruncated")?;
    let problems_truncated = flag(response, "problemsTruncated")?;
    if rows.len() > MAX_ENTRIES
        || problems.len() > MAX_ENTRIES
        || (skills_truncated && rows.len() != MAX_ENTRIES)
        || (problems_truncated && problems.len() != MAX_ENTRIES)
    {
        return None;
    }
    for problem in problems {
        let id = problem.get("id")?.as_str()?;
        let reason = problem.get("reason")?.as_str()?;
        if id.is_empty()
            || id.chars().count() > 200
            || reason.is_empty()
            || reason.chars().count() > 500
        {
            return None;
        }
    }
    let mut ids = HashSet::with_capacity(rows.len());
    let mut skills = Vec::with_capacity(rows.len());
    for row in rows {
        let id = row.get("id")?.as_str()?;
        let digest = row.get("digest")?.as_str()?;
        if !valid_display_text(id, 200, false)
            || id.contains(['/', '\\'])
            || matches!(id, "." | "..")
            || !ids.insert(id)
            || digest.len() != 64
            || !digest.bytes().all(|byte| byte.is_ascii_hexdigit())
            || row.get("bytes")?.as_u64()? > 64 * 1024
        {
            return None;
        }
        let label = origin(row)?;
        skills.push(Skill {
            id: id.to_owned(),
            name: display_text(row, "name", 200, flag(row, "nameTruncated")?)?,
            description: display_text(row, "description", 500, flag(row, "descriptionTruncated")?)?,
            digest: digest.to_owned(),
            writable: label.starts_with("工作区"),
            origin: label,
        });
    }
    Some(Catalog {
        skills,
        problems: problems.len(),
        skills_truncated,
        problems_truncated,
        candidates_truncated: flag(response, "candidatesTruncated")?,
    })
}

/// 校验单个技能描述符（目录条目与正文回执共用同一口径），返回 id。
pub(super) fn valid_descriptor(row: &Value) -> Option<&str> {
    let id = row.get("id")?.as_str()?;
    let digest = row.get("digest")?.as_str()?;
    if !valid_display_text(id, 200, false)
        || id.contains(['/', '\\'])
        || matches!(id, "." | "..")
        || digest.len() != 64
        || !digest.bytes().all(|byte| byte.is_ascii_hexdigit())
        || row.get("bytes")?.as_u64()? > MAX_SKILL_BYTES as u64
    {
        return None;
    }
    display_text(row, "name", 200, flag(row, "nameTruncated")?)?;
    display_text(row, "description", 500, flag(row, "descriptionTruncated")?)?;
    origin(row)?;
    Some(id)
}

pub(super) fn parse_skill_read(response: &Value, expected_id: &str) -> Option<SkillBody> {
    if serde_json::to_vec(response).ok()?.len() > MAX_CATALOG_BYTES {
        return None;
    }
    let id = valid_descriptor(response)?;
    if id != expected_id {
        return None;
    }
    let content = response.get("content")?.as_str()?;
    let bytes = response.get("bytes")?.as_u64()?;
    if bytes != content.len() as u64 || content.len() > MAX_SKILL_BYTES {
        return None;
    }
    let limit_bytes = response.get("limitBytes")?.as_u64()?;
    if limit_bytes == 0
        || limit_bytes > MAX_SKILL_BYTES as u64
        || content.len() as u64 > limit_bytes
    {
        return None;
    }
    if let Some(root) = response.get("root") {
        let root = root.as_str()?;
        if root.is_empty() || root.chars().count() > MAX_ROOT_CHARS {
            return None;
        }
    }
    let digest = response.get("digest")?.as_str()?.to_owned();
    Some(SkillBody {
        id: id.to_owned(),
        content: content.to_owned(),
        digest,
        bytes: bytes as usize,
        limit_bytes: limit_bytes as usize,
    })
}

#[derive(Clone, Copy)]
pub(super) enum ReadError {
    Unsupported,
    Failed,
    Busy,
}

#[derive(Default)]
pub(super) struct Panel {
    request_id: u64,
    loading: bool,
    snapshot: Option<Catalog>,
    error: Option<ReadError>,
    selected_id: Option<String>,
    detail_request_id: u64,
    detail_loading: bool,
    detail_body: Option<SkillBody>,
    detail_error: Option<ReadError>,
}

pub(super) enum PanelAction {
    None,
    RefreshCatalog,
    ReadBody(String),
    Create,
    Edit { id: String, digest: String },
    Delete { id: String, digest: String },
}

impl Panel {
    pub(super) fn reset(&mut self) {
        *self = Self {
            request_id: self.request_id.wrapping_add(1),
            ..Self::default()
        };
    }

    pub(super) fn begin(&mut self) -> u64 {
        self.request_id = self.request_id.wrapping_add(1);
        self.loading = true;
        self.error = None;
        self.request_id
    }

    pub(super) fn finish(
        &mut self,
        generation: u64,
        current_generation: u64,
        request_id: u64,
        result: Result<Catalog, ReadError>,
    ) {
        if !self.loading
            || !accepts_event(generation, current_generation, request_id, self.request_id)
        {
            return;
        }
        self.loading = false;
        match result {
            Ok(snapshot) => {
                let still_listed = self
                    .selected_id
                    .as_deref()
                    .is_some_and(|id| snapshot.skills.iter().any(|skill| skill.id == id));
                if !still_listed {
                    self.clear_selection();
                }
                self.snapshot = Some(snapshot);
            }
            Err(error) => self.error = Some(error),
        }
    }

    fn clear_selection(&mut self) {
        self.detail_request_id = self.detail_request_id.wrapping_add(1);
        self.selected_id = None;
        self.detail_loading = false;
        self.detail_body = None;
        self.detail_error = None;
    }

    pub(super) fn select(&mut self, skill_id: String) -> u64 {
        self.clear_selection();
        self.selected_id = Some(skill_id);
        self.detail_request_id = self.detail_request_id.wrapping_add(1);
        self.detail_loading = true;
        self.detail_request_id
    }

    pub(super) fn close_detail(&mut self) {
        self.clear_selection();
    }

    pub(super) fn writable_skills(&self) -> Vec<(String, String)> {
        self.snapshot
            .as_ref()
            .map(|snapshot| {
                snapshot
                    .skills
                    .iter()
                    .filter(|skill| skill.writable)
                    .map(|skill| (skill.id.clone(), skill.digest.clone()))
                    .collect()
            })
            .unwrap_or_default()
    }

    pub(super) fn digest_of(&self, skill_id: &str) -> Option<String> {
        self.snapshot.as_ref().and_then(|snapshot| {
            snapshot
                .skills
                .iter()
                .find(|skill| skill.id == skill_id && skill.writable)
                .map(|skill| skill.digest.clone())
        })
    }

    pub(super) fn needs_catalog_load(&self) -> bool {
        self.snapshot.is_none() && !self.loading && self.error.is_none()
    }

    pub(super) fn catalog_choices(&self) -> Option<Vec<(String, String)>> {
        self.snapshot.as_ref().map(|snapshot| {
            snapshot
                .skills
                .iter()
                .map(|skill| (skill.id.clone(), skill.name.clone()))
                .collect()
        })
    }

    pub(super) fn catalog_skills(&self) -> Option<&[Skill]> {
        self.snapshot
            .as_ref()
            .map(|snapshot| snapshot.skills.as_slice())
    }

    pub(super) fn selected_id(&self) -> Option<&str> {
        self.selected_id.as_deref()
    }

    pub(super) fn finish_detail(
        &mut self,
        generation: u64,
        current_generation: u64,
        request_id: u64,
        skill_id: &str,
        result: Result<SkillBody, ReadError>,
    ) {
        if !self.detail_loading
            || self.selected_id.as_deref() != Some(skill_id)
            || !accepts_event(
                generation,
                current_generation,
                request_id,
                self.detail_request_id,
            )
        {
            return;
        }
        self.detail_loading = false;
        match result {
            Ok(body) => {
                self.detail_body = Some(body);
                self.detail_error = None;
            }
            Err(error) => {
                self.detail_body = None;
                self.detail_error = Some(error);
            }
        }
    }

    fn detail_error_message(error: ReadError) -> &'static str {
        match error {
            ReadError::Unsupported => "当前内核不支持读取技能正文",
            ReadError::Failed => "技能正文读取失败，请重试",
            ReadError::Busy => "技能正文读取繁忙，请稍后重试",
        }
    }

    pub(super) fn render(&self, ui: &mut Ui<'_>) -> PanelAction {
        let initial = self.snapshot.is_none() && self.error.is_none();
        let refresh = ui
            .button("刷新技能目录")
            .aria_label("刷新技能目录")
            .loading(initial || self.loading)
            .clicked();
        let mut read_id: Option<String> = None;
        let mut create = false;
        let mut edit: Option<(String, String)> = None;
        let mut delete: Option<(String, String)> = None;
        ui.row()
            .w_fill()
            .items_center()
            .justify_between()
            .gap(8)
            .children(|ui| {
                ui.heading("技能");
                if ui
                    .button("新建技能")
                    .aria_label("新建技能")
                    .outline()
                    .clicked()
                {
                    create = true;
                }
            });
        ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
            if let Some(error) = self.error {
                let message = match error {
                    ReadError::Unsupported => "当前内核不支持技能目录",
                    ReadError::Failed => "技能目录读取失败，请重试",
                    ReadError::Busy => "技能目录读取繁忙，请稍后重试",
                };
                if self.snapshot.is_some() {
                    ui.alert(message).danger().title("刷新失败，显示上次读取");
                } else {
                    ui.alert(message).danger();
                }
            }
            let Some(snapshot) = &self.snapshot else {
                if initial {
                    ui.text("正在读取技能目录…");
                }
                return;
            };
            if snapshot.candidates_truncated {
                ui.text("部分目录尚未检查");
            }
            if snapshot.problems > 0 || snapshot.problems_truncated {
                let prefix = if snapshot.problems_truncated {
                    "至少 "
                } else {
                    ""
                };
                ui.text(format!("{prefix}{} 个目录未能加载", snapshot.problems));
            }
            if snapshot.skills_truncated {
                ui.text(format!("仅显示前 {} 项技能", snapshot.skills.len()));
            } else if snapshot.skills.is_empty() {
                ui.text("未发现可加载的技能");
            }
            for (index, skill) in snapshot.skills.iter().enumerate() {
                if index > 0 {
                    ui.separator();
                }
                ui.column().w_fill().gap(4).children(|ui| {
                    ui.row()
                        .w_fill()
                        .items_center()
                        .justify_between()
                        .gap(8)
                        .children(|ui| {
                            ui.text(&skill.name).font_bold();
                            ui.row().gap(6).children(|ui| {
                                if skill.writable
                                    && ui
                                        .button("修改")
                                        .aria_label(format!("修改技能 {}", skill.name))
                                        .clicked()
                                {
                                    edit = Some((skill.id.clone(), skill.digest.clone()));
                                }
                                if skill.writable
                                    && ui
                                        .button("删除")
                                        .aria_label(format!("删除技能 {}", skill.name))
                                        .danger()
                                        .clicked()
                                {
                                    delete = Some((skill.id.clone(), skill.digest.clone()));
                                }
                                if ui
                                    .button("查看正文")
                                    .aria_label(format!("查看技能 {} 正文", skill.name))
                                    .clicked()
                                {
                                    read_id = Some(skill.id.clone());
                                }
                            });
                        });
                    ui.text(skill.origin).text_sm().muted();
                    if !skill.description.is_empty() {
                        ui.text(&skill.description);
                    }
                });
            }
        });
        if create {
            return PanelAction::Create;
        }
        if let Some((id, digest)) = edit {
            return PanelAction::Edit { id, digest };
        }
        if let Some((id, digest)) = delete {
            return PanelAction::Delete { id, digest };
        }
        if let Some(id) = read_id {
            return PanelAction::ReadBody(id);
        }
        if !self.loading && (initial || refresh) {
            PanelAction::RefreshCatalog
        } else {
            PanelAction::None
        }
    }

    /// 技能正文弹窗；返回 true 表示用户关闭或按 Esc 关闭。
    pub(super) fn render_detail(&mut self, ui: &mut Ui<'_>) -> DetailAction {
        let Some(skill_id) = self.selected_id.clone() else {
            return DetailAction::None;
        };
        let title = self
            .snapshot
            .as_ref()
            .and_then(|snapshot| snapshot.skills.iter().find(|skill| skill.id == skill_id))
            .map(|skill| skill.name.clone())
            .unwrap_or_else(|| "技能正文".to_owned());
        let mut action = DetailAction::None;
        let shown = ui
            .dialog("skill-body")
            .title("查看技能正文")
            .children(|ui| {
                ui.row()
                    .w_fill()
                    .items_center()
                    .justify_between()
                    .gap(12)
                    .children(|ui| {
                        ui.text(title.clone()).font_bold();
                        let close_button = ui.button("关闭").aria_label("关闭技能正文").response();
                        ui.focus_on_open(&close_button);
                        if close_button.clicked() {
                            ui.close_dialog("skill-body");
                            action = DetailAction::Close;
                        }
                    });
                if let Some(error) = self.detail_error {
                    ui.alert(Self::detail_error_message(error)).danger();
                    if ui.button("重试").aria_label("重试读取技能正文").clicked() {
                        action = DetailAction::Retry(skill_id.clone());
                    }
                } else if let Some(body) = &self.detail_body {
                    ui.scroll().w_fill().max_h(420).children(|ui| {
                        ui.text(body.content()).selectable();
                    });
                    ui.text(format!("{} / {} 字节", body.bytes, body.limit_bytes))
                        .text_sm()
                        .muted();
                } else if self.detail_loading {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在读取技能正文…");
                    });
                }
            });
        if shown.is_none() && ui.dialog_dismissed("skill-body") {
            action = DetailAction::Close;
        }
        action
    }
}

pub(super) enum DetailAction {
    None,
    Close,
    Retry(String),
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn descriptor() -> Value {
        json!({
            "id": "demo",
            "name": "Demo",
            "description": "A demo skill",
            "digest": "a".repeat(64),
            "bytes": 5,
            "source": "workspace"
        })
    }

    fn read_response() -> Value {
        let mut row = descriptor();
        row["content"] = json!("hello");
        row["limitBytes"] = json!(65536);
        row["root"] = json!("/private/root");
        row
    }

    #[test]
    fn catalog_retains_skill_id() {
        let response = json!({
            "skills": [descriptor()],
            "problems": [],
            "skillsTruncated": false,
            "problemsTruncated": false,
            "candidatesTruncated": false
        });
        let catalog = parse_catalog(&response).expect("valid catalog");
        assert_eq!(catalog.skills[0].id, "demo");
    }

    #[test]
    fn parses_body_without_leaking_content_or_root() {
        let body = parse_skill_read(&read_response(), "demo").expect("valid read");
        assert_eq!(body.content(), "hello");
        let rendered = format!("{body:?}");
        assert!(!rendered.contains("hello"));
        assert!(!rendered.contains("/private/root"));
    }

    #[test]
    fn rejects_mismatched_or_malformed_read_response() {
        let mut wrong_id = read_response();
        wrong_id["id"] = json!("other");
        assert!(parse_skill_read(&wrong_id, "demo").is_none());

        let mut mismatched_bytes = read_response();
        mismatched_bytes["bytes"] = json!(6);
        assert!(parse_skill_read(&mismatched_bytes, "demo").is_none());

        let mut over_limit = read_response();
        over_limit["limitBytes"] = json!(4);
        assert!(parse_skill_read(&over_limit, "demo").is_none());

        let mut zero_limit = read_response();
        zero_limit["limitBytes"] = json!(0);
        assert!(parse_skill_read(&zero_limit, "demo").is_none());

        let mut missing_content = read_response();
        missing_content.as_object_mut().unwrap().remove("content");
        assert!(parse_skill_read(&missing_content, "demo").is_none());

        let mut bad_root = read_response();
        bad_root["root"] = json!(1);
        assert!(parse_skill_read(&bad_root, "demo").is_none());

        let mut huge = read_response();
        let text = "x".repeat(MAX_SKILL_BYTES + 1);
        huge["content"] = json!(text);
        huge["bytes"] = json!(MAX_SKILL_BYTES + 1);
        assert!(parse_skill_read(&huge, "demo").is_none());

        let mut bad_digest = read_response();
        bad_digest["digest"] = json!("zz");
        assert!(parse_skill_read(&bad_digest, "demo").is_none());
    }

    #[test]
    fn detail_events_bind_request_generation_and_skill_id() {
        let mut panel = Panel::default();
        let request = panel.select("demo".to_owned());
        let body = parse_skill_read(&read_response(), "demo").unwrap();
        panel.finish_detail(1, 2, request, "demo", Err(ReadError::Failed));
        assert!(panel.detail_body.is_none());
        assert!(panel.detail_loading);
        panel.finish_detail(2, 2, request + 1, "demo", Err(ReadError::Failed));
        assert!(panel.detail_loading);
        panel.finish_detail(2, 2, request, "other", Err(ReadError::Failed));
        assert!(panel.detail_loading);
        panel.finish_detail(
            2,
            2,
            request,
            "demo",
            Ok(parse_skill_read(&read_response(), "demo").unwrap()),
        );
        assert!(!panel.detail_loading);
        assert_eq!(
            panel.detail_body.as_ref().unwrap().content(),
            body.content()
        );
    }

    #[test]
    fn reselect_and_close_invalidate_pending_detail() {
        let mut panel = Panel::default();
        let first = panel.select("demo".to_owned());
        let second = panel.select("demo".to_owned());
        assert_ne!(first, second);
        panel.close_detail();
        assert!(panel.selected_id().is_none());
        let body = parse_skill_read(&read_response(), "demo").unwrap();
        panel.finish_detail(1, 1, second, "demo", Ok(body));
        assert!(panel.detail_body.is_none());
    }

    #[test]
    fn catalog_refresh_drops_removed_selection() {
        let mut panel = Panel::default();
        let request = panel.begin();
        let catalog = parse_catalog(&json!({"skills":[]})).unwrap();
        panel.select("demo".to_owned());
        panel.finish(1, 1, request, Ok(catalog));
        assert!(panel.selected_id().is_none());
    }
}
