/**
 * 应用内模型配置的持久化。
 *
 * - 凭据经调用方注入的加密接口（Electron safeStorage）处理后以 base64 写入，
 *   非敏感字段明文保存；文件权限 0600，经唯一排他临时文件原子替换。
 * - 写盘成功后才更新内存，保存失败不改变当前运行配置。
 * - 读取时解密失败不当作「未设置」：视图标记 unreadable，保存时保留原密文，
 *   等待用户重新输入，而不是静默丢弃凭据。
 * - 磁盘上的旧端点若带 userinfo / query / fragment，按无效配置拒绝使用并在视图
 *   标记 invalid，不把原值回传或注入子进程；保存后以严格规范化结果覆盖。
 * - 只有确认文件不存在才按「未保存」处理；其它读取失败下次访问重试，期间保存
 *   返回 read-failed，避免用空配置覆盖磁盘上尚未读到的已有凭据。
 */

import { readFileSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import type { ModelSettingsInput, ModelSettingsSaveResult, ModelSettingsView } from "@boss-harness/protocol";
import {
  keyPlan, normalizeBaseUrl, parseStoredSettingsDetailed, plainFromStored, serializeStoredSettings,
  settingsView,
  type ModelSettingsPlain, type ModelSettingsStored,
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
  #configState: "none" | "loaded" | "invalid" = "none";
  //: 配置整体无效时仍保留磁盘上的密文字段：只修复一条线路的保存不得抹掉另一条线路的凭据。
  #preservedEncrypted: { openai: string; anthropic: string } | null = null;
  #loaded = false;
  // 文件存在但这次没读到：不能当成「未保存」，否则保存会用空密文覆盖已有凭据。
  #readFailed = false;

  constructor(file: string, crypto: ModelSettingsCrypto) {
    this.#file = file;
    this.#crypto = crypto;
  }

  /** 脱敏视图；首次调用时读取磁盘。 */
  view(): ModelSettingsView {
    this.#ensureLoaded();
    return settingsView(this.#plain, this.#stored !== null, this.#crypto.available(), this.#keyState, this.#configState);
  }

  /** 当前生效的明文配置；只供主进程映射子进程环境，不进入视图或 IPC 回执。 */
  plain(): ModelSettingsPlain | null {
    this.#ensureLoaded();
    return this.#plain;
  }

  save(input: ModelSettingsInput): ModelSettingsSaveResult {
    this.#ensureLoaded();
    // 读失败时磁盘上的真实状态未知：继续保存会用空密文覆盖已有凭据。
    if (this.#readFailed) {
      return { ok: false, code: "read-failed", message: "模型配置读取失败，未保存更改；请稍后重试。" };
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
    this.#configState = "loaded";
    this.#preservedEncrypted = null;
    return { ok: true, view: this.view() };
  }

  #ensureLoaded(): void {
    if (this.#loaded) return;
    let text: string;
    try { text = readFileSync(this.#file, "utf8"); }
    catch (error) {
      // 只有确认文件不存在才按「未保存」处理；权限不足、路径是目录或 I/O 失败
      // 时磁盘状态未知，保留未加载标记，下次访问重试，期间拒绝保存。
      if ((error as { code?: unknown }).code !== "ENOENT") {
        this.#readFailed = true;
        return;
      }
      this.#loaded = true;
      this.#readFailed = false;
      return;
    }
    this.#loaded = true;
    this.#readFailed = false;
    const parsed = parseStoredSettingsDetailed(text);
    if (parsed.kind === "invalid") {
      // 文件存在但无法按当前策略解析；不让旧配置中的值进入视图或子进程环境，
      // 同时提示用户重新输入，而不是伪装成从未保存过。
      this.#stored = null;
      this.#plain = null;
      this.#keyState = "none";
      this.#configState = "invalid";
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
    this.#configState = "loaded";
    this.#preservedEncrypted = null;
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
      writeFileSync(temporary, serializeStoredSettings(stored), { encoding: "utf8", mode: 0o600, flag: "wx" });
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
