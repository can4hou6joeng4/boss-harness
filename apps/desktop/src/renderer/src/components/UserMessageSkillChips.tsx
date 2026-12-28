export interface UserMessageSkillChip {
  id: string;
  name: string;
}

export interface UserMessageSkillChipsProps {
  chips: readonly UserMessageSkillChip[];
  onInspectSkill?: (skillId: string) => void;
}

export function UserMessageSkillChips({ chips, onInspectSkill }: UserMessageSkillChipsProps) {
  if (!chips.length) return null;
  const names = chips.map(chip => chip.name);
  return <div className="user-skill-chips" role="group" aria-label={`本回合技能：${names.join("、")}`}>
    <span className="user-skill-chips-label">本回合技能</span>
    {chips.map(chip => onInspectSkill
      ? <button type="button" className="user-skill-chip" key={chip.id} title={`查看技能：${chip.id}`} onClick={() => onInspectSkill(chip.id)}>{chip.name}</button>
      : <span className="user-skill-chip" key={chip.id} title={chip.id}>{chip.name}</span>)}
  </div>;
}
