export interface HomeKeyboardHintProps {
  lineBreakShortcut: string;
}

export function HomeKeyboardHint({ lineBreakShortcut }: HomeKeyboardHintProps) {
  return <div className="home-keyboard-hint"><span><kbd>/</kbd> 快捷指令</span><span><kbd>{lineBreakShortcut}</kbd> 换行</span></div>;
}
