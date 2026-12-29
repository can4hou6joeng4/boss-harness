import { IconSparkles } from "./Icons";

export interface ConversationEmptyStateProps {
  loading: boolean;
}

export function ConversationEmptyState({ loading }: ConversationEmptyStateProps) {
  if (loading) {
    return <div className="conversation-empty conversation-loading thread-empty-surface"><IconSparkles size={25} /><p>正在加载会话历史</p><span>读取完成前不会把会话显示为空。</span></div>;
  }
  return <div className="conversation-empty thread-empty-surface"><IconSparkles size={25} /><p>开始这个聊天</p><span>在下方输入你的招聘任务。</span></div>;
}
