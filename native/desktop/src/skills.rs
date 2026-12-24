use std::collections::HashSet;

use cpui::Ui;
use serde_json::Value;

use crate::{accepts_event, valid_display_char, valid_display_text};

const MAX_ENTRIES: usize = 100;
const MAX_CATALOG_BYTES: usize = 1024 * 1024;

struct Skill {
    name: String,
    description: String,
    origin: &'static str,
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
        skills.push(Skill {
            name: display_text(row, "name", 200, flag(row, "nameTruncated")?)?,
            description: display_text(row, "description", 500, flag(row, "descriptionTruncated")?)?,
            origin: origin(row)?,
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
            Ok(snapshot) => self.snapshot = Some(snapshot),
            Err(error) => self.error = Some(error),
        }
    }

    pub(super) fn render(&self, ui: &mut Ui<'_>) -> bool {
        let initial = self.snapshot.is_none() && self.error.is_none();
        let refresh = ui
            .button("刷新技能目录")
            .aria_label("刷新技能目录")
            .loading(initial || self.loading)
            .clicked();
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
                    ui.text(&skill.name).font_bold();
                    ui.text(skill.origin).text_sm().muted();
                    if !skill.description.is_empty() {
                        ui.text(&skill.description);
                    }
                });
            }
        });
        !self.loading && (initial || refresh)
    }
}
