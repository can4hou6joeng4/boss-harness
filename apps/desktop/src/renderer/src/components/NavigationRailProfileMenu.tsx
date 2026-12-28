import { IconSettings, IconHelp, IconSun, IconMoon, IconChevronRight, IconCheck, IconSliders } from "./Icons";
import { currentShortcutLabel } from "../data/shortcutLabels";
import type { SettingsSection } from "./SettingsDialog";

export interface NavigationRailProfileMenuProps {
  profileView: "main" | "appearance" | "help";
  isDark: boolean;
  harnessUp: boolean;
  onProfileViewChange: (view: "main" | "appearance" | "help") => void;
  onOpenSettings: (section?: SettingsSection) => void;
  onOpenShortcuts: () => void;
  onToggleTheme: () => void;
  onOpenCustomize: () => void;
  onClose: () => void;
  onOpenHelp: () => void;
}

export function NavigationRailProfileMenu({
  profileView,
  isDark,
  harnessUp,
  onProfileViewChange,
  onOpenSettings,
  onOpenShortcuts,
  onToggleTheme,
  onOpenCustomize,
  onClose,
  onOpenHelp,
}: NavigationRailProfileMenuProps) {
  const profileViewAriaState = profileView as string;
  const openSettings = (section?: SettingsSection) => onOpenSettings(section);
  return profileView === "main" ? <>
    <div className="profile-menu-identity"><span className="profile-avatar" aria-hidden="true">BO</span><span><strong>本地工作区</strong><small>{harnessUp ? "已连接招聘 Harness" : "BOSS Harness"}</small></span></div>
    <div className="menu-divider" />
    <button onClick={() => openSettings()}><IconSettings />设置<span className="menu-shortcut">{currentShortcutLabel("⌘,")}</span></button>
    <button onClick={() => { onClose(); onOpenShortcuts(); }}><span className="menu-text-icon" aria-hidden="true">⌘</span>键盘快捷键<span className="menu-shortcut">{currentShortcutLabel("⌘/")}</span></button>
    <button data-menu-keep-open aria-haspopup="menu" aria-expanded={profileViewAriaState === "appearance"} onClick={() => onProfileViewChange("appearance")}><IconSun />外观<IconChevronRight className="menu-check" /></button>
    <button onClick={onOpenCustomize}><IconSliders />自定导航栏</button>
    <div className="menu-divider" />
    <button data-menu-keep-open aria-haspopup="menu" aria-expanded={profileViewAriaState === "help"} onClick={() => onProfileViewChange("help")}><IconHelp />帮助<IconChevronRight className="menu-check" /></button>
    <button onClick={() => openSettings("about")}><span className="menu-text-icon" aria-hidden="true">ⓘ</span>关于 BOSS Harness</button>
  </> : profileView === "appearance" ? <>
    <button className="menu-back" data-menu-keep-open onClick={() => onProfileViewChange("main")}><IconChevronRight className="rotate-back" />外观</button><div className="menu-divider" />
    <button role="menuitemradio" aria-checked={!isDark} onClick={() => { if (isDark) onToggleTheme(); onClose(); }}><IconSun />浅色{!isDark && <IconCheck className="menu-check" />}</button>
    <button role="menuitemradio" aria-checked={isDark} onClick={() => { if (!isDark) onToggleTheme(); onClose(); }}><IconMoon />深色{isDark && <IconCheck className="menu-check" />}</button>
    <div className="menu-divider" /><button onClick={() => openSettings("appearance")}><IconSliders />外观设置</button>
  </> : <>
    <button className="menu-back" data-menu-keep-open onClick={() => onProfileViewChange("main")}><IconChevronRight className="rotate-back" />帮助</button><div className="menu-divider" />
    <button onClick={() => { onClose(); onOpenHelp(); }}><IconHelp />使用说明</button>
    <button onClick={() => { onClose(); onOpenShortcuts(); }}><span className="menu-text-icon" aria-hidden="true">⌘</span>键盘快捷键</button>
    <button onClick={() => openSettings("connections")}><IconSettings />检查模型与连接</button>
  </>;
}
