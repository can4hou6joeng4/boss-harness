use crate::skills::Skill;

pub(super) const MAX_TURN_SKILLS: usize = 10;
pub(super) const MAX_SKILL_ID_CHARS: usize = 200;

/// 已选技能只有在目录已就绪且每一项仍在当前目录中时才可提交。
pub(super) fn skill_ids_valid(selected: &[String], available: Option<&[Skill]>) -> bool {
    let Some(available) = available else {
        return false;
    };
    selected.len() <= MAX_TURN_SKILLS
        && selected.iter().all(|id| {
            !id.is_empty()
                && id.chars().count() <= MAX_SKILL_ID_CHARS
                && available.iter().any(|skill| skill.id() == id)
        })
}

pub(super) fn toggle_skill(selected: &mut Vec<String>, id: &str) {
    if let Some(index) = selected.iter().position(|existing| existing == id) {
        selected.remove(index);
    } else if selected.len() < MAX_TURN_SKILLS {
        selected.push(id.to_owned());
    }
}

/// 目录刷新后移除已不存在的技能；返回是否发生变化。
pub(super) fn prune_missing(selected: &mut Vec<String>, available: &[Skill]) -> bool {
    let before = selected.len();
    selected.retain(|id| available.iter().any(|skill| skill.id() == id));
    selected.len() != before
}

/// 发送成功后只移除本次提交的技能，保留回执期间新选的技能。
pub(super) fn retain_unsubmitted(selected: &mut Vec<String>, submitted: &[String]) {
    selected.retain(|id| !submitted.iter().any(|sent| sent == id));
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn skill(id: &str) -> Skill {
        Skill::for_test(id)
    }

    #[test]
    fn rejects_unready_or_missing_skills() {
        let catalog = vec![skill("a"), skill("b")];
        assert!(skill_ids_valid(&[], Some(&catalog)));
        assert!(skill_ids_valid(&["a".to_owned()], Some(&catalog)));
        assert!(!skill_ids_valid(&["missing".to_owned()], Some(&catalog)));
        assert!(!skill_ids_valid(&["a".to_owned()], None));
    }

    #[test]
    fn caps_selection_at_ten() {
        let mut selected = Vec::new();
        for index in 0..12 {
            toggle_skill(&mut selected, &format!("s{index}"));
        }
        assert_eq!(selected.len(), MAX_TURN_SKILLS);
        toggle_skill(&mut selected, "s0");
        assert_eq!(selected.len(), MAX_TURN_SKILLS - 1);
        assert!(!selected.iter().any(|id| id == "s0"));
    }

    #[test]
    fn prunes_removed_and_retains_unsubmitted() {
        let catalog = vec![skill("a"), skill("b")];
        let mut selected = vec!["a".to_owned(), "gone".to_owned()];
        assert!(prune_missing(&mut selected, &catalog));
        assert_eq!(selected, vec!["a".to_owned()]);
        assert!(!prune_missing(&mut selected, &catalog));

        let mut selected = vec!["a".to_owned(), "b".to_owned()];
        retain_unsubmitted(&mut selected, &["a".to_owned()]);
        assert_eq!(selected, vec!["b".to_owned()]);
    }

    #[test]
    fn oversized_or_empty_ids_are_not_valid() {
        let long = "x".repeat(MAX_SKILL_ID_CHARS + 1);
        let catalog = vec![skill(""), skill(&long)];
        assert!(!skill_ids_valid(&[String::new()], Some(&catalog)));
        assert!(!skill_ids_valid(&[long], Some(&catalog)));
        let _ = json!(null);
    }
}
