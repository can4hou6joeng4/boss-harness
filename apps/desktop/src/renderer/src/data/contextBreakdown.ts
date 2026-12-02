/**
 * 把 `context/read.breakdown` 拆成可展示的构成项。
 *
 * 应用历史用量校准后，内核只上报「历史用量基线 + 新增消息」：基线来自 provider
 * 实际上报的输入 token，已包含系统提示、工具定义与历史消息，不能再拆分；此时
 * 若按未校准的分段展示，会把系统提示误报为 0。字段缺失、类型非法、负数或总和
 * 为 0 时返回 null，由调用方按旧内核处理，不展示部分数据。
 */
export interface ContextBreakdownPart {
  key: string;
  label: string;
  tokens: number;
  /** 占合计的百分比，各项四舍五入后恰好为 100。 */
  share: number;
}

export interface ContextBreakdown {
  calibrated: boolean;
  parts: ContextBreakdownPart[];
  total: number;
}

const count = (value: unknown): number | undefined =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : undefined;

export function contextBreakdown(value: unknown): ContextBreakdown | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const fields = value as Record<string, unknown>;
  const messages = count(fields.messages);
  const baseline = count(fields.usageBaseline);
  let units: { key: string; label: string; tokens: number }[];
  if (baseline !== undefined) {
    if (messages === undefined) return null;
    units = [
      { key: "usageBaseline", label: "历史用量基线", tokens: baseline },
      { key: "messages", label: "新增消息", tokens: messages },
    ];
  } else {
    const system = count(fields.system), tools = count(fields.tools), options = count(fields.options);
    if (system === undefined || messages === undefined || tools === undefined || options === undefined) return null;
    units = [
      { key: "system", label: "系统提示", tokens: system },
      { key: "messages", label: "消息历史", tokens: messages },
      { key: "tools", label: "工具定义", tokens: tools },
      { key: "options", label: "选项", tokens: options },
    ];
  }
  const total = units.reduce((sum, part) => sum + part.tokens, 0);
  if (total <= 0) return null;
  // 逐项取整后用最大余数补齐到 100：三个 1/3 不会显示成 33%、33%、33%，
  // 屏幕阅读器读到的各项占比与合计一致。
  const shares = units.map(part => {
    const exact = part.tokens / total * 100;
    const share = Math.floor(exact);
    return { share, remainder: exact - share };
  });
  let leftover = 100 - shares.reduce((sum, item) => sum + item.share, 0);
  const order = shares.map((item, index) => ({ index, remainder: item.remainder }))
    .sort((left, right) => right.remainder - left.remainder || left.index - right.index);
  for (const item of order) {
    if (leftover <= 0) break;
    const current = shares[item.index];
    if (!current) break;
    current.share += 1;
    leftover -= 1;
  }
  const parts: ContextBreakdownPart[] = units.map((part, index) => ({
    ...part, share: shares[index]?.share ?? 0,
  }));
  return { calibrated: baseline !== undefined, parts, total };
}
