/**
 * 登录类暂停码判定。
 *
 * 内核暂停码中的 AUTH_*、LOGIN_*、TOKEN_* 需要用户重新完成平台登录；其它
 * 暂停码（风控、限流、验证等）不走一键重新登录，避免把非登录问题误导到登录页。
 */
const LOGIN_PAUSE_CODE = /^(?:AUTH|LOGIN|TOKEN)_/;

export function isLoginPauseCode(code: string | undefined): boolean {
  return typeof code === "string" && LOGIN_PAUSE_CODE.test(code);
}
