/**
 * 应用内模型配置的持久化。
 *
 * - 凭据经调用方注入的加密接口（Electron safeStorage）处理后以 base64 写入，
 *   非敏感字段明文保存；文件权限 0600，经唯一排他临时文件原子替换。
 * - 写盘成功后才更新内存，保存失败不改变当前运行配置。
 * - 读取时解密失败不当作「未设置」：视图标记 unreadable，保存时保留原密文，
 *   等待用户重新输入，而不是静默丢弃凭据。
 * - 磁盘上的旧端点若带 userinfo / query / fragment，按无效配置拒绝使用并在视图
 *   标记 malformed，不把原值回传或注入子进程；保存后以严格规范化结果覆盖。
 * - 只有确认文件不存在才按「未保存」处理；其它读取失败下次访问重试，期间保存
 *   返回 read-failed，避免用空配置覆盖磁盘上尚未读到的已有凭据；视图标记
 *   loadState=unreadable，不伪装成从未保存过。
 * - 仅严格合法的未来整数版本标记 loadState=future-version：不迁移、不读取内容，
 *   普通保存同样拒绝覆盖；只有显式重置（渲染层二次确认后经独立入口）才重写默认 v1。
 */

import {
  closeSync,
  fsyncSync,
  openSync,
  readFileSync,
  renameSync,
  unlinkSync,
  writeFileSync,
  writeSync,
} from "node:fs";
import type { ModelSettingsInput, ModelSettingsSaveResult, ModelSettingsView } from "@boss-harness/protocol";
import {
  keyPlan, MODEL_SETTINGS_VERSION, normalizeBaseUrl, parseStoredSettingsDetailed, plainFromStored,
  serializeStoredSettings, settingsView,
  type ModelSettingsLoadState, type ModelSettingsPlain, type ModelSettingsStored, type StoredSettingsParse,
} from "./modelSettings";

/** 由主进程接线的加密能力；Node 测试可注入假实现。 */
export interface ModelSettingsCrypto {
  available(): boolean;
  /** 返回 base64 密文。 */
  encrypt(value: string): string;
  /** 输入 base64 密文；失败时抛出。 */
  decrypt(value: string): string;
}

type KeyState = "none" | "stored" | "unreadable";

/** 显式重置写入的默认 v1 配置：不含任何旧凭据与旧字段，端点与模型留空。 */
export function defaultModelSettingsStored(): ModelSettingsStored {
  return {
    version: MODEL_SETTINGS_VERSION,
    provider: "inherit",
    openai: { baseUrl: "", model: "", apiKeyEncrypted: "" },
    anthropic: { baseUrl: "", model: "", apiKeyEncrypted: "" },
    effort: "",
  };
}

/** 进程内计数器；同一毫秒内连续保存也能得到不同临时路径。 */
let tempSequence = 0;

/**
 * 固定 `${file}.tmp` 会被同目录预植的链接或文件命中，多实例也会互相覆盖；
 * 临时名带上进程号、时间戳与计数器，保证唯一。
 */
export function modelSettingsTempPath(file: string): string {
  tempSequence = (tempSequence + 1) % 1_000_000;
  return `${file}.${process.pid}.${Date.now().toString(36)}.${tempSequence.toString(36)}.tmp`;
}

export class ModelSettingsStore {
  readonly #file: string;
  readonly #crypto: ModelSettingsCrypto;
  #stored: ModelSettingsStored | null = null;
  #plain: ModelSettingsPlain | null = null;
  #keyState: KeyState = "none";
  #loadState: ModelSettingsLoadState = "missing";
  //: 配置整体无效时仍保留磁盘上的密文字段：只修复一条线路的保存不得抹掉另一条线路的凭据。
  #preservedEncrypted: { openai: string; anthropic: string } | null = null;
  #loaded = false;
  // 文件存在但这次没读到（loadState=unreadable）：不能当成「未保存」，否则保存会用
  // 空密文覆盖已有凭据。

