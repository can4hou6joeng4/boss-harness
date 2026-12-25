import type { ReactNode } from "react";
import "../styles/settings-primitives.css";

export interface SettingRowProps {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}

export function SettingRow({ title, description, children, className = "" }: SettingRowProps) {
  return (
    <div className={`settings-row ${className}`}>
      <div className="settings-row-copy">
        <div className="settings-row-title">{title}</div>
        {description && <p className="settings-row-description">{description}</p>}
      </div>
      <div className="settings-row-control">{children}</div>
    </div>
  );
}

export interface SettingsSwitchProps {
  checked: boolean;
  onChange: () => void;
  label: string;
  disabled?: boolean;
}

export function SettingsSwitch({ checked, onChange, label, disabled = false }: SettingsSwitchProps) {
  return <button type="button" role="switch" aria-checked={checked} aria-label={label} className="settings-switch" disabled={disabled} onClick={onChange} />;
}
