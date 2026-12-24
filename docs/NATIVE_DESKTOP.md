# CPUI Native Desktop

## Stage 1

`native/desktop` is the CPUI-based Rust host introduced for the native desktop migration in Issue #5121. It starts the existing Python Harness as a child process and uses the existing JSON-RPC 0.2.0 stdio protocol.

The host launches `python3 -m boss_harness --listen stdio:// --provider none` with `harness/src` on `PYTHONPATH`. Set `BOSS_HARNESS_PYTHON` to select an interpreter, `BOSS_HARNESS_PYTHONPATH` to select an installed package or development source path, and `BOSS_HARNESS_WORKSPACE` to select the workspace passed to the kernel. Relative path overrides resolve from the directory where the desktop process starts. Treat these overrides and the inherited process environment as trusted local configuration; the kernel needs existing CLI, filesystem, and provider settings from the user's environment. Workspace paths are resolved before process launch and must exist.

From the repository root:

```sh
npm run dev:native
npm run check:native
npm run build:native
```

The first slice validates process startup, bounded LF-delimited JSON-RPC frames, the `initialize` / `initialized` handshake, `thread/list`, reconnect, and bounded shutdown. It displays session titles and supports refreshing the first 30 sessions. The status view does not display raw process stderr. The implementation currently does not support server-initiated RPC or approvals. It declares `bidirectionalRequests: false` until those paths are implemented, so the kernel does not advertise the native host as an approval-capable desktop client.

Install Rust 1.89 or later and ensure `cargo` is available on `PATH`. `npm run dev:native` starts the source preview; `npm run check:native` runs its unit tests; `npm run build:native` creates an optimized local binary.

The dependency is pinned to CPUI 0.4.3. The upstream source reviewed for this evaluation was `DEEIX-AI/cpui` at commit `19c602dc654202816065bfb40c6338cb064e9786`; the crate's Apache-2.0 license is compatible with this repository's MIT license. Required notices for transitive dependencies are included in [`native/desktop/THIRD_PARTY_NOTICES.md`](../native/desktop/THIRD_PARTY_NOTICES.md). The host uses the published crate API and does not copy CPUI source.

## Migration boundaries

The Python Harness, JSON-RPC method names, state directory, session persistence, and approval rules remain kernel-owned. The Rust host owns the native window and process lifecycle. Workbench views and server-initiated approval routing are subsequent migration stages.

The existing platform login depends on an isolated browser session and access to specific cookies. CPUI does not provide a WebView or cookie store. Keep that capability on the Electron path until an independently reviewed native browser or upstream authentication design satisfies the same isolation and login checks.