  constructor(file: string, crypto: ModelSettingsCrypto) {
    this.#file = file;
    this.#crypto = crypto;
  }

  /** 脱敏视图；首次调用时读取磁盘。 */
  view(): ModelSettingsView {
    this.#ensureLoaded();
    return settingsView(this.#plain, this.#stored !== null, this.#crypto.available(), this.#keyState, this.#loadState);
  }

  /** 当前生效的明文配置；只供主进程映射子进程环境，不进入视图或 IPC 回执。 */
  plain(): ModelSettingsPlain | null {
    this.#ensureLoaded();
    return this.#plain;
  }

  save(input: ModelSettingsInput): ModelSettingsSaveResult {
    this.#ensureLoaded();
    // 读失败时磁盘上的真实状态未知：继续保存会用空密文覆盖已有凭据。
    if (this.#loadState === "unreadable") {
      return { ok: false, code: "read-failed", message: "模型配置读取失败，未保存更改；请稍后重试。" };
    }
    // 配置整体无效（含历史不安全端点）时仍允许修复保存：密文从磁盘原文提取保留，
    // 端点与线路以本次提交的校验结果为准；保存前重读一次磁盘核对密文未被换走。
    // 读不到或内容已变化时拒绝保存，不用内存里的旧结论覆盖。
    if (this.#loadState === "malformed") {
      const preserved = this.#diskPreservedEncrypted();
      if (preserved === null) {
        return { ok: false, code: "read-failed", message: "模型配置无法解析，未保存更改；请重新输入或重置模型配置。" };
      }
      this.#preservedEncrypted = preserved;
    }
    // 未来版本时磁盘内容不可安全复用：普通保存一律拒绝，不自动重读、不覆盖；
    // 只有显式重置能重写未来版本文件。
    if (this.#loadState === "future-version") {
      return { ok: false, code: "read-failed", message: "模型配置由更高版本的应用写入，未保存更改；请升级应用或重置模型配置。" };
    }
    const encrypted: Record<"openai" | "anthropic", string> = {
      openai: this.#stored?.openai.apiKeyEncrypted ?? this.#preservedEncrypted?.openai ?? "",
      anthropic: this.#stored?.anthropic.apiKeyEncrypted ?? this.#preservedEncrypted?.anthropic ?? "",
    };
    const openai = normalizeBaseUrl(input.openai.baseUrl);
    const anthropic = normalizeBaseUrl(input.anthropic.baseUrl);
    if (!openai.ok || !anthropic.ok) {
      return { ok: false, code: "invalid-input", message: "模型端点不符合安全要求，未保存任何更改。" };
    }
    for (const action of keyPlan(input)) {
      if (action.action === "keep") continue;
      if (action.action === "clear") { encrypted[action.route] = ""; continue; }
      if (!this.#crypto.available()) {
        return { ok: false, code: "encryption-unavailable", message: "系统凭据加密不可用，无法保存凭据；可只保存端点与模型。" };
      }
      try {
        encrypted[action.route] = this.#crypto.encrypt(action.value);
      } catch {
        return { ok: false, code: "encryption-unavailable", message: "凭据加密失败，未保存任何更改。" };
      }
    }
    const stored: ModelSettingsStored = {
      version: 1,
      provider: input.provider,
      openai: { baseUrl: openai.value, model: input.openai.model, apiKeyEncrypted: encrypted.openai },
      anthropic: { baseUrl: anthropic.value, model: input.anthropic.model, apiKeyEncrypted: encrypted.anthropic },
      effort: input.effort,
    };
    try {
      this.#write(stored);
    } catch {
      return { ok: false, code: "write-failed", message: "模型配置写入失败，当前运行配置未改变。" };
    }
    // 磁盘已更新：内存、视图与 keyState 都按新密文重新得出，保持同一来源。
    // 保留的旧凭据可能在此刻之后才可解，重新解密才能让 plain() 与视图一致。
    const keys = {
      openai: this.#decrypt(stored.openai.apiKeyEncrypted),
      anthropic: this.#decrypt(stored.anthropic.apiKeyEncrypted),
    };
    this.#stored = stored;
    this.#plain = plainFromStored(stored, keys);
    this.#keyState = this.#keyStateOf(stored);
    this.#loadState = "valid";
    this.#preservedEncrypted = null;
    return { ok: true, view: this.view() };
  }

  /**
   * 显式重置：只写不含旧凭据的默认 v1 配置，保持 0600 与原子写。
   * 重置前重读磁盘核对：本次会话里读到无效或未来版本、但文件已被外部修复为
   * 合法当前版本时，拒绝覆盖已修复文件；仍无效或仍是未来版本才允许重置。
   */
  reset(): ModelSettingsSaveResult {
    this.#ensureLoaded();
    if (this.#loadState === "unreadable") {
      return { ok: false, code: "read-failed", message: "模型配置读取失败，未重置；请稍后重试。" };
    }
    if (this.#loadState === "valid" || this.#loadState === "missing") {
      // 重置只针对无效或未来版本配置；已有有效配置时不需要也不允许静默重写。
      return { ok: false, code: "invalid-input", message: "当前模型配置有效，无需重置。" };
    }
    // 磁盘上的解析结论仍停留在本次会话读到无效 / 未来版本时，才允许重置；
    // 已被外部修复（含改成合法当前版本、或换成另一种未来版本）时拒绝覆盖。
    if (!this.#diskParseStillStale()) {
      return { ok: false, code: "invalid-input", message: "磁盘上的模型配置已被修改，未重置；请重新读取后再试。" };
    }
    return this.#writeDefault();
  }

  #ensureLoaded(): void {
    if (this.#loaded) return;
    let text: string;
    try { text = readFileSync(this.#file, "utf8"); }
    catch (error) {
      // 只有确认文件不存在才按「未保存」处理；权限不足、路径是目录或 I/O 失败
      // 时磁盘状态未知，标记 unreadable，下次访问重试，期间拒绝保存与重置。
      if ((error as { code?: unknown }).code !== "ENOENT") {
        this.#loadState = "unreadable";
        return;
      }
      this.#loaded = true;
      this.#loadState = "missing";
      return;
    }
    this.#loaded = true;
    this.#applyParse(text, parseStoredSettingsDetailed(text));
  }

  /** 按解析结论落位内存与视图；外部修复后重读与首次读取共用同一落位规则。 */
  #applyParse(text: string, parsed: StoredSettingsParse): void {
    if (parsed.kind === "future-version") {
      // 未来版本配置不读取、不迁移、不进入内存或子进程环境；只报告状态，
      // 由用户升级应用或显式重置。
      this.#stored = null;
      this.#plain = null;
      this.#keyState = "none";
      this.#loadState = "future-version";
      this.#preservedEncrypted = null;
      return;
    }
    if (parsed.kind === "invalid") {
      // 文件存在但无法按当前策略解析；不让旧配置中的值进入视图或子进程环境，
      // 同时提示用户重新输入，而不是伪装成从未保存过。
      this.#stored = null;
      this.#plain = null;
      this.#keyState = "none";
      this.#loadState = "malformed";
      this.#preservedEncrypted = this.#extractPreservedEncrypted(text);
      return;
    }
    const stored = parsed.settings;
    this.#stored = stored;
    const keys = {
      openai: this.#decrypt(stored.openai.apiKeyEncrypted),
      anthropic: this.#decrypt(stored.anthropic.apiKeyEncrypted),
    };
    this.#plain = plainFromStored(stored, keys);
    this.#keyState = this.#keyStateOf(stored);
    this.#loadState = "valid";
    this.#preservedEncrypted = null;
  }

  /**
   * 磁盘核对：`#diskPreservedEncrypted()` 为畸形状态的修复保存重读磁盘原文并
   * 提取可保留的密文（读不到返回 null，拒绝保存）；`#diskParseStillStale()`
   * 判断内容是否仍停留在本次会话读到的同一无效 / 未来版本结论（重置放行条件）。
   * 内容发生变化（换成另一未来版本、改坏又改回）或磁盘读不到时都按「已变化」
   * 处理。unreadable / missing 已在各自入口拒绝，不会进入这两个判定。
   */
  #diskPreservedEncrypted(): { openai: string; anthropic: string } | null {
    let text: string;
    try { text = readFileSync(this.#file, "utf8"); }
    catch { return null; }
    return this.#extractPreservedEncrypted(text);
  }

  #diskParseStillStale(): boolean {
    let text: string;
    try { text = readFileSync(this.#file, "utf8"); }
    catch { return false; }
    const parsed = parseStoredSettingsDetailed(text);
    if (parsed.kind === "future-version") return this.#loadState === "future-version";
    if (parsed.kind === "invalid") return this.#loadState === "malformed";
    return false;
  }

  /** 写入默认 v1 配置并复位内存状态；与 save() 共用同一原子写盘路径。 */
  #writeDefault(): ModelSettingsSaveResult {
    const stored = defaultModelSettingsStored();
    try {
      this.#write(stored);
    } catch {
      return { ok: false, code: "write-failed", message: "模型配置写入失败，当前运行配置未改变。" };
    }
    this.#stored = stored;
    this.#plain = plainFromStored(stored, { openai: "", anthropic: "" });
    this.#keyState = "none";
    this.#loadState = "valid";
    this.#preservedEncrypted = null;
    return { ok: true, view: this.view() };
  }

  #extractPreservedEncrypted(text: string): { openai: string; anthropic: string } | null {
    try {
      const value = JSON.parse(text) as Record<string, unknown>;
      const routeField = (route: unknown): string => {
        if (typeof route !== "object" || route === null) return "";
        const encrypted = (route as Record<string, unknown>).apiKeyEncrypted;
        return typeof encrypted === "string" ? encrypted : "";
      };
      return { openai: routeField(value?.openai), anthropic: routeField(value?.anthropic) };
    } catch {
      return null;
    }
  }

  #decrypt(value: string): string | null {
    if (value === "") return "";
    if (!this.#crypto.available()) return null;
    try { return this.#crypto.decrypt(value); } catch { return null; }
  }

  #keyStateOf(stored: ModelSettingsStored): KeyState {
    const values = [stored.openai.apiKeyEncrypted, stored.anthropic.apiKeyEncrypted].filter(value => value !== "");
    if (values.length === 0) return "none";
    return values.every(value => this.#decrypt(value) !== null) ? "stored" : "unreadable";
  }

  #write(stored: ModelSettingsStored): void {
    const temporary = modelSettingsTempPath(this.#file);
    try {
      // 先写临时文件再 fsync，最后 rename：断电 / 内核崩溃时 rename 元数据可能
      // 先落盘而数据页仍在缓存，凭据文件会损坏成空或半截。sync 保证 rename 前内容
      // 已刷盘（与 sessionExportWrite.ts 的既定做法一致）。
      const handle = openSync(temporary, "wx", 0o600);
      try {
        writeSync(handle, serializeStoredSettings(stored), 0, "utf8");
        fsyncSync(handle);
      } finally {
        closeSync(handle);
      }
    } catch (error) {
      // `wx` 遇已有路径（含预植符号链接）直接 EEXIST；只有本次尝试创建的文件才清理。
      if ((error as NodeJS.ErrnoException)?.code !== "EEXIST") {
        try { unlinkSync(temporary); } catch { /* 临时文件可能尚未创建；清理失败不掩盖写入错误。 */ }
      }
      throw error;
    }
    try {
      renameSync(temporary, this.#file);
    } catch (error) {
      try { unlinkSync(temporary); } catch { /* 临时文件可能已随改名消失；清理失败不掩盖写入错误。 */ }
      throw error;
    }
  }
}
