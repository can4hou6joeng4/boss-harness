# CPUI Native Desktop

## Current preview capabilities

The native desktop migration is an incremental preview. Stage 1 provides the CPUI host, a bounded session list, and reconnect. Stage 2 adds focused selection and a bounded, read-only history projection. Stage 3 adds snapshot-backed pagination for long read-only sessions. Stage 4 adds responsive layout and stable session focus. Stage 5 projects read-only turn status from `turn/started`, `turn/completed`, `session/error`, and `thread/updated` notifications. Status events are restricted to fixed labels, bound to the current connection generation, thread, and turn, and cleared on reconnect. Terminal status is sticky for a turn, duplicate notifications are coalesced, and `thread/updated` continues to refresh the session list. Stage 6 adds a read-only queue panel for the selected session using `queue/list`; it displays only bounded item IDs, kinds, statuses, input previews, truncation, and counts. A `queue/updated` notification triggers a coalesced refresh only for the selected session. Queue results are bound to the connection generation, selected thread, and request token, and stale queue state is cleared on reconnect or session changes. The panel does not edit, retry, withdraw, steer, or send queue items. Electron remains the default desktop entry point.

`native/desktop` is the CPUI-based Rust host introduced for the native desktop migration in Issue #5121. It starts the existing Python Harness as a child process and uses the existing JSON-RPC 0.2.0 stdio protocol.

The host launches `python3 -m boss_harness --listen stdio:// --provider none` with `harness/src` on `PYTHONPATH`. Set `BOSS_HARNESS_PYTHON` to select an interpreter, `BOSS_HARNESS_PYTHONPATH` to select an installed package or development source path, and `BOSS_HARNESS_WORKSPACE` to select the workspace passed to the kernel. Relative path overrides resolve from the directory where the desktop process starts. Treat these overrides and the inherited process environment as trusted local configuration; the kernel needs existing CLI, filesystem, and provider settings from the user's environment. Workspace paths are resolved before process launch and must exist.

From the repository root:

```sh
npm run dev:native
npm run check:native
npm run build:native
```

The preview validates process startup, bounded LF-delimited JSON-RPC frames, the `initialize` / `initialized` handshake, `thread/list`, snapshot-backed `thread/read`, `thread/items/list`, `queue/list`, reconnect, and bounded shutdown. It displays the first 30 sessions, lets users select one, and renders a read-only history projection with a fixed turn-status label and a read-only queue projection. Turn notifications must be JSON-RPC 2.0 notifications with valid thread and turn identifiers; malformed and unknown notifications are ignored, and `session/error` text and codes are not shown. Queue notifications are matched to the selected thread and coalesced; queue responses are bound to the current connection, thread, and request token. The queue view only displays bounded identifiers, kinds, statuses, input previews, truncation state, and counts; it does not call `queue/get` or any queue write method. Event queues are bounded and coalesce the latest state per thread. Long sessions first create a frozen snapshot and return only `snapshotId` and `itemCount`; the host then sends the server cursor unchanged while loading bounded pages. Snapshot expiry, cursor errors, and count mismatches remain visible and are not automatically replayed. JSON-RPC responses are matched by request id; known thread notifications use a separate bounded queue and refresh the list. A detail response or page is limited to 1 MiB, 80 displayed items, 1,200 characters per item, and 32,000 displayed characters in total. The status view does not display raw process stderr. The implementation does not support server-initiated requests, approvals, session resume, message sending, or tool execution. It declares `bidirectionalRequests: false`, so the kernel does not advertise the native host as an approval-capable desktop client.

The native preview does not replace the Electron composer, queue management, skills, settings, context editing, approvals, exports, or platform login. The queue view is read-only; queue edits, retries, withdrawals, approvals, and sends remain later migration slices. Electron continues to provide the complete workflow.

Install Rust 1.89 or later and ensure `cargo` is available on `PATH`. `npm run dev:native` starts the source preview; `npm run check:native` runs its unit tests; `npm run build:native` creates an optimized local binary.

The dependency is pinned to CPUI 0.4.3. The upstream source reviewed for this evaluation was `DEEIX-AI/cpui` at commit `19c602dc654202816065bfb40c6338cb064e9786`; the crate's Apache-2.0 license is compatible with this repository's MIT license. The CPUI NOTICE and Apache-2.0 license, including the Winc rendering-layer attribution and CPUI name/logo restriction, are retained with the other dependency notices in [`native/desktop/THIRD_PARTY_NOTICES.md`](../native/desktop/THIRD_PARTY_NOTICES.md). The host uses the published crate API and does not copy CPUI source.

## Migration boundaries

The Python Harness, JSON-RPC method names, state directory, session persistence, and approval rules remain kernel-owned. The Rust host owns the native window and process lifecycle. Workbench views and server-initiated approval routing are subsequent migration stages.

The existing platform login depends on an isolated browser session and access to specific cookies. CPUI does not provide a WebView or cookie store. Keep that capability on the Electron path until an independently reviewed native browser or upstream authentication design satisfies the same isolation and login checks.
