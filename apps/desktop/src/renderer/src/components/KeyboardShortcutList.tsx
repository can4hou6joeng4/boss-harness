import { shortcutKeyLabel } from "../data/shortcutLabels";
import type { CommandPlatform } from "../data/shortcuts";

export type KeyboardShortcutGroup = {
  title: string;
  shortcuts: readonly (readonly [keys: string, description: string])[];
};

export interface KeyboardShortcutListProps {
  groups: readonly KeyboardShortcutGroup[];
  platform: CommandPlatform;
}

export function KeyboardShortcutList({ groups, platform }: KeyboardShortcutListProps) {
  return <div className="shortcuts-content">{groups.map(group => <section key={group.title}><h3>{group.title}</h3>{group.shortcuts.map(([keys, description]) => <div className="shortcut-row" key={keys}><span>{description}</span><kbd>{shortcutKeyLabel(keys, platform)}</kbd></div>)}</section>)}</div>;
}
