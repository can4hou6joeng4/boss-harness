import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { IconCheck, IconChevronDown, IconClose, IconSearch, IconSettings, IconSparkles } from "../components/Icons";
import { Popover } from "../components/Popover";
import type { ModelDescriptor } from "@boss-harness/protocol";
import { useModelSwitch } from "../data/modelSwitchState";
import { modelMenuHints, selectableModelOf } from "../data/modelCatalog";
import { harnessErrorText } from "../data/harnessBridge";
import type { SessionReasoningControl } from "../data/useSessionReasoning";
import { MODEL_OPTIONS } from "../data/mockData";

interface ComposerModelControlProps {
  threadId?: string;
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  preview: boolean;
  models: ModelDescriptor[];
  activeModelProvider?: string;
  activeModelId?: string;
  configuredModelLabel?: string;
  modelCallsDisabled: boolean;
  onSelectModel?: (provider: string, id: string) => void | boolean | string | Promise<void | boolean | string>;
  onOpenSettings?: () => void;
  isRunning: boolean;
  blocked: boolean;
  sessionReasoning?: SessionReasoningControl;
  focusComposer: () => void;
}

export function ComposerModelControl({
  threadId, open, onToggle, onClose, preview, models, activeModelProvider, activeModelId,
  configuredModelLabel, modelCallsDisabled, onSelectModel, onOpenSettings, isRunning, blocked,
  sessionReasoning, focusComposer,
}: ComposerModelControlProps) {
  const [modelQuery, setModelQuery] = useState("");
  const [modelActiveIndex, setModelActiveIndex] = useState(0);
  const modelInputRef = useRef<HTMLInputElement>(null);
  const modelListId = useId();
  useEffect(() => { setModelQuery(""); setModelActiveIndex(0); }, [open]);
  const modelSwitch = useModelSwitch(threadId);
  const { pending: modelPending, error: modelError } = modelSwitch;
  const availableModels = preview ? MODEL_OPTIONS : models.filter(model => model.configured && model.available);
  const currentDescriptor = availableModels.find(model => model.id === activeModelId && model.provider === activeModelProvider);
  const modelName = preview
    ? (MODEL_OPTIONS.find(model => model.id === activeModelId)?.name.replace("Adaptive Router: ", "") ?? "默认模型")
    : (currentDescriptor ? `${currentDescriptor.provider} · ${currentDescriptor.id}` : configuredModelLabel?.trim() || "配置的模型");
  const query = modelQuery.trim().toLowerCase();
  const filteredModels = availableModels.filter(model => ["name" in model ? model.name : "", model.provider, model.id].join(" ").toLowerCase().includes(query));
  const selectableModels = selectableModelOf(filteredModels, activeModelProvider, activeModelId, preview);
  const selectableModelKeys = new Set(selectableModels.map(model => `${model.provider}:${model.id}`));
  const modelDisabled = (model: { provider: string; id: string }) => !onSelectModel || modelPending || isRunning || blocked || !selectableModelKeys.has(`${model.provider}:${model.id}`);
  const selectableModelIndexes = filteredModels.flatMap((model, index) => modelDisabled(model) ? [] : [index]);
  const activeModelIndex = !selectableModelIndexes.length || modelActiveIndex < 0 ? -1 : selectableModelIndexes[Math.min(modelActiveIndex, selectableModelIndexes.length - 1)] ?? -1;
  const activeModel = activeModelIndex >= 0 ? filteredModels[activeModelIndex] : undefined;
  const configuredModelMatches = [modelName, "启动配置 当前模型"].join(" " ).toLowerCase().includes(query);
  const menuHints = modelMenuHints({ preview, modelCount: models.length, matchCount: filteredModels.length, modelCallsDisabled });

  useLayoutEffect(() => {
    if (!open || activeModelIndex < 0) return;
    document.getElementById(`${modelListId}-option-${activeModelIndex}`)?.scrollIntoView({ block: "nearest" });
  }, [open, modelListId, activeModelIndex, modelQuery]);

  const selectModel = async (provider: string, id: string) => {
    if (!onSelectModel || modelSwitch.getState().pending || isRunning || blocked) return;
    if (!preview && provider === activeModelProvider && id === activeModelId) return;
    const token = modelSwitch.begin();
    if (token === null) return;
    try {
      const changed = await onSelectModel(provider, id);
      if (typeof changed === "string") modelSwitch.settle(token, changed);
      else if (changed === false) modelSwitch.settle(token, "模型设置未确认；当前选择保持不变。");
      else { modelSwitch.settle(token, ""); onClose(); focusComposer(); }
    } catch (cause) {
      modelSwitch.settle(token, `模型设置失败：${harnessErrorText(cause)}；当前选择保持不变。`);
    }
  };
  const selectReasoning = async (effort: string | null) => {
    if (!sessionReasoning || sessionReasoning.pending) return;
    await sessionReasoning.select(effort);
  };

  return <>
    <div className="popover-anchor">
      <button className={`composer-model ${open ? "is-open" : ""}`} type="button" aria-label="选择模型" title={`当前模型：${modelName}`} aria-haspopup="menu" aria-expanded={open} aria-busy={modelPending} onClick={onToggle}><span>{modelName}</span><IconChevronDown size={11} /></button>
      <Popover open={open} onClose={onClose} align="right" above label="选择模型" className="composer-action-menu composer-model-menu composer-cpui-menu">
        <div className="composer-menu-heading">模型{preview && <span className="composer-menu-badge">预览</span>}</div>
        <div className="composer-menu-search"><IconSearch size={15} /><input ref={modelInputRef} data-menu-autofocus role="combobox" aria-label="搜索模型" aria-autocomplete="list" aria-expanded="true" aria-controls={modelListId} aria-activedescendant={activeModel ? `${modelListId}-option-${activeModelIndex}` : undefined} placeholder="搜索模型…" value={modelQuery} onChange={event => { setModelQuery(event.target.value); setModelActiveIndex(0); }} onFocus={() => setModelActiveIndex(current => current < 0 ? 0 : current)} onBlur={() => setModelActiveIndex(-1)} onKeyDown={event => {
          if (event.nativeEvent.isComposing || event.keyCode === 229) return;
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp" && event.key !== "Enter") return;
          if (event.key === "Enter" && onSelectModel && activeModel && !modelPending) { event.preventDefault(); event.stopPropagation(); void selectModel(activeModel.provider, activeModel.id); return; }
          if (event.key === "Enter") return;
          event.preventDefault(); event.stopPropagation();
          const direction = event.key === "ArrowDown" ? 1 : -1;
          const menuElement = event.currentTarget.closest(".composer-action-menu");
          const modelOptions = menuElement ? [...menuElement.querySelectorAll<HTMLButtonElement>(".composer-model-options > button:not(:disabled)")] : [];
          const directButtons = menuElement ? [...menuElement.querySelectorAll<HTMLButtonElement>(":scope > button:not(:disabled)")] : [];
          const buttons = [...modelOptions, ...directButtons];
          if (!activeModel) {
            const fallback = direction > 0 ? buttons[0] : buttons[buttons.length - 1];
            fallback?.focus({ preventScroll: true });
            return;
          }
          const slot = selectableModelIndexes.indexOf(activeModelIndex);
          const nextSlot = slot + direction;
          if (nextSlot >= 0 && nextSlot < selectableModelIndexes.length) { setModelActiveIndex(nextSlot); return; }
          const activeButton = document.getElementById(`${modelListId}-option-${activeModelIndex}`);
          const activeButtonIndex = buttons.indexOf(activeButton as HTMLButtonElement);
          const adjacent = activeButtonIndex >= 0 ? buttons[activeButtonIndex + direction] : undefined;
          if (adjacent) { adjacent.focus({ preventScroll: true }); return; }
          setModelActiveIndex(direction > 0 ? 0 : selectableModelIndexes.length - 1);
        }} />{modelQuery && <button type="button" data-menu-keep-open aria-label="清除模型搜索" onClick={() => { setModelQuery(""); setModelActiveIndex(0); modelInputRef.current?.focus(); }}><IconClose size={12} /></button>}</div>
        <div className="composer-model-options" id={modelListId}>
          {filteredModels.map((model, index) => {
            const name = "name" in model ? model.name.replace("Adaptive Router: ", "") : model.id;
            const selected = model.provider === activeModelProvider && model.id === activeModelId;
            const disabled = modelDisabled(model);
            const active = index === activeModelIndex;
            return <button type="button" role="menuitemradio" aria-checked={selected} id={`${modelListId}-option-${index}`} className={active ? "is-active" : undefined} key={`${model.provider}:${model.id}`} disabled={disabled} onPointerMove={disabled ? undefined : () => setModelActiveIndex(selectableModelIndexes.indexOf(index))} onClick={() => { void selectModel(model.provider, model.id); }}><span className="composer-model-monogram" aria-hidden="true">{model.provider.slice(0, 1)}</span><span>{name}<small>{model.provider}</small></span>{"badge" in model && model.badge && <span className="composer-menu-badge">{model.badge}</span>}{selected && <IconCheck className="menu-check" />}</button>;
          })}
          {modelPending && <div className="composer-menu-footer" role="status">正在保存模型设置…</div>}
          {modelError && <div className="composer-menu-footer" role="alert">{modelError}</div>}
          {menuHints.empty && <div className="composer-menu-empty">{menuHints.empty}</div>}
          {!preview && currentDescriptor && configuredModelMatches && !filteredModels.some(model => model.id === activeModelId && model.provider === activeModelProvider) && <div className="composer-configured-model"><span className="composer-model-monogram" aria-hidden="true"><IconSparkles size={15} /></span><span>{modelName}<small>当前会话</small></span><IconCheck className="menu-check" /></div>}
        </div>
        {menuHints.note && <div className="composer-menu-footer" role="note">{menuHints.note}</div>}
        {!preview && sessionReasoning && <>
          <div className="menu-divider" /><div className="composer-menu-heading">会话推理强度</div>
          {sessionReasoning.data && <>
            <button type="button" role="menuitemradio" data-menu-keep-open aria-checked={sessionReasoning.data.effort === null} disabled={sessionReasoning.pending} onClick={() => { void selectReasoning(null); }}><IconSparkles /><span>继承配置<small>{sessionReasoning.data.configuredEffort ?? "供应商默认"}</small></span>{sessionReasoning.data.effort === null && <IconCheck className="menu-check" />}</button>
            {sessionReasoning.data.availableEfforts.map(effort => <button type="button" role="menuitemradio" data-menu-keep-open aria-checked={sessionReasoning.data?.effort === effort} key={effort} disabled={sessionReasoning.pending} onClick={() => { void selectReasoning(effort); }}><span>{effort}</span>{sessionReasoning.data?.effort === effort && <IconCheck className="menu-check" />}</button>)}
            {!sessionReasoning.data.supported && <div className="composer-menu-footer" role="alert">保存的 {sessionReasoning.data.effort} 不在当前模型支持列表中；请重新选择。</div>}
            <div className="composer-menu-footer">{sessionReasoning.data.availableEfforts.length ? "保存到当前会话；下次请求准备时生效。" : "当前模型未声明可选推理档位。"}</div>
          </>}
          {sessionReasoning.error && <div className="composer-menu-footer" role="alert">{sessionReasoning.error}</div>}
          {(!sessionReasoning.data || sessionReasoning.error) && <button type="button" disabled={sessionReasoning.pending} onClick={() => { void sessionReasoning.refresh(); }}><span>重新加载推理设置</span></button>}
        </>}
        <div className="menu-divider" /><button type="button" disabled={!onOpenSettings} onClick={() => { onClose(); onOpenSettings?.(); }}><IconSettings /><span>模型与连接设置</span></button>
      </Popover>
    </div>
  </>;
}
