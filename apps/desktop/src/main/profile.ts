import {
  accessSync,
  constants,
  existsSync,
  mkdirSync,
  readdirSync,
  realpathSync,
  renameSync,
  rmdirSync,
  statSync,
} from "node:fs";
import { isAbsolute } from "node:path";

export const USER_DATA_DIR_ENV = "BOSS_HARNESS_USER_DATA_DIR";

export type UserDataProfile =
  | { kind: "default" }
  | { kind: "isolated"; userData: string; sessionData: string }
  | {
    kind: "error";
    code: "native-directory-conflict" | "invalid-path" | "missing" | "not-directory" | "inaccessible";
    message: string;
  };

const NATIVE_DIRECTORY_FLAGS = ["--user-data-dir", "--session-data"];

function nativeDirectoryFlag(argv: readonly string[]): string | null {
  return argv.find(argument =>
    NATIVE_DIRECTORY_FLAGS.some(flag => argument === flag || argument.startsWith(`${flag}=`))) ?? null;
}

/**
 * 显式选择桌面配置目录：在 Electron 读取任何默认路径前校验并返回隔离目录。
 * 不创建、不清理指定目录；只有现有、可读写的绝对目录才能启用。未设置或空白时
 * 沿用正常启动与旧目录接管，不让无效配置悄悄回落到个人配置。
 */
export function resolveUserDataProfile(
  raw: string | undefined,
  argv: readonly string[] = process.argv,
): UserDataProfile {
  const requested = raw?.trim();
  if (!requested) return { kind: "default" };
  if (nativeDirectoryFlag(argv) !== null) {
    return {
      kind: "error",
      code: "native-directory-conflict",
      message: `${USER_DATA_DIR_ENV} 不能与 --user-data-dir 或 --session-data 同时使用。`,
    };
  }
  if (requested.includes("\0") || !isAbsolute(requested)) {
    return {
      kind: "error",
      code: "invalid-path",
      message: `${USER_DATA_DIR_ENV} 必须是现有且可读写的绝对目录路径。`,
    };
  }
  try {
    if (!statSync(requested).isDirectory()) {
      return {
        kind: "error",
        code: "not-directory",
        message: `${USER_DATA_DIR_ENV} 必须是现有且可读写的绝对目录路径。`,
      };
    }
    const canonical = realpathSync(requested);
    if (!statSync(canonical).isDirectory()) {
      return {
        kind: "error",
        code: "not-directory",
        message: `${USER_DATA_DIR_ENV} 必须是现有且可读写的绝对目录路径。`,
      };
    }
    accessSync(canonical, constants.R_OK | constants.W_OK | constants.X_OK);
    // sessionData 与 userData 指向同一个隔离目录：Cookie、缓存、窗口状态与模型配置
    // 都不会落到默认目录，且沿用 Electron 默认布局。
    return { kind: "isolated", userData: canonical, sessionData: canonical };
  } catch (error) {
    if ((error as NodeJS.ErrnoException | undefined)?.code === "ENOENT") {
      return {
        kind: "error",
        code: "missing",
        message: `${USER_DATA_DIR_ENV} 指定的目录不存在。`,
      };
    }
    return {
      kind: "error",
      code: "inaccessible",
      message: `${USER_DATA_DIR_ENV} 指定的目录不可访问或不可写。`,
    };
  }
}

/** 目录条目数；不存在视为 0，其它读取错误返回 null（不接管）。 */
function directoryEntryCount(path: string): number | null {
  try {
    return readdirSync(path).length;
  } catch (error) {
    return (error as NodeJS.ErrnoException)?.code === "ENOENT" ? 0 : null;
  }
}

/**
 * 产品改名后 Electron 的 userData 目录也随之改变。首次以新名启动时接管旧目录，
 * 避免界面偏好、草稿等本地状态无故丢失；新目录已有数据时保持新目录，不回填旧数据。
 * 接管失败（跨卷、权限、正被占用）时仍使用新目录，不让启动因此失败。
 *
 * `app.getPath("userData")` 会先创建空目录，因此「存在」不等于「已有数据」：
 * 只有空目录才继续接管；删除空目录后再改名，非空或删除失败都保留新目录。
 */
export function adoptLegacyUserData(current: string, legacy: string): string {
  if (current === legacy || !existsSync(legacy)) return current;
  const entries = directoryEntryCount(current);
  if (entries === null || entries > 0) return current;
  if (existsSync(current)) {
    try {
      // 只删除空目录：`getPath` 创建的是空壳，`rename` 才能落在正确位置。
      rmdirSync(current);
    } catch {
      return current;
    }
  }
  try {
    renameSync(legacy, current);
  } catch (error) {
    // 旧目录保留在原处：用户可见的代价是一次重新设置，而不是启动失败。
    // 但 current 已被 rmdir 删除，不重建会让本次会话对 userData 的写入全部
    // ENOENT（窗口位置、模型配置静默丢失）。按 getPath 行为重建空目录，并留下
    // 可诊断日志（旧目录路径与失败原因，不含敏感内容）。
    console.error(
      "BOSS Harness 旧数据目录接管失败，保留旧目录并重建空目录：",
      { legacy, reason: (error as NodeJS.ErrnoException)?.message ?? String(error) },
    );
    try {
      mkdirSync(current, { recursive: true });
    } catch (mkdirError) {
      // 重建仍失败（父目录权限等）时不掩盖启动，仅记录；下次启动 getPath 会再试。
      console.error(
        "BOSS Harness 重建 userData 目录失败：",
        { userData: current, reason: (mkdirError as NodeJS.ErrnoException)?.message ?? String(mkdirError) },
      );
    }
  }
  return current;
}
