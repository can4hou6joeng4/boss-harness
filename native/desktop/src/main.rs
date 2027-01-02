use std::collections::{HashMap, HashSet, VecDeque};
use std::ffi::{OsStr, OsString};
use std::io::{Read, Write};
#[cfg(windows)]
use std::path::Path;
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{self, Receiver, SyncSender};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use cpui::{App, AppControl, Options, Style, Ui, Waker, Window};
use cpui_notify::{Notification, Notifications, Permission};
use serde_json::{Value, json};

mod branch_endpoints;
mod capability;
mod compact_plan;
mod compaction_control;
mod compaction_job;
mod composer;
mod composer_skills;
mod connection_report;
mod context_edit;
mod context_panel;
mod continuation_precheck;
mod export_preview;
mod instructions;
mod instructions_write;
mod item_content;
mod leaf_state;
mod model_switch;
mod queue;
mod queue_add;
mod queue_get;
mod queue_remove;
mod queue_retry;
mod queue_steer;
mod queue_update;
mod reasoning;
mod recovery;
mod request_snapshots;
mod runtime_resources;
mod skill_write;
mod skills;
mod stream;
mod task_check;
mod thread_archive;
mod thread_rename;
mod thread_search;
mod thread_start;
mod tool_result;
mod turn;
mod turn_read;
mod usage;

mod approval;
mod approval_desk;
mod approval_notify;
mod auto_compaction;
mod branch_summary;

use approval::{ApprovalList, approval_list_params, deadline_label, parse_approval_list};
use approval_desk::{
    ApprovalDesk, ApprovalRequest, ApprovalRespondError, ApprovalResponse, ApprovalRpcRejection,
    approval_respond_params, approval_response_text, classify_respond_result,
    parse_approval_request, parse_approval_timeout,
};
use approval_notify::{
    ApprovalNotice, ApprovalNoticeBook, notice_text, parse_approval_decided,
    parse_approval_requested,
};
use auto_compaction::{AutoCompactionState, CompactionOverride};
use branch_endpoints::{
    BRANCHES_BUSY, BRANCHES_FAILED, BRANCHES_LEAF_DRIFT, BranchEndpointAccumulator,
    BranchEndpointsView, accepts_branches_read, branch_cursor_accepts, branch_endpoint_params,
    branch_status_label, branches_error_text, parse_branch_endpoint_page,
};
use branch_summary::{
    BRANCH_SUMMARY_FAILED, BranchSummaryBody, accepts_branch_summary_read,
    branch_summary_error_text, branch_summary_read_params, parse_branch_summary_read,
};
use capability::{
    CapabilitySnapshot, CapabilityState, ConfigSummary, ToolSummary, parse_config, parse_tools,
};
use compact_plan::{
    COMPACT_PLAN_BUSY, CompactionPlan, accepts_compact_plan, compact_plan_error_text,
    compact_plan_params, parse_compact_plan,
};
use compaction_control::{
    COMPACT_ABORT_BUSY, COMPACT_START_BUSY, CompactionAbort, CompactionStart,
    accepts_compaction_abort, accepts_compaction_start, compaction_abort_error_text,
    compaction_abort_params, compaction_abort_should_refresh, compaction_start_error_text,
    compaction_start_params, compaction_start_should_refresh, parse_compaction_abort,
    parse_compaction_start,
};
use compaction_job::{
    COMPACTION_JOB_BUSY, COMPACTION_JOB_INVALID_ID, CompactionJob, accepts_compaction_job,
    compaction_job_error_text, compaction_job_read_params, parse_compaction_job, valid_job_id,
};
use composer::{
    TurnStartErrorKind, classify_turn_interrupt_error, classify_turn_start_error,
    interrupt_outcome_text, next_client_user_message_id, parse_turn_interrupt_response,
    parse_turn_start_response, turn_interrupt_error_text, turn_interrupt_params,
    turn_start_error_text, turn_start_params,
};
use composer_skills::{
    MAX_TURN_SKILLS, prune_missing, retain_unsubmitted, skill_ids_valid, toggle_skill,
};
use connection_report::{
    CONNECTION_BUSY, ConnectionReport, accepts_connection_read, auth_state_label,
    browser_source_label, connection_error_text, connection_state_label, parse_connection_report,
};
use context_edit::{
    CONTEXT_EDIT_BUSY, CONTEXT_EDIT_READ_FAILED, ContextEditView, accepts_context_edit,
    context_edit_error_text, context_edit_params, context_edit_read_params,
    parse_context_edit_response, replacement_text_ok, valid_item_id,
};
use context_panel::{
    CONTEXT_BUSY, CONTEXT_READ_FAILED, ContextSnapshot, accepts_context_read,
    context_unavailable_text, parse_context_read,
};
use continuation_precheck::{
    CONTINUATION_BUSY, ContinuationPrecheckView, accepts_continuation_read,
    continuation_error_text, continuation_read_params, parse_continuation_read,
    valid_source_turn_id,
};
use export_preview::{
    EXPORT_UNSUPPORTED, ExportFormat, ExportPreview, ExportRequest, ExportView,
    accepts_export_preview, export_can_submit, export_error_text, export_request_params,
    parse_export_response,
};
use instructions::{
    INSTRUCTIONS_BUSY, WorkspaceInstructionsView, accepts_instructions_read,
    instructions_error_text, parse_instructions_read,
};
use instructions_write::{
    INSTRUCTIONS_WRITE_UNCONFIRMED, InstructionsWriteReceipt, MAX_INSTRUCTIONS_BYTES,
    accepts_instructions_write, instructions_can_save, instructions_content_bytes_ok,
    instructions_editable, instructions_write_error_text, instructions_write_params,
    instructions_write_should_refresh, parse_instructions_write_response,
};
use item_content::{
    CONTENT_BUSY, CONTENT_READ_FAILED, ItemContentChunk, ItemContentReference,
    MAX_WHOLE_CONTENT_CHARS, accepts_item_content, item_content_chunk_error_text,
    item_content_chunk_params, item_content_error_hides_chunk, parse_agent_content_item,
    parse_item_content_chunk, whole_content_accepts, whole_content_complete,
    whole_content_precheck,
};
use leaf_state::{
    LEAF_BUSY, LEAF_FAILED, LeafStateView, accepts_leaf_read, leaf_error_text, parse_leaf_state,
};
use model_switch::{
    MODEL_BUSY, MODEL_READ_FAILED, ModelCatalog, ModelDescriptor, ModelSwitchReceipt,
    accepts_model_catalog, accepts_model_set, model_error_text, model_list_error_text,
    model_list_params, model_result_definite, model_should_refresh, parse_current_thread_model,
    parse_model_list, parse_thread_model_set_response, parse_thread_model_updated,
    thread_model_set_params, thread_model_set_params_valid,
};
use queue::{
    QueueSnapshot, QueueStatus, accepts_queue_event, parse_queue_snapshot,
    parse_queue_updated_notification,
};
use queue_add::{
    QueueAddition, accepts_queue_add, parse_queue_add_response, queue_add_error_text,
    queue_add_params, queue_add_should_refresh,
};
use queue_get::{
    QUEUE_GET_UNCONFIRMED, QueueGetTarget, QueueItemDetail, accepts_queue_get,
    parse_queue_get_response, queue_get_error_text, queue_get_params, queue_get_target_for,
};
use queue_remove::{
    QueueFocusPending, QueueRemoval, QueueRemoveTarget, accepts_queue_removal,
    parse_queue_remove_response, queue_focus_after_removal, queue_item_removable,
    queue_remove_error_text, queue_remove_params, queue_remove_should_refresh,
    queue_remove_target_for, removable_queue_order,
};
use queue_retry::{
    QUEUE_RETRY_ADD_DUPLICATE_ID, QUEUE_RETRY_PARTIAL_REJECTED, QUEUE_RETRY_PARTIAL_UNCONFIRMED,
    QUEUE_RETRY_SOURCE_INELIGIBLE, QueueRetryOutcome, QueueRetryResult, QueueRetrySource,
    QueueRetryTarget, accepts_queue_retry, parse_queue_retry_add_response,
    parse_queue_retry_source_response, queue_retry_add_error_text, queue_retry_add_params,
    queue_retry_add_should_refresh, queue_retry_source_eligible, queue_retry_source_error_text,
    queue_retry_target_for,
};
use queue_steer::{
    QUEUE_STEER_SOURCE_INELIGIBLE, QueueSteerReceipt, QueueSteerSource, QueueSteerTarget,
    accepts_queue_steer, parse_queue_steer_response, parse_queue_steer_source_response,
    queue_steer_can_send, queue_steer_error_text, queue_steer_params, queue_steer_should_refresh,
    queue_steer_source_eligible, queue_steer_source_error_text, queue_steer_target_for,
    queue_steer_turn_valid,
};
use queue_update::{
    MAX_QUEUE_INPUT_CHARS, QueueUpdateReceipt, QueueUpdateTarget, accepts_queue_update,
    parse_queue_update_response, queue_update_error_text, queue_update_params,
    queue_update_should_refresh, queue_update_target_for,
};
use reasoning::{
    REASONING_BUSY, REASONING_READ_FAILED, ReasoningReceipt, ReasoningSettings, accepts_reasoning,
    parse_reasoning_read, parse_reasoning_set_response, reasoning_error_text,
    reasoning_read_params, reasoning_set_params,
};
use recovery::{
    RECOVERY_BUSY, RecoveryView, accepts_recovery_read, candidate_display_title,
    candidate_reason_code, parse_recovery_list, recovery_error_text,
};
use request_snapshots::{
    RequestSnapshotScanView, SNAPSHOT_BUSY, SNAPSHOT_FAILED, accepts_snapshot_read,
    format_snapshot_age, format_storage_bytes, parse_request_snapshot_scan, short_snapshot_id,
    snapshot_error_text, snapshot_usage_label, snapshot_usage_state_label,
};
use runtime_resources::{
    RESOURCES_BUSY, RuntimeResourcesView, accepts_runtime_resources_read, duration_text,
    owner_kind_label, owner_state_label, parse_runtime_resources, resources_error_text,
    resources_phase_label, resources_phase_status_label, short_id,
};
use stream::{StreamDelta, StreamState};
use task_check::{
    TASK_CHECK_BUSY, TASK_CHECK_INVALID_ID, TaskCheck, TaskKind, accepts_task_check,
    parse_task_check, task_check_error_text, task_read_params, valid_task_id,
};
use thread_archive::{
    archive_error_text, parse_thread_archive_response, parse_thread_unarchive_response,
    remove_thread_row, thread_archive_params, unarchive_error_text,
};
use thread_rename::{
    parse_thread_rename_response, rename_error_text, rename_name_valid, thread_rename_params,
    update_thread_title,
};
use thread_search::{
    SearchResults, parse_thread_search, search_error_text, search_query_valid, thread_search_params,
};
use thread_start::{
    NEW_THREAD_TITLE, insert_created_thread, parse_thread_start_response, thread_start_error_text,
    thread_start_params,
};
use tool_result::{
    MAX_WHOLE_RESULT_CHARS, TOOL_RESULT_BUSY, TOOL_RESULT_READ_FAILED, ToolResultChunk,
    ToolResultReference, accepts_tool_result, parse_tool_call_item, parse_tool_result_chunk,
    tool_result_chunk_error_text, tool_result_chunk_params, tool_result_error_hides_chunk,
    whole_result_accepts, whole_result_precheck,
};
use turn::{
    TurnState, TurnStatus, TurnStatusEvent, accepts_turn_event_where, apply_turn_status,
    enqueue_turn_event, parse_turn_status_notification,
};
use turn_read::{
    TURN_READ_BUSY, TurnReadView, accepts_turn_read, parse_turn_read, turn_read_error_text,
    turn_read_params, valid_turn_id,
};
use usage::{
    USAGE_BUSY, UsageAccumulator, UsageSnapshot, UsageView, accepts_usage_read, usage_display_text,
    usage_error_text, usage_page_params,
};

const MAX_FRAME_BYTES: usize = 8 * 1024 * 1024;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const SEARCH_TIMEOUT: Duration = Duration::from_secs(10);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(1);
const FRAME_QUEUE_CAPACITY: usize = 1;
const NOTIFICATION_QUEUE_CAPACITY: usize = 32;
const WORKER_COMMAND_CAPACITY: usize = 8;
const STDERR_CHUNK_BYTES: usize = 8192;
const MAX_DETAIL_ITEMS: usize = 80;
const MAX_DETAIL_ITEM_CHARS: usize = 1200;
const MAX_DETAIL_TOTAL_CHARS: usize = 32_000;
const DETAIL_PAGE_SIZE: usize = 20;
const MAX_SNAPSHOT_ITEMS: usize = 1_000_000;
const MAX_CURSOR_CHARS: usize = 2_048;
const MAX_SNAPSHOT_ID_CHARS: usize = 32;
const THREAD_PAGE_LIMIT: usize = 30;
const MAX_LOADED_THREADS: usize = 300;

#[derive(Clone, Debug)]
enum ConnectionState {
    Starting,
    Ready,
    Failed(String),
    Stopped,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LayoutMode {
    Narrow,
    Wide,
}

#[derive(Clone, Debug)]
enum QueueState {
    Idle,
    Loading,
    Loaded {
        snapshot: QueueSnapshot,
        refreshing: bool,
        error: Option<String>,
    },
    Failed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum WorkbenchView {
    History,
    Queue,
    Capabilities,
    Context,
    Usage,
    Export,
    TaskCheck,
    CompactionJob,
    Skills,
    Search,
    Recovery,
    RuntimeResources,
    ConnectionReport,
    LeafState,
    BranchEndpoints,
    RequestSnapshots,
    TurnRead,
    ContinuationPrecheck,
}

#[derive(Clone, Debug, Default)]
struct SearchState {
    query: String,
    results: Option<SearchResults>,
    searching: bool,
    error: Option<String>,
    pending_query: Option<String>,
    click_miss: bool,
}

fn capability_read_error(config_failed: bool, tools_failed: bool) -> Option<String> {
    match (config_failed, tools_failed) {
        (true, true) => Some("配置与工具读取失败".into()),
        (true, false) => Some("配置读取失败".into()),
        (false, true) => Some("工具清单读取失败".into()),
        (false, false) => None,
    }
}

fn apply_capability_read(
    previous: CapabilityState,
    config: Result<ConfigSummary, CapabilityRpcError>,
    tools: Result<Vec<ToolSummary>, CapabilityRpcError>,
) -> CapabilityState {
    let previous_snapshot = match previous {
        CapabilityState::Loaded { snapshot, .. } => Some(snapshot),
        _ => None,
    };
    let config_failed = matches!(&config, Err(CapabilityRpcError::Failed(_)));
    let tools_failed = matches!(&tools, Err(CapabilityRpcError::Failed(_)));
    let error = capability_read_error(config_failed, tools_failed);
    if previous_snapshot.is_none() && config_failed && tools_failed {
        return CapabilityState::Failed(
            error
                .expect("double capability read failure carries an error")
                .to_owned(),
        );
    }
    let mut snapshot = previous_snapshot.unwrap_or(CapabilitySnapshot {
        config: None,
        config_unsupported: false,
        tools: None,
        tools_unsupported: false,
    });
    match config {
        Ok(config) => {
            snapshot.config = Some(config);
            snapshot.config_unsupported = false;
        }
        Err(CapabilityRpcError::Unsupported) => {
            snapshot.config = None;
            snapshot.config_unsupported = true;
        }
        Err(CapabilityRpcError::Failed(_)) => {}
    }
    match tools {
        Ok(tools) => {
            snapshot.tools = Some(tools);
            snapshot.tools_unsupported = false;
        }
        Err(CapabilityRpcError::Unsupported) => {
            snapshot.tools = None;
            snapshot.tools_unsupported = true;
        }
        Err(CapabilityRpcError::Failed(_)) => {}
    }
    CapabilityState::Loaded {
        snapshot,
        refreshing: false,
        error,
    }
}

fn layout_mode(width: f32) -> LayoutMode {
    if width >= 700.0 {
        LayoutMode::Wide
    } else {
        LayoutMode::Narrow
    }
}

fn valid_display_text(value: &str, max_chars: usize, allow_empty: bool) -> bool {
    (allow_empty || !value.is_empty())
        && value.chars().count() <= max_chars
        && value.chars().all(valid_display_char)
}

fn valid_display_char(character: char) -> bool {
    !character.is_control()
        && !matches!(
            character,
            '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{206f}'
        )
}

fn accepts_event(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
) -> bool {
    event_generation == current_generation && event_request == current_request
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct ThreadRow {
    id: String,
    title: String,
}

#[derive(Clone, Debug)]
struct ThreadPageRows {
    rows: Vec<ThreadRow>,
    next_cursor: Option<String>,
    raw_count: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum ThreadListError {
    Connection(String),
    InvalidPage(String),
}

impl ThreadListError {
    fn message(&self) -> &str {
        match self {
            Self::Connection(message) | Self::InvalidPage(message) => message,
        }
    }
}

#[derive(Clone, Debug)]
struct ThreadList {
    archived: bool,
    rows: Vec<ThreadRow>,
    next_cursor: Option<String>,
    seen_cursors: HashSet<String>,
    loading_first: bool,
    refreshing: bool,
    loading_more: bool,
    loaded_more: bool,
    pending_cursor: Option<String>,
    error: Option<String>,
    loaded: bool,
}

impl ThreadList {
    fn new(archived: bool) -> Self {
        Self {
            archived,
            rows: Vec::new(),
            next_cursor: None,
            seen_cursors: HashSet::new(),
            loading_first: false,
            refreshing: false,
            loading_more: false,
            loaded_more: false,
            pending_cursor: None,
            error: None,
            loaded: false,
        }
    }
}

#[derive(Clone, Debug)]
struct ThreadLists {
    show_archived: bool,
    normal: ThreadList,
    archived: ThreadList,
}

impl ThreadLists {
    fn new() -> Self {
        let mut normal = ThreadList::new(false);
        normal.loading_first = true;
        Self {
            show_archived: false,
            normal,
            archived: ThreadList::new(true),
        }
    }

    fn reset(&mut self, show_archived: bool) {
        self.show_archived = show_archived;
        self.normal = ThreadList::new(false);
        self.archived = ThreadList::new(true);
        if show_archived {
            self.archived.loading_first = true;
        } else {
            self.normal.loading_first = true;
        }
    }

    fn active(&self) -> &ThreadList {
        if self.show_archived {
            &self.archived
        } else {
            &self.normal
        }
    }

    fn active_mut(&mut self) -> &mut ThreadList {
        if self.show_archived {
            &mut self.archived
        } else {
            &mut self.normal
        }
    }

    fn get_mut(&mut self, archived: bool) -> &mut ThreadList {
        if archived {
            &mut self.archived
        } else {
            &mut self.normal
        }
    }

    fn cancel_page_loads(&mut self) {
        for list in [&mut self.normal, &mut self.archived] {
            list.loading_more = false;
            list.pending_cursor = None;
            list.refreshing = false;
        }
    }

    fn contains_thread(&self, thread_id: &str) -> bool {
        self.normal.rows.iter().any(|row| row.id == thread_id)
            || self.archived.rows.iter().any(|row| row.id == thread_id)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct DetailItem {
    id: String,
    label: String,
    text: String,
    thinking: String,
    result_ref: Option<ToolResultReference>,
    text_ref: Option<ItemContentReference>,
    thinking_ref: Option<ItemContentReference>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct ThreadDetail {
    id: String,
    title: String,
    provider: Option<String>,
    model: Option<String>,
    items: Vec<DetailItem>,
    truncated: bool,
    snapshot_id: String,
    item_count: usize,
    loaded_item_count: usize,
    next_cursor: Option<String>,
    seen_item_ids: std::collections::HashSet<String>,
    seen_cursors: std::collections::HashSet<String>,
}

#[derive(Clone, Debug)]
struct ThreadPage {
    items: Vec<DetailItem>,
    next_cursor: Option<String>,
    raw_count: usize,
}

#[derive(Clone, Debug)]
enum ApprovalNotifyEvent {
    Requested(Box<ApprovalNotice>),
    Decided(String),
}

#[derive(Clone, Debug, Default)]
enum ApprovalState {
    #[default]
    Idle,
    Loaded {
        list: ApprovalList,
        error: Option<String>,
    },
}

#[derive(Clone, Debug)]
enum CompactionJobState {
    Idle,
    Loading,
    Loaded(CompactionJob),
    Failed(String),
}

#[derive(Clone, Debug)]
enum TaskCheckState {
    Idle,
    Loading,
    Loaded(TaskCheck),
    Failed(String),
}

#[derive(Clone, Debug)]
enum RecoveryState {
    Idle,
    Loading,
    Loaded(RecoveryView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum RuntimeResourcesState {
    Idle,
    Loading,
    Loaded(RuntimeResourcesView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum ConnectionReportState {
    Idle,
    Loading,
    Loaded(ConnectionReport),
    Failed(String),
}

#[derive(Clone, Debug)]
enum LeafStateState {
    Idle,
    Loading,
    Loaded(LeafStateView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum BranchEndpointsState {
    Idle,
    Loading,
    Loaded(BranchEndpointsView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum RequestSnapshotsState {
    Idle,
    Loading,
    Loaded(RequestSnapshotScanView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum TurnReadState {
    Idle,
    Loading,
    Loaded(TurnReadView),
    Failed(String),
}

#[derive(Clone, Debug)]
enum ContinuationPrecheckState {
    Idle,
    Loading,
    Loaded(ContinuationPrecheckView),
    Failed(String),
}

enum ExportState {
    Idle,
    Loading,
    Loaded {
        preview: ExportPreview,
        error: Option<String>,
    },
    Failed(String),
}

enum UsageState {
    Idle,
    Loading,
    Loaded {
        snapshot: UsageSnapshot,
        refreshing: bool,
        error: Option<String>,
    },
    Failed(String),
}

#[derive(Clone, Debug)]
enum CompactPlanState {
    Idle,
    Loading,
    Loaded(CompactionPlan),
    Failed(String),
}

#[derive(Clone, PartialEq, Eq)]
struct CompactionStartTarget {
    thread_id: String,
    through_turn_id: String,
    source_digest: String,
    source_item_count: u64,
    retained_item_count: u64,
    estimated_retained_tokens: u64,
}

impl std::fmt::Debug for CompactionStartTarget {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionStartTarget")
            .field("thread_id", &self.thread_id)
            .field("through_turn_id", &self.through_turn_id)
            .field("source_digest", &"[redacted]")
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
struct CompactionAbortTarget {
    job_id: String,
    thread_id: String,
    source_digest: String,
}

impl std::fmt::Debug for CompactionAbortTarget {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionAbortTarget")
            .field("job_id", &self.job_id)
            .field("thread_id", &self.thread_id)
            .field("source_digest", &"[redacted]")
            .finish()
    }
}

enum ContextEditState {
    Idle,
    Loading,
    Loaded {
        view: ContextEditView,
        busy: bool,
        uncertain: bool,
        error: Option<String>,
        notice: Option<String>,
    },
    Failed(String),
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum ContextEditAction {
    None,
    Close,
    Reload,
    Submit(Option<String>),
}

#[derive(Clone)]
struct ToolResultTarget {
    thread_id: String,
    item_id: String,
    reference: ToolResultReference,
}

enum ToolResultState {
    Idle,
    Loading,
    Loaded {
        reference: ToolResultReference,
        chunk: ToolResultChunk,
        cursor: Option<String>,
        history: Vec<Option<String>>,
        busy: bool,
        error: Option<String>,
        notice: Option<String>,
        whole: Option<String>,
        whole_busy: bool,
        whole_copied: bool,
        whole_chunks: u64,
    },
    Failed {
        reference: ToolResultReference,
        error: String,
        uncertain: bool,
    },
}

enum ToolResultAction {
    None,
    Close,
    First,
    Next,
    Prev,
    CopyWhole,
    CopyChunk,
    Retry,
}

#[derive(Clone)]
struct ItemContentTarget {
    thread_id: String,
    item_id: String,
    part: String,
    reference: ItemContentReference,
}

impl ItemContentTarget {
    fn part_label(&self) -> &'static str {
        if self.part == "thinking" {
            "思考"
        } else {
            "正文"
        }
    }
}

enum ItemContentState {
    Idle,
    Loading,
    Loaded {
        reference: ItemContentReference,
        chunk: ItemContentChunk,
        cursor: Option<String>,
        history: Vec<Option<String>>,
        busy: bool,
        error: Option<String>,
        notice: Option<String>,
        whole: Option<String>,
        whole_characters: u64,
        whole_bytes: u64,
        whole_busy: bool,
        whole_copied: bool,
        whole_chunks: u64,
    },
    Failed {
        reference: ItemContentReference,
        error: String,
        uncertain: bool,
    },
}

enum ItemContentAction {
    None,
    Close,
    First,
    Next,
    Prev,
    CopyWhole,
    CopyChunk,
    Retry,
}

enum ReasoningState {
    Idle,
    Loading,
    Loaded {
        settings: ReasoningSettings,
        busy: bool,
        error: Option<String>,
        uncertain: bool,
    },
    Failed(String),
}

enum ModelState {
    Idle,
    Loading,
    Loaded {
        models: Vec<ModelDescriptor>,
        current: Option<(String, String)>,
        busy: bool,
        pending: Option<(String, String)>,
        error: Option<String>,
        uncertain: bool,
    },
    Failed(String),
}

enum ContextState {
    Idle,
    Loading,
    Loaded {
        snapshot: ContextSnapshot,
        refreshing: bool,
        error: Option<String>,
    },
    Failed(String),
}

fn now_unix_seconds() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|since| since.as_secs() as i64)
        .unwrap_or_default()
}

#[derive(Clone, Debug)]
enum DetailState {
    Idle,
    Loading,
    Loaded {
        detail: ThreadDetail,
        loading_more: bool,
        error: Option<String>,
    },
    Failed(String),
}

enum WorkerCommand {
    SetWaker(Waker),
    Reconnect {
        archived: bool,
        request_id: u64,
    },
    RefreshThreads {
        archived: bool,
        request_id: u64,
    },
    SetThreadsFilter {
        archived: bool,
    },
    LoadThreadsPage {
        archived: bool,
        cursor: String,
        request_id: u64,
    },
    ReadThread {
        thread_id: String,
        request_id: u64,
    },
    CreateThread {
        request_id: u64,
    },
    ArchiveThread {
        thread_id: String,
        request_id: u64,
    },
    UnarchiveThread {
        thread_id: String,
        request_id: u64,
    },
    RenameThread {
        thread_id: String,
        name: String,
        request_id: u64,
    },
    SearchThreads {
        query: String,
        include_archived: bool,
        request_id: u64,
    },
    StartTurn {
        thread_id: String,
        input: String,
        client_user_message_id: String,
        skill_ids: Vec<String>,
        auto_compaction: Option<CompactionOverride>,
        request_id: u64,
    },
    InterruptTurn {
        thread_id: String,
        turn_id: Option<String>,
        request_id: u64,
    },
    LoadThreadPage {
        thread_id: String,
        snapshot_id: String,
        cursor: String,
        request_id: u64,
    },
    ReadQueue {
        thread_id: String,
        request_id: u64,
    },
    RemoveQueue {
        thread_id: String,
        queue_id: String,
        request_id: u64,
    },
    GetQueue {
        thread_id: String,
        queue_id: String,
        request_id: u64,
    },
    AddQueue {
        thread_id: String,
        input: String,
        client_user_message_id: String,
        skill_ids: Vec<String>,
        auto_compaction: Option<CompactionOverride>,
        request_id: u64,
    },
    GetQueueForUpdate {
        thread_id: String,
        queue_id: String,
        request_id: u64,
    },
    UpdateQueue {
        thread_id: String,
        queue_id: String,
        input: String,
        request_id: u64,
    },
    GetQueueForSteer {
        thread_id: String,
        queue_id: String,
        request_id: u64,
    },
    SteerQueue {
        thread_id: String,
        queue_id: String,
        expected_turn_id: String,
        input: String,
        request_id: u64,
    },
    GetQueueForRetry {
        thread_id: String,
        queue_id: String,
        request_id: u64,
    },
    RetryQueue {
        thread_id: String,
        queue_id: String,
        input: String,
        client_user_message_id: String,
        skill_ids: Vec<String>,
        auto_compaction: Option<Value>,
        request_id: u64,
    },
    ReadApprovals {
        thread_id: String,
        request_id: u64,
    },
    RespondApproval {
        approval_id: String,
        approved: bool,
    },
    UnwatchQueue {
        request_id: u64,
    },
    ReadCapabilities {
        request_id: u64,
    },
    ReadReasoning {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    SetReasoning {
        generation: u64,
        thread_id: String,
        effort: Option<String>,
        request_id: u64,
    },
    ReadModelList {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    SetThreadModel {
        generation: u64,
        thread_id: String,
        provider: String,
        model: String,
        request_id: u64,
    },
    ReadCompactPlan {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    ReadContextEdit {
        generation: u64,
        thread_id: String,
        item_id: String,
        request_id: u64,
    },
    SubmitContextEdit {
        generation: u64,
        thread_id: String,
        item_id: String,
        source_digest: String,
        replacement_text: Option<String>,
        request_id: u64,
    },
    ReadToolResult {
        generation: u64,
        thread_id: String,
        item_id: String,
        reference: ToolResultReference,
        cursor: Option<String>,
        request_id: u64,
    },
    ReadItemContent {
        generation: u64,
        thread_id: String,
        item_id: String,
        part: String,
        reference: ItemContentReference,
        cursor: Option<String>,
        request_id: u64,
    },
    ReadContext {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    ReadExportPreview {
        generation: u64,
        thread_id: String,
        request: ExportRequest,
        request_id: u64,
    },
    ReadCompactionJob {
        generation: u64,
        thread_id: String,
        job_id: String,
        request_id: u64,
    },
    StartCompaction {
        generation: u64,
        thread_id: String,
        through_turn_id: String,
        source_digest: String,
        request_id: u64,
    },
    AbortCompaction {
        generation: u64,
        thread_id: String,
        job_id: String,
        source_digest: String,
        request_id: u64,
    },
    ReadTaskCheck {
        generation: u64,
        thread_id: String,
        kind: TaskKind,
        id: String,
        request_id: u64,
    },
    ReadRecovery {
        generation: u64,
        request_id: u64,
    },
    ReadRuntimeResources {
        generation: u64,
        request_id: u64,
    },
    ReadConnectionReport {
        generation: u64,
        request_id: u64,
    },
    ReadLeafState {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    ReadBranchEndpoints {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    ReadRequestSnapshots {
        generation: u64,
        request_id: u64,
    },
    ReadTurn {
        generation: u64,
        thread_id: String,
        turn_id: String,
        request_id: u64,
    },
    ReadContinuationPrecheck {
        generation: u64,
        thread_id: String,
        source_turn_id: String,
        request_id: u64,
    },
    ReadUsage {
        generation: u64,
        thread_id: String,
        view: UsageView,
        request_id: u64,
    },
    ReadInstructions {
        generation: u64,
        thread_id: String,
        request_id: u64,
    },
    ReadBranchSummary {
        generation: u64,
        thread_id: String,
        entry_id: String,
        request_id: u64,
    },
    WriteInstructions {
        generation: u64,
        thread_id: String,
        content: String,
        expected_digest: Option<String>,
        request_id: u64,
    },
    ReadSkills {
        generation: u64,
        request_id: u64,
    },
    ReadSkillBody {
        generation: u64,
        skill_id: String,
        request_id: u64,
    },
    ReadSkillBodyForEdit {
        generation: u64,
        skill_id: String,
        request_id: u64,
    },
    MutateSkill {
        generation: u64,
        request_id: u64,
        kind: skill_write::MutationKind,
        target_id: String,
        method: &'static str,
        params: Value,
    },
    Shutdown,
}

enum UiEvent {
    State {
        generation: u64,
        state: ConnectionState,
    },
    ThreadsFirstPage {
        generation: u64,
        archived: bool,
        request_id: u64,
        result: Result<ThreadPageRows, String>,
    },
    ThreadsPage {
        generation: u64,
        archived: bool,
        cursor: String,
        request_id: u64,
        result: Result<ThreadPageRows, String>,
    },
    ThreadDetail {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ThreadDetail, String>,
    },
    ThreadCreated {
        generation: u64,
        request_id: u64,
        result: Result<ThreadRow, RpcError>,
    },
    ThreadArchived {
        generation: u64,
        archived: bool,
        request_id: u64,
        result: Result<ThreadRow, RpcError>,
    },
    ThreadRenamed {
        generation: u64,
        request_id: u64,
        result: Result<ThreadRow, RpcError>,
    },
    SearchResults {
        generation: u64,
        request_id: u64,
        result: Result<SearchResults, RpcError>,
    },
    TurnStarted {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<(String, bool), String>,
    },
    TurnInterrupted {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<bool, String>,
    },
    ThreadPage {
        generation: u64,
        thread_id: String,
        snapshot_id: String,
        request_id: u64,
        result: Result<ThreadPage, String>,
    },
    TurnStatus {
        generation: u64,
        event: TurnStatusEvent,
    },
    StreamDelta {
        generation: u64,
        delta: StreamDelta,
    },
    StreamReconcile {
        generation: u64,
        thread_id: String,
    },
    QueueList {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<QueueSnapshot, String>,
    },
    QueueItemRead {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueItemDetail, RpcError>,
    },
    QueueRemoved {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<QueueRemoval, RpcError>,
    },
    QueueAdded {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<QueueAddition, RpcError>,
    },
    QueueUpdated {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueUpdateReceipt, RpcError>,
    },
    QueueUpdateBodyLoaded {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueItemDetail, RpcError>,
    },
    QueueSteerBodyLoaded {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueSteerSource, RpcError>,
    },
    QueueSteered {
        generation: u64,
        thread_id: String,
        queue_id: String,
        expected_turn_id: String,
        request_id: u64,
        result: Result<QueueSteerReceipt, RpcError>,
    },
    QueueRetryBodyLoaded {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueRetrySource, RpcError>,
    },
    QueueRetried {
        generation: u64,
        thread_id: String,
        queue_id: String,
        request_id: u64,
        result: Result<QueueRetryResult, RpcError>,
    },
    Approvals {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ApprovalList, String>,
    },
    ApprovalNotice {
        generation: u64,
        event: ApprovalNotifyEvent,
    },
    ApprovalRequested {
        generation: u64,
        request: ApprovalRequest,
    },
    ApprovalResponded {
        generation: u64,
        approval_id: String,
        result: Result<ApprovalResponse, ApprovalRespondError>,
    },
    Capabilities {
        generation: u64,
        request_id: u64,
        config: Result<ConfigSummary, CapabilityRpcError>,
        tools: Result<Vec<ToolSummary>, CapabilityRpcError>,
        session_branch_summary_read: bool,
        thread_export: bool,
        session_leaf: bool,
        session_branch_tree: bool,
        session_branch_views: bool,
    },
    BranchSummaryRead {
        generation: u64,
        thread_id: String,
        entry_id: String,
        request_id: u64,
        result: Result<BranchSummaryBody, String>,
    },
    ExportPreviewRead {
        generation: u64,
        thread_id: String,
        request: ExportRequest,
        request_id: u64,
        result: Result<ExportPreview, RpcError>,
    },
    CompactionJobRead {
        generation: u64,
        thread_id: String,
        job_id: String,
        request_id: u64,
        result: Result<CompactionJob, String>,
    },
    CompactionStarted {
        generation: u64,
        thread_id: String,
        through_turn_id: String,
        source_digest: String,
        request_id: u64,
        result: Result<CompactionStart, RpcError>,
    },
    CompactionAborted {
        generation: u64,
        thread_id: String,
        job_id: String,
        source_digest: String,
        request_id: u64,
        result: Result<CompactionAbort, RpcError>,
    },
    TaskCheckRead {
        generation: u64,
        thread_id: String,
        kind: TaskKind,
        id: String,
        request_id: u64,
        result: Result<TaskCheck, String>,
    },
    RecoveryRead {
        generation: u64,
        request_id: u64,
        result: Result<RecoveryView, String>,
    },
    RuntimeResourcesRead {
        generation: u64,
        request_id: u64,
        result: Result<RuntimeResourcesView, String>,
    },
    ConnectionReportRead {
        generation: u64,
        request_id: u64,
        result: Result<ConnectionReport, String>,
    },
    LeafStateRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<LeafStateView, String>,
    },
    BranchEndpointsRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<BranchEndpointsView, String>,
    },
    RequestSnapshotsRead {
        generation: u64,
        request_id: u64,
        result: Result<RequestSnapshotScanView, String>,
    },
    TurnRead {
        generation: u64,
        thread_id: String,
        turn_id: String,
        request_id: u64,
        result: Result<TurnReadView, String>,
    },
    ContinuationPrecheck {
        generation: u64,
        thread_id: String,
        source_turn_id: String,
        request_id: u64,
        result: Result<ContinuationPrecheckView, String>,
    },
    ReasoningRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ReasoningSettings, String>,
    },
    ReasoningSet {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ReasoningReceipt, RpcError>,
    },
    ModelListRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ModelCatalog, RpcError>,
    },
    ThreadModelSet {
        generation: u64,
        thread_id: String,
        provider: String,
        model: String,
        request_id: u64,
        result: Result<ModelSwitchReceipt, RpcError>,
    },
    ThreadModelUpdated {
        generation: u64,
        thread_id: String,
        provider: String,
        model: String,
    },
    CompactPlanRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<CompactionPlan, RpcError>,
    },
    ContextEditRead {
        generation: u64,
        thread_id: String,
        item_id: String,
        request_id: u64,
        result: Result<ContextEditView, String>,
    },
    ContextEdited {
        generation: u64,
        thread_id: String,
        item_id: String,
        request_id: u64,
        result: Result<ContextEditView, RpcError>,
    },
    ToolResultRead {
        generation: u64,
        thread_id: String,
        item_id: String,
        sha256: String,
        cursor: Option<String>,
        request_id: u64,
        result: Result<ToolResultChunk, RpcError>,
    },
    ItemContentRead {
        generation: u64,
        thread_id: String,
        item_id: String,
        part: String,
        sha256: String,
        cursor: Option<String>,
        request_id: u64,
        result: Result<ItemContentChunk, RpcError>,
    },
    ContextRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<ContextSnapshot, String>,
    },
    UsageRead {
        generation: u64,
        thread_id: String,
        view: UsageView,
        request_id: u64,
        result: Result<UsageSnapshot, String>,
    },
    InstructionsRead {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<WorkspaceInstructionsView, String>,
    },
    InstructionsWritten {
        generation: u64,
        thread_id: String,
        request_id: u64,
        result: Result<InstructionsWriteReceipt, RpcError>,
    },
    Skills {
        generation: u64,
        request_id: u64,
        result: Result<skills::Catalog, skills::ReadError>,
    },
    SkillBody {
        generation: u64,
        skill_id: String,
        request_id: u64,
        result: Result<skills::SkillBody, skills::ReadError>,
    },
    SkillEditBody {
        generation: u64,
        skill_id: String,
        request_id: u64,
        result: Result<skills::SkillBody, skills::ReadError>,
    },
    SkillMutated {
        generation: u64,
        request_id: u64,
        kind: skill_write::MutationKind,
        target_id: String,
        result: Result<skill_write::MutationReceipt, RpcError>,
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum CapabilityRpcError {
    Unsupported,
    Failed(String),
}

fn capability_request_error(error: String) -> CapabilityRpcError {
    if error.contains("-32601") {
        CapabilityRpcError::Unsupported
    } else {
        CapabilityRpcError::Failed(error)
    }
}

struct HarnessProcess {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: Receiver<Result<Value, String>>,
    notifications: Receiver<Value>,
    next_id: u64,
    pending_thread_refresh: bool,
    turn_events: VecDeque<TurnStatusEvent>,
    watched_queue_thread: Option<String>,
    queue_refresh_pending: bool,
    watched_queue_request_id: u64,
    pending_queue_event: Option<UiEvent>,
    stream_state: StreamState,
    stream_events: VecDeque<StreamDelta>,
    watched_stream_thread: Option<String>,
    stream_reconcile_pending: bool,
    pending_stream_event: Option<UiEvent>,
    approval_notice_events: VecDeque<ApprovalNotifyEvent>,
    approval_requests: VecDeque<ApprovalRequest>,
    model_updated_events: VecDeque<(String, String, String)>,
    approval_timeout_seconds: f64,
    session_branch_summary_read: bool,
    thread_export: bool,
    session_leaf: bool,
    session_branch_tree: bool,
    session_branch_views: bool,
}

#[derive(Debug)]
struct HarnessLaunch {
    python: OsString,
    workspace: PathBuf,
    env: HashMap<OsString, OsString>,
}

fn env_value<'a>(env: &'a HashMap<OsString, OsString>, key: &str) -> Option<&'a OsStr> {
    env.iter()
        .find(|(candidate, _)| env_key_matches(candidate, key))
        .map(|(_, value)| value.as_os_str())
}

fn env_key_matches(candidate: &OsStr, expected: &str) -> bool {
    #[cfg(windows)]
    {
        candidate.to_string_lossy().eq_ignore_ascii_case(expected)
    }
    #[cfg(not(windows))]
    {
        candidate == expected
    }
}

fn insert_env(env: &mut HashMap<OsString, OsString>, key: &str, value: impl Into<OsString>) {
    env.insert(key.into(), value.into());
}

fn trusted_path_value(value: &OsStr) -> bool {
    let path = PathBuf::from(value);
    !path.as_os_str().is_empty()
        && !path.to_string_lossy().chars().any(char::is_control)
        && path.to_string_lossy().len() <= 32_768
}

fn resolved_search_path(
    value: &OsStr,
    working_directory: &std::path::Path,
    protected_directories: &[&std::path::Path],
) -> Result<OsString, String> {
    if !trusted_path_value(value) {
        return Err("Harness 启动环境不可用".into());
    }
    let working_directory = working_directory
        .canonicalize()
        .map_err(|_| "Harness 启动环境不可用".to_owned())?;
    let protected_directories = protected_directories
        .iter()
        .filter_map(|directory| directory.canonicalize().ok())
        .collect::<Vec<_>>();
    let mut directories = Vec::new();
    for candidate in std::env::split_paths(value) {
        if candidate.as_os_str().is_empty() || !candidate.is_absolute() {
            continue;
        }
        let Ok(resolved) = candidate.canonicalize() else {
            continue;
        };
        if !resolved.is_dir()
            || resolved == working_directory
            || protected_directories
                .iter()
                .any(|directory| resolved.starts_with(directory))
        {
            continue;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if resolved
                .metadata()
                .map(|metadata| metadata.permissions().mode() & 0o022 != 0)
                .unwrap_or(true)
            {
                continue;
            }
        }
        directories.push(resolved);
    }
    if directories.is_empty() {
        return Err("Harness 启动环境不可用".into());
    }
    std::env::join_paths(directories).map_err(|_| "Harness 启动环境不可用".to_owned())
}

fn valid_interpreter_file(path: &std::path::Path) -> bool {
    let Ok(metadata) = path.metadata() else {
        return false;
    };
    if !metadata.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        metadata.permissions().mode() & 0o111 != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

fn resolved_certificate_path(
    value: &OsStr,
    key: &str,
    working_directory: &std::path::Path,
) -> Option<OsString> {
    if !trusted_path_value(value) {
        return None;
    }
    let resolve = |path: PathBuf| {
        if path.is_absolute() {
            path
        } else {
            working_directory.join(path)
        }
    };
    if key == "SSL_CERT_DIR" {
        let mut directories = Vec::new();
        for path in std::env::split_paths(value) {
            if path.as_os_str().is_empty() {
                return None;
            }
            let path = resolve(path);
            if !path.is_dir() {
                return None;
            }
            directories.push(path);
        }
        return std::env::join_paths(directories).ok();
    }
    let path = resolve(PathBuf::from(value));
    let valid = if key == "REQUESTS_CA_BUNDLE" {
        path.is_file() || path.is_dir()
    } else {
        path.is_file()
    };
    valid.then(|| path.into_os_string())
}

fn resolved_directory(
    value: Option<&OsStr>,
    fallback: PathBuf,
    working_directory: &std::path::Path,
    error: &'static str,
) -> Result<PathBuf, String> {
    let path = match value {
        Some(value) if !value.to_string_lossy().trim().is_empty() => PathBuf::from(value),
        Some(_) => return Err(error.into()),
        None => fallback,
    };
    let resolved = if path.is_absolute() {
        path
    } else {
        working_directory.join(path)
    };
    if !resolved.is_dir() {
        return Err(error.into());
    }
    Ok(resolved)
}

fn resolve_configured_path(
    value: &OsStr,
    working_directory: &std::path::Path,
    allow_bare_command: bool,
) -> OsString {
    let path = PathBuf::from(value);
    if allow_bare_command && path.components().count() == 1 && !path.is_absolute() {
        return value.to_os_string();
    }
    if path.is_absolute() {
        path.into_os_string()
    } else {
        working_directory.join(path).into_os_string()
    }
}

fn resolved_python_path(
    value: Option<&OsStr>,
    project_root: &std::path::Path,
    working_directory: &std::path::Path,
) -> Result<OsString, String> {
    let raw = match value {
        Some(value) if !value.to_string_lossy().trim().is_empty() => PathBuf::from(value),
        Some(_) => return Err("Harness 模块目录不可用".into()),
        None => project_root.join("harness/src"),
    };
    let mut resolved = Vec::new();
    for path in std::env::split_paths(&raw) {
        if path.as_os_str().is_empty() {
            return Err("Harness 模块目录不可用".into());
        }
        let path = if path.is_absolute() {
            path
        } else {
            working_directory.join(path)
        };
        if !path.is_dir() {
            return Err("Harness 模块目录不可用".into());
        }
        resolved.push(path);
    }
    std::env::join_paths(resolved).map_err(|_| "Harness 模块目录不可用".to_owned())
}

fn resolved_interpreter(
    value: Option<&OsStr>,
    working_directory: &std::path::Path,
    search_path: &OsStr,
) -> Result<OsString, String> {
    let value = match value {
        Some(value)
            if !value.to_string_lossy().trim().is_empty()
                && value.to_string_lossy().len() <= 1024
                && !value.to_string_lossy().chars().any(char::is_control) =>
        {
            value
        }
        Some(_) => return Err("Harness Python 解释器配置无效".into()),
        None => OsStr::new("python3"),
    };
    let path = PathBuf::from(value);
    if path.components().count() == 1 && !path.is_absolute() {
        for directory in std::env::split_paths(search_path) {
            let candidates = vec![directory.join(value)];
            #[cfg(windows)]
            if Path::new(value).extension().is_none() {
                if value.eq_ignore_ascii_case(OsStr::new("python3")) {
                    candidates.push(directory.join("python.exe"));
                }
                candidates.push(directory.join(format!("{}.exe", value.to_string_lossy())));
            }
            for candidate in candidates {
                if valid_interpreter_file(&candidate) {
                    return candidate
                        .canonicalize()
                        .map(PathBuf::into_os_string)
                        .map_err(|_| "Harness Python 解释器不可用".to_owned());
                }
            }
        }
        return Err("Harness Python 解释器不可用".into());
    }
    let resolved = if path.is_absolute() {
        path
    } else {
        working_directory.join(path)
    };
    if !valid_interpreter_file(&resolved) {
        return Err("Harness Python 解释器不可用".into());
    }
    resolved
        .canonicalize()
        .map(PathBuf::into_os_string)
        .map_err(|_| "Harness Python 解释器不可用".to_owned())
}

fn build_harness_launch(
    source_env: &HashMap<OsString, OsString>,
    project_root: PathBuf,
    working_directory: PathBuf,
) -> Result<HarnessLaunch, String> {
    let workspace = resolved_directory(
        env_value(source_env, "BOSS_HARNESS_WORKSPACE"),
        project_root.clone(),
        &working_directory,
        "Harness 工作目录不可用",
    )?;
    let source_path =
        env_value(source_env, "PATH").ok_or_else(|| "Harness 启动环境不可用".to_owned())?;
    let path = resolved_search_path(
        source_path,
        &working_directory,
        &[&project_root, &workspace],
    )?;

    let python = resolved_interpreter(
        env_value(source_env, "BOSS_HARNESS_PYTHON"),
        &working_directory,
        &path,
    )?;
    let python_path = resolved_python_path(
        env_value(source_env, "BOSS_HARNESS_PYTHONPATH"),
        &project_root,
        &working_directory,
    )?;
    let python_path_value = python_path;
    if !trusted_path_value(&python_path_value) {
        return Err("Harness 模块目录不可用".into());
    }
    let mut child_env = HashMap::new();
    insert_env(&mut child_env, "PATH", path);
    insert_env(&mut child_env, "PYTHONPATH", python_path_value);
    insert_env(&mut child_env, "PYTHONUNBUFFERED", "1");
    insert_env(&mut child_env, "PYTHONIOENCODING", "utf-8");

    #[cfg(unix)]
    for key in [
        "HOME", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL", "LC_CTYPE",
    ] {
        if let Some(value) = env_value(source_env, key).filter(|value| trusted_path_value(value)) {
            insert_env(&mut child_env, key, value.to_os_string());
        }
    }
    #[cfg(windows)]
    {
        let system_root = env_value(source_env, "SYSTEMROOT")
            .filter(|value| trusted_path_value(value) && Path::new(value).is_dir())
            .ok_or_else(|| "Harness 启动环境不可用".to_owned())?;
        insert_env(&mut child_env, "SYSTEMROOT", system_root.to_os_string());
    }
    #[cfg(windows)]
    for key in [
        "WINDIR",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "TEMP",
        "TMP",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
    ] {
        if let Some(value) = env_value(source_env, key).filter(|value| trusted_path_value(value)) {
            insert_env(&mut child_env, key, value.to_os_string());
        }
    }
    for key in [
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
    ] {
        if let Some(value) = env_value(source_env, key)
            .and_then(|value| resolved_certificate_path(value, key, &working_directory))
        {
            insert_env(&mut child_env, key, value);
        }
    }
    for key in [
        "BOSS_HARNESS_DIR",
        "BOSS_CLI_HARNESS_DIR",
        "BOSS_CLI_BIN",
        "BOSS_CLI_DATA_DIR",
    ] {
        if let Some(value) = env_value(source_env, key)
            .filter(|value| !value.to_string_lossy().trim().is_empty() && trusted_path_value(value))
        {
            insert_env(
                &mut child_env,
                key,
                resolve_configured_path(value, &working_directory, key == "BOSS_CLI_BIN"),
            );
        }
    }

    Ok(HarnessLaunch {
        python,
        workspace,
        env: child_env,
    })
}

impl HarnessProcess {
    fn spawn() -> Result<Self, String> {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .ok_or_else(|| "无法定位项目目录".to_owned())?
            .to_path_buf();
        let working_directory =
            std::env::current_dir().map_err(|_| "Harness 启动环境不可用".to_owned())?;
        let source_env = std::env::vars_os().collect::<HashMap<_, _>>();
        let launch = build_harness_launch(&source_env, project_root, working_directory)?;
        let mut command = Command::new(launch.python);
        command
            .args([
                "-m",
                "boss_harness",
                "--listen",
                "stdio://",
                "--provider",
                "none",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .current_dir(launch.workspace)
            .env_clear()
            .envs(launch.env);
        let child = command
            .spawn()
            .map_err(|_| "启动 Harness 失败".to_owned())?;
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, notification_receiver) =
            mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        let mut process = Self {
            child,
            stdin: None,
            stdout: receiver,
            notifications: notification_receiver,
            next_id: 1,
            pending_thread_refresh: false,
            turn_events: VecDeque::new(),
            watched_queue_thread: None,
            queue_refresh_pending: false,
            watched_queue_request_id: 0,
            pending_queue_event: None,
            stream_state: StreamState::default(),
            stream_events: VecDeque::new(),
            watched_stream_thread: None,
            stream_reconcile_pending: false,
            pending_stream_event: None,
            approval_notice_events: VecDeque::new(),
            approval_requests: VecDeque::new(),
            model_updated_events: VecDeque::new(),
            approval_timeout_seconds: approval_desk::DEFAULT_APPROVAL_TIMEOUT_SECONDS,
            session_branch_summary_read: false,
            thread_export: false,
            session_leaf: false,
            session_branch_tree: false,
            session_branch_views: false,
        };
        let stdin = process
            .child
            .stdin
            .take()
            .ok_or_else(|| "Harness stdin 不可用".to_owned())?;
        let stdout = process
            .child
            .stdout
            .take()
            .ok_or_else(|| "Harness stdout 不可用".to_owned())?;
        let stderr = process
            .child
            .stderr
            .take()
            .ok_or_else(|| "Harness stderr 不可用".to_owned())?;
        process.stdin = Some(stdin);
        thread::Builder::new()
            .name("harness-rpc-reader".into())
            .spawn(move || read_frames(stdout, sender, notification_sender))
            .map_err(|error| format!("启动 RPC 读取线程失败：{error}"))?;
        thread::Builder::new()
            .name("harness-stderr-drain".into())
            .spawn(move || drain_stderr(stderr))
            .map_err(|error| format!("启动诊断读取线程失败：{error}"))?;
        Ok(process)
    }

    fn send(&mut self, frame: &Value) -> Result<(), String> {
        let mut encoded = serde_json::to_vec(frame).map_err(|_| "RPC 请求无法编码".to_owned())?;
        encoded.push(b'\n');
        if encoded.len() > MAX_FRAME_BYTES {
            return Err("RPC 请求超过 8 MiB 帧上限".into());
        }
        let stdin = self
            .stdin
            .as_mut()
            .ok_or_else(|| "Harness stdin 已关闭".to_owned())?;
        stdin
            .write_all(&encoded)
            .and_then(|_| stdin.flush())
            .map_err(|error| format!("写入 Harness RPC 失败：{error}"))
    }

    fn request(&mut self, method: &str, params: Value) -> Result<Value, String> {
        self.request_with_timeout(method, params, REQUEST_TIMEOUT)
    }

    fn request_with_timeout(
        &mut self,
        method: &str,
        params: Value,
        timeout: Duration,
    ) -> Result<Value, String> {
        self.optional_request(method, params, timeout)?
            .ok_or_else(|| format!("Harness {method} 请求失败（-32601）"))
    }

    fn optional_request(
        &mut self,
        method: &str,
        params: Value,
        timeout: Duration,
    ) -> Result<Option<Value>, String> {
        let id = self.next_id;
        self.next_id += 1;
        self.send(&json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}))?;
        let deadline = Instant::now() + timeout;
        let frame = loop {
            self.collect_notifications()?;
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(format!("等待 Harness {method} 响应超时"));
            }
            match self
                .stdout
                .recv_timeout(remaining.min(Duration::from_millis(10)))
            {
                Ok(Ok(frame)) if frame.get("id").and_then(Value::as_u64) == Some(id) => {
                    break frame;
                }
                Ok(Ok(_)) => {
                    return Err("Harness 返回与当前请求不匹配的 JSON-RPC 帧".into());
                }
                Ok(Err(error)) => return Err(error),
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                Err(mpsc::RecvTimeoutError::Disconnected) => {
                    return Err("Harness RPC 响应通道已关闭".into());
                }
            }
        };
        match response_result(frame, id) {
            Ok(result) => Ok(Some(result)),
            Err(error) if error.is_method_not_found() => Ok(None),
            Err(error) => Err(error.message),
        }
    }

    fn request_with_error(
        &mut self,
        method: &str,
        params: Value,
        timeout: Duration,
    ) -> Result<Value, RpcError> {
        let id = self.next_id;
        self.next_id += 1;
        self.send(&json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}))?;
        let deadline = Instant::now() + timeout;
        let frame = loop {
            self.collect_notifications()?;
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(RpcError::message(&format!(
                    "等待 Harness {method} 响应超时"
                )));
            }
            match self
                .stdout
                .recv_timeout(remaining.min(Duration::from_millis(10)))
            {
                Ok(Ok(frame)) if frame.get("id").and_then(Value::as_u64) == Some(id) => {
                    break frame;
                }
                Ok(Ok(_)) => {
                    return Err(RpcError::message(
                        "Harness 返回与当前请求不匹配的 JSON-RPC 帧",
                    ));
                }
                Ok(Err(error)) => return Err(RpcError::message(&error)),
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                Err(mpsc::RecvTimeoutError::Disconnected) => {
                    return Err(RpcError::message("Harness RPC 响应通道已关闭"));
                }
            }
        };
        response_result(frame, id)
    }

    fn notify(&mut self, method: &str, params: Value) -> Result<(), String> {
        self.send(&json!({"jsonrpc":"2.0", "method":method, "params":params}))
    }

    fn connect(&mut self, archived: bool) -> Result<ThreadPageRows, ThreadListError> {
        let initialize = self
            .request(
                "initialize",
                json!({
                    "protocolVersion":"0.2.0",
                    "clientInfo":{"name":"boss-harness-native","version":env!("CARGO_PKG_VERSION")},
                    "capabilities":{"experimentalApi":false,"bidirectionalRequests":true}
                }),
            )
            .map_err(ThreadListError::Connection)?;
        if initialize["serverName"] != "boss-harness" || initialize["protocolVersion"] != "0.2.0" {
            return Err(ThreadListError::Connection(
                "Harness 身份或协议版本不匹配".into(),
            ));
        }
        self.approval_timeout_seconds = parse_approval_timeout(&initialize);
        self.session_branch_summary_read =
            initialize["capabilities"]["sessionBranchSummaryRead"] == true;
        self.thread_export = initialize["capabilities"]["threadExport"] == true;
        self.session_leaf = initialize["capabilities"]["sessionLeaf"] == true;
        self.session_branch_tree = initialize["capabilities"]["sessionBranchTree"] == true;
        self.session_branch_views = initialize["capabilities"]["sessionBranchViews"] == true;
        self.notify("initialized", json!({}))
            .map_err(ThreadListError::Connection)?;
        self.list_threads_page(archived, None)
    }

    fn respond_approval(&mut self, approval_id: &str, approved: bool) -> Result<Value, RpcError> {
        self.request_with_error(
            "approval/respond",
            approval_respond_params(approval_id, approved),
            Duration::from_secs_f64(self.approval_timeout_seconds),
        )
    }

    fn list_threads_page(
        &mut self,
        archived: bool,
        cursor: Option<&str>,
    ) -> Result<ThreadPageRows, ThreadListError> {
        let mut params = json!({"limit":THREAD_PAGE_LIMIT, "archived":archived});
        if let Some(cursor) = cursor {
            params["cursor"] = Value::String(cursor.to_owned());
        }
        let response = self
            .request("thread/list", params)
            .map_err(ThreadListError::Connection)?;
        parse_thread_list_page(&response).map_err(ThreadListError::InvalidPage)
    }

    fn create_thread(&mut self) -> Result<ThreadRow, RpcError> {
        let response = self.request_with_error(
            "thread/start",
            thread_start_params(NEW_THREAD_TITLE),
            REQUEST_TIMEOUT,
        )?;
        parse_thread_start_response(&response).map_err(RpcError::from)
    }

    fn archive_thread(&mut self, thread_id: &str) -> Result<ThreadRow, RpcError> {
        let response = self.request_with_error(
            "thread/archive",
            thread_archive_params(thread_id),
            REQUEST_TIMEOUT,
        )?;
        parse_thread_archive_response(&response, true)
    }

    fn unarchive_thread(&mut self, thread_id: &str) -> Result<ThreadRow, RpcError> {
        let response = self.request_with_error(
            "thread/unarchive",
            thread_archive_params(thread_id),
            REQUEST_TIMEOUT,
        )?;
        parse_thread_unarchive_response(&response, false)
    }

    fn rename_thread(&mut self, thread_id: &str, name: &str) -> Result<ThreadRow, RpcError> {
        let response = self.request_with_error(
            "thread/name/set",
            thread_rename_params(thread_id, name),
            REQUEST_TIMEOUT,
        )?;
        parse_thread_rename_response(&response)
    }

    fn search_threads(
        &mut self,
        query: &str,
        include_archived: bool,
    ) -> Result<SearchResults, RpcError> {
        let response = self.request_with_error(
            "thread/search",
            thread_search_params(query, include_archived),
            SEARCH_TIMEOUT,
        )?;
        parse_thread_search(&response).map_err(RpcError::from)
    }

    fn read_queue(&mut self, thread_id: &str) -> Result<QueueSnapshot, String> {
        let response = self.request("queue/list", json!({"threadId":thread_id}))?;
        parse_queue_snapshot(&response)
    }

    fn remove_queue(&mut self, thread_id: &str, queue_id: &str) -> Result<QueueRemoval, RpcError> {
        let response = self.request_with_error(
            "queue/remove",
            queue_remove_params(thread_id, queue_id),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_remove_response(&response, queue_id)
    }

    fn get_queue(&mut self, thread_id: &str, queue_id: &str) -> Result<QueueItemDetail, RpcError> {
        let response = self.request_with_error(
            "queue/get",
            queue_get_params(thread_id, queue_id),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_get_response(&response, queue_id)
    }

    fn add_queue(
        &mut self,
        thread_id: &str,
        input: &str,
        client_user_message_id: &str,
        skill_ids: &[String],
        auto_compaction: Option<CompactionOverride>,
    ) -> Result<QueueAddition, RpcError> {
        let response = self.request_with_error(
            "queue/add",
            queue_add_params(
                thread_id,
                input,
                client_user_message_id,
                skill_ids,
                auto_compaction,
            ),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_add_response(&response, input, client_user_message_id)
    }

    fn add_queue_for_retry(
        &mut self,
        thread_id: &str,
        input: &str,
        client_user_message_id: &str,
        skill_ids: &[String],
        auto_compaction: Option<&Value>,
    ) -> Result<queue_retry::QueueRetryAddition, RpcError> {
        let response = self.request_with_error(
            "queue/add",
            queue_retry_add_params(
                thread_id,
                input,
                client_user_message_id,
                skill_ids,
                auto_compaction,
            ),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_retry_add_response(&response, input, client_user_message_id)
    }

    fn update_queue(
        &mut self,
        thread_id: &str,
        queue_id: &str,
        input: &str,
    ) -> Result<QueueUpdateReceipt, RpcError> {
        let response = self.request_with_error(
            "queue/update",
            queue_update_params(thread_id, queue_id, input),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_update_response(&response, queue_id, input)
    }

    fn get_queue_for_steer(
        &mut self,
        thread_id: &str,
        queue_id: &str,
    ) -> Result<QueueSteerSource, RpcError> {
        let response = self.request_with_error(
            "queue/get",
            queue_get_params(thread_id, queue_id),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_steer_source_response(&response, queue_id)
    }

    fn steer_queue(
        &mut self,
        thread_id: &str,
        queue_id: &str,
        expected_turn_id: &str,
        input: &str,
    ) -> Result<QueueSteerReceipt, RpcError> {
        let response = self.request_with_error(
            "queue/steer",
            queue_steer_params(thread_id, queue_id, expected_turn_id),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_steer_response(&response, queue_id, expected_turn_id, input)
    }

    fn get_queue_for_retry(
        &mut self,
        thread_id: &str,
        queue_id: &str,
    ) -> Result<QueueRetrySource, RpcError> {
        let response = self.request_with_error(
            "queue/get",
            queue_get_params(thread_id, queue_id),
            REQUEST_TIMEOUT,
        )?;
        parse_queue_retry_source_response(&response, queue_id)
    }

    fn read_approvals(&mut self, thread_id: &str) -> Result<ApprovalList, String> {
        match self.optional_request(
            "approval/list",
            approval_list_params(thread_id),
            REQUEST_TIMEOUT,
        )? {
            Some(response) => parse_approval_list(&response),
            None => Err("当前内核不支持审批列表".to_owned()),
        }
    }

    fn read_skills(&mut self) -> Result<skills::Catalog, skills::ReadError> {
        let response = self
            .optional_request("skills/list", json!({}), REQUEST_TIMEOUT)
            .map_err(|_| skills::ReadError::Failed)?
            .ok_or(skills::ReadError::Unsupported)?;
        skills::parse_catalog(&response).ok_or(skills::ReadError::Failed)
    }

    fn read_skill_body(&mut self, skill_id: &str) -> Result<skills::SkillBody, skills::ReadError> {
        let response = self
            .optional_request("skills/read", json!({"id": skill_id}), REQUEST_TIMEOUT)
            .map_err(|_| skills::ReadError::Failed)?
            .ok_or(skills::ReadError::Unsupported)?;
        skills::parse_skill_read(&response, skill_id).ok_or(skills::ReadError::Failed)
    }

    fn mutate_skill(
        &mut self,
        kind: skill_write::MutationKind,
        target_id: &str,
        method: &str,
        params: Value,
    ) -> Result<skill_write::MutationReceipt, RpcError> {
        let response = self.request_with_error(method, params, REQUEST_TIMEOUT)?;
        skill_write::parse_mutation_response(kind, target_id, &response)
    }

    fn read_capabilities(
        &mut self,
    ) -> (
        Result<ConfigSummary, CapabilityRpcError>,
        Result<Vec<ToolSummary>, CapabilityRpcError>,
    ) {
        let config = self
            .request("config/read", json!({}))
            .map_err(capability_request_error)
            .and_then(|response| parse_config(&response).map_err(CapabilityRpcError::Failed));
        let tools = self
            .request("tool/list", json!({}))
            .map_err(capability_request_error)
            .and_then(|response| parse_tools(&response).map_err(CapabilityRpcError::Failed));
        (config, tools)
    }

    fn read_reasoning(&mut self, thread_id: &str) -> Result<ReasoningSettings, String> {
        let response = self
            .request("thread/reasoning/read", reasoning_read_params(thread_id))
            .map_err(|_| REASONING_READ_FAILED.to_owned())?;
        parse_reasoning_read(&response, thread_id)
    }

    fn set_reasoning(
        &mut self,
        thread_id: &str,
        effort: Option<&str>,
    ) -> Result<ReasoningReceipt, RpcError> {
        let response = self.request_with_error(
            "thread/reasoning/set",
            reasoning_set_params(thread_id, effort),
            REQUEST_TIMEOUT,
        )?;
        parse_reasoning_set_response(&response, thread_id, effort).map_err(RpcError::from)
    }

    fn read_model_list(&mut self) -> Result<ModelCatalog, RpcError> {
        let response =
            self.request_with_error("model/list", model_list_params(), REQUEST_TIMEOUT)?;
        parse_model_list(&response).map_err(RpcError::from)
    }

    fn set_thread_model(
        &mut self,
        thread_id: &str,
        provider: &str,
        model: &str,
    ) -> Result<ModelSwitchReceipt, RpcError> {
        let response = self.request_with_error(
            "thread/model/set",
            thread_model_set_params(thread_id, provider, model),
            REQUEST_TIMEOUT,
        )?;
        parse_thread_model_set_response(&response, thread_id, provider, model)
            .map_err(RpcError::from)
    }

    fn read_compact_plan(&mut self, thread_id: &str) -> Result<CompactionPlan, RpcError> {
        let response = self.request_with_error(
            "context/compact/plan",
            compact_plan_params(thread_id),
            REQUEST_TIMEOUT,
        )?;
        parse_compact_plan(&response, thread_id)
            .map_err(|message| RpcError::message(message.as_str()))
    }

    fn read_context_edit(
        &mut self,
        thread_id: &str,
        item_id: &str,
    ) -> Result<ContextEditView, String> {
        let response = self
            .request_with_error(
                "context/edit/read",
                context_edit_read_params(thread_id, item_id),
                REQUEST_TIMEOUT,
            )
            .map_err(|_| CONTEXT_EDIT_READ_FAILED.to_owned())?;
        parse_context_edit_response(&response, thread_id, item_id)
    }

    fn submit_context_edit(
        &mut self,
        thread_id: &str,
        item_id: &str,
        source_digest: &str,
        replacement_text: Option<&str>,
    ) -> Result<ContextEditView, RpcError> {
        let response = self.request_with_error(
            "context/edit",
            context_edit_params(thread_id, item_id, source_digest, replacement_text),
            REQUEST_TIMEOUT,
        )?;
        parse_context_edit_response(&response, thread_id, item_id).map_err(RpcError::from)
    }

    fn read_tool_result(
        &mut self,
        reference: &ToolResultReference,
        cursor: Option<&str>,
    ) -> Result<ToolResultChunk, RpcError> {
        let response = self
            .request_with_error(
                "thread/item/result/read",
                tool_result_chunk_params(reference, cursor),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| RpcError::message(tool_result_chunk_error_text(&error)))?;
        parse_tool_result_chunk(&response, reference, cursor).map_err(RpcError::from)
    }

    fn read_item_content(
        &mut self,
        reference: &ItemContentReference,
        cursor: Option<&str>,
    ) -> Result<ItemContentChunk, RpcError> {
        let response = self
            .request_with_error(
                "thread/item/content/read",
                item_content_chunk_params(reference, cursor),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| RpcError::message(item_content_chunk_error_text(&error)))?;
        parse_item_content_chunk(&response, reference, cursor).map_err(RpcError::from)
    }

    fn read_context(&mut self, thread_id: &str) -> Result<ContextSnapshot, String> {
        let response = self
            .request_with_error(
                "context/read",
                json!({ "threadId": thread_id }),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| context_unavailable_text(error.code).to_owned())?;
        parse_context_read(&response, thread_id)
    }

    fn read_export_preview(
        &mut self,
        thread_id: &str,
        request: ExportRequest,
    ) -> Result<ExportPreview, RpcError> {
        let response = self.request_with_error(
            "thread/export",
            export_request_params(thread_id, request),
            REQUEST_TIMEOUT,
        )?;
        parse_export_response(&response, thread_id, request)
            .map_err(|message| RpcError::message(message.as_str()))
    }

    fn read_compaction_job(&mut self, job_id: &str) -> Result<CompactionJob, String> {
        let response = self
            .request_with_error(
                "context/compact/read",
                compaction_job_read_params(job_id),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| compaction_job_error_text(&error).to_owned())?;
        parse_compaction_job(&response, job_id)
    }

    fn start_compaction(
        &mut self,
        thread_id: &str,
        through_turn_id: &str,
        source_digest: &str,
        prior_job_id: Option<&str>,
    ) -> Result<CompactionStart, RpcError> {
        let response = self.request_with_error(
            "context/compact/start",
            compaction_start_params(thread_id, through_turn_id, source_digest),
            REQUEST_TIMEOUT,
        )?;
        parse_compaction_start(
            &response,
            thread_id,
            through_turn_id,
            source_digest,
            prior_job_id,
        )
        .map_err(RpcError::from)
    }

    fn abort_compaction(
        &mut self,
        job_id: &str,
        thread_id: &str,
        source_digest: &str,
    ) -> Result<CompactionAbort, RpcError> {
        let response = self.request_with_error(
            "context/compact/abort",
            compaction_abort_params(job_id),
            REQUEST_TIMEOUT,
        )?;
        parse_compaction_abort(&response, job_id, thread_id, source_digest).map_err(RpcError::from)
    }

    fn read_task_check(
        &mut self,
        thread_id: &str,
        kind: TaskKind,
        id: &str,
    ) -> Result<TaskCheck, String> {
        let response = self
            .request_with_error(
                "task/read",
                task_read_params(thread_id, kind, id),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| task_check_error_text(&error).to_owned())?;
        parse_task_check(&response, thread_id, kind, id)
    }

    fn read_recovery(&mut self) -> Result<RecoveryView, String> {
        let response = self
            .request_with_error("recovery/list", json!({}), REQUEST_TIMEOUT)
            .map_err(|error| recovery_error_text(&error).to_owned())?;
        parse_recovery_list(&response)
    }

    fn read_runtime_resources(&mut self) -> Result<RuntimeResourcesView, String> {
        let response = self
            .request_with_error("runtime/resources/read", json!({}), REQUEST_TIMEOUT)
            .map_err(|error| resources_error_text(&error).to_owned())?;
        parse_runtime_resources(&response)
    }

    fn read_connection_report(&mut self) -> Result<ConnectionReport, String> {
        let response = self
            .request_with_error("connection/read", json!({}), REQUEST_TIMEOUT)
            .map_err(|error| connection_error_text(&error).to_owned())?;
        parse_connection_report(&response)
    }

    fn read_turn(&mut self, thread_id: &str, turn_id: &str) -> Result<TurnReadView, String> {
        let response = self
            .request_with_error(
                "turn/read",
                turn_read_params(thread_id, turn_id),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| turn_read_error_text(&error).to_owned())?;
        parse_turn_read(&response, thread_id, turn_id)
    }

    fn read_continuation_precheck(
        &mut self,
        thread_id: &str,
        source_turn_id: &str,
    ) -> Result<ContinuationPrecheckView, String> {
        let response = self
            .request_with_error(
                "turn/continuation/read",
                continuation_read_params(thread_id, source_turn_id),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| continuation_error_text(&error).to_owned())?;
        parse_continuation_read(&response, thread_id, source_turn_id)
    }

    fn read_request_snapshots(&mut self) -> Result<RequestSnapshotScanView, String> {
        let response = self
            .request_with_error("storage/requestSnapshots/read", json!({}), REQUEST_TIMEOUT)
            .map_err(|error| snapshot_error_text(&error).to_owned())?;
        parse_request_snapshot_scan(&response)
    }

    fn read_leaf_state(&mut self, thread_id: &str) -> Result<LeafStateView, String> {
        let response = self
            .request_with_error(
                "thread/leaf/read",
                json!({"threadId": thread_id}),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| leaf_error_text(&error).to_owned())?;
        parse_leaf_state(&response, thread_id)
    }

    fn read_branch_endpoints(&mut self, thread_id: &str) -> Result<BranchEndpointsView, String> {
        for attempt in 0..=1 {
            let mut accumulator = BranchEndpointAccumulator::new();
            let mut cursor: Option<String> = None;
            let mut seen_cursors: Vec<String> = Vec::new();
            let drifted = 'pages: loop {
                let response = self
                    .request_with_error(
                        "thread/branches/list",
                        branch_endpoint_params(thread_id, cursor.as_deref()),
                        REQUEST_TIMEOUT,
                    )
                    .map_err(|error| branches_error_text(&error).to_owned())?;
                let page =
                    parse_branch_endpoint_page(&response, thread_id).map_err(str::to_owned)?;
                let next_cursor = page.next_cursor.clone();
                if let Err(error) = accumulator.push_page(page) {
                    if error == BRANCHES_LEAF_DRIFT {
                        break 'pages true;
                    }
                    return Err(error.to_owned());
                }
                let Some(next) = next_cursor else {
                    return Ok(accumulator.finish(false));
                };
                if !branch_cursor_accepts(&next, cursor.as_deref(), &seen_cursors) {
                    return Err(branch_endpoints::BRANCHES_CURSOR_INVALID.to_owned());
                }
                if accumulator.pages() >= branch_endpoints::MAX_PAGES {
                    return Ok(accumulator.finish(true));
                }
                seen_cursors.push(next.clone());
                cursor = Some(next);
            };
            if drifted && attempt == 1 {
                return Err(BRANCHES_LEAF_DRIFT.to_owned());
            }
        }
        Err(BRANCHES_LEAF_DRIFT.to_owned())
    }

    fn read_usage(&mut self, thread_id: &str, view: UsageView) -> Result<UsageSnapshot, String> {
        let mut accumulator = UsageAccumulator::new(thread_id, view);
        let mut cursor: Option<String> = None;
        for _ in 0..usage::USAGE_MAX_PAGES {
            let response = self
                .request_with_error(
                    usage::USAGE_PAGE_METHOD,
                    usage_page_params(thread_id, view, cursor.as_deref()),
                    REQUEST_TIMEOUT,
                )
                .map_err(|error| usage_error_text(error.code).to_owned())?;
            cursor = accumulator.push_page(&response)?;
            if cursor.is_none() {
                return accumulator.finish(false);
            }
        }
        let _ = cursor;
        accumulator.finish(true)
    }

    fn read_instructions(&mut self) -> Result<WorkspaceInstructionsView, String> {
        let response = self
            .request_with_error("context/instructions/read", json!({}), REQUEST_TIMEOUT)
            .map_err(|error| instructions_error_text(error.code).to_owned())?;
        parse_instructions_read(&response)
    }

    fn read_branch_summary(
        &mut self,
        thread_id: &str,
        entry_id: &str,
    ) -> Result<BranchSummaryBody, String> {
        let response = self
            .request_with_error(
                "thread/branchSummary/read",
                branch_summary_read_params(thread_id, entry_id),
                REQUEST_TIMEOUT,
            )
            .map_err(|error| branch_summary_error_text(&error).to_owned())?;
        parse_branch_summary_read(&response, thread_id, entry_id)
    }

    fn write_instructions(
        &mut self,
        content: &str,
        expected_digest: Option<&str>,
    ) -> Result<InstructionsWriteReceipt, RpcError> {
        let response = self.request_with_error(
            "context/instructions/write",
            instructions_write_params(content, expected_digest),
            REQUEST_TIMEOUT,
        )?;
        parse_instructions_write_response(&response, content)
    }

    fn read_thread(&mut self, thread_id: &str) -> Result<ThreadDetail, String> {
        let response = self.request(
            "thread/read",
            json!({"threadId":thread_id,"excludeTurns":true,"snapshot":true}),
        )?;
        let (title, snapshot_id, item_count) = parse_snapshot_header(&response, thread_id)?;
        let (provider, model) = parse_current_thread_model(&response, thread_id)?;
        let page = self.read_thread_page(thread_id, &snapshot_id, None)?;
        let mut detail = ThreadDetail {
            id: thread_id.to_owned(),
            title,
            provider,
            model,
            items: Vec::new(),
            truncated: false,
            snapshot_id,
            item_count,
            loaded_item_count: 0,
            next_cursor: None,
            seen_item_ids: std::collections::HashSet::new(),
            seen_cursors: std::collections::HashSet::new(),
        };
        append_thread_page(&mut detail, page)?;
        Ok(detail)
    }

    fn read_thread_page(
        &mut self,
        thread_id: &str,
        snapshot_id: &str,
        cursor: Option<&str>,
    ) -> Result<ThreadPage, String> {
        let mut params = json!({
            "threadId":thread_id,
            "snapshotId":snapshot_id,
            "limit":DETAIL_PAGE_SIZE,
        });
        if let Some(cursor) = cursor {
            params["cursor"] = Value::String(cursor.to_owned());
        }
        let response = self.request("thread/items/list", params)?;
        parse_thread_page(&response, thread_id)
    }

    fn collect_notifications(&mut self) -> Result<(), String> {
        loop {
            match self.notifications.try_recv() {
                Ok(frame) if is_server_request(&frame) => {
                    let method = frame.get("method").and_then(Value::as_str);
                    if method == Some("item/tool/requestApproval") {
                        if let Some(request) = parse_approval_request(&frame) {
                            self.approval_requests.push_back(request);
                        }
                    } else if let Some(reply) = server_request_not_found_reply(&frame) {
                        self.send(&reply)?;
                    }
                }
                Ok(frame) => {
                    let method = frame.get("method").and_then(Value::as_str);
                    if matches!(
                        method,
                        Some(
                            "thread/created"
                                | "thread/updated"
                                | "thread/renamed"
                                | "thread/archived"
                                | "thread/deleted"
                                | "thread/unarchived"
                        )
                    ) {
                        self.pending_thread_refresh = true;
                    }
                    if let Some(thread_id) = parse_queue_updated_notification(&frame) {
                        if self.watched_queue_thread.as_deref() == Some(thread_id.as_str()) {
                            self.queue_refresh_pending = true;
                        }
                    }
                    if matches!(
                        method,
                        Some(
                            "turn/started" | "turn/completed" | "thread/updated" | "session/error"
                        )
                    ) {
                        if let Some(event) = parse_turn_status_notification(&frame) {
                            if self.stream_state.wants_reconcile(
                                self.watched_stream_thread.as_deref(),
                                &event.thread_id,
                                !matches!(event.status, TurnStatus::Running),
                                false,
                            ) {
                                self.stream_reconcile_pending = true;
                            }
                            enqueue_turn_event(&mut self.turn_events, event);
                        }
                    }
                    if method == Some("thread/model/updated") {
                        if let Some(event) = parse_thread_model_updated(&frame) {
                            if !self.model_updated_events.contains(&event) {
                                self.model_updated_events.push_back(event);
                            }
                        }
                    }
                    if method == Some("approval/requested") {
                        if let Some(notice) = parse_approval_requested(&frame) {
                            self.approval_notice_events
                                .push_back(ApprovalNotifyEvent::Requested(Box::new(notice)));
                        }
                    }
                    if method == Some("approval/decided") {
                        if let Some(approval_id) = parse_approval_decided(&frame) {
                            self.approval_notice_events
                                .push_back(ApprovalNotifyEvent::Decided(approval_id));
                        }
                    }
                    if matches!(method, Some("agentMessage/delta" | "item/completed")) {
                        if let Some(delta) = self.stream_state.apply_notification(&frame) {
                            if self.stream_state.wants_reconcile(
                                self.watched_stream_thread.as_deref(),
                                &delta.thread_id,
                                false,
                                delta.completed,
                            ) {
                                self.stream_reconcile_pending = true;
                            }
                            enqueue_stream_delta(&mut self.stream_events, delta);
                        }
                    }
                    if method == Some("thread/deleted") || method == Some("thread/archived") {
                        if let Some(thread_id) = frame
                            .get("params")
                            .and_then(Value::as_object)
                            .and_then(|params| params.get("threadId"))
                            .and_then(Value::as_str)
                            .filter(|value| valid_display_text(value, 200, false))
                        {
                            self.stream_state.remove_thread(&thread_id);
                        }
                    }
                }
                Err(mpsc::TryRecvError::Empty) => return Ok(()),
                Err(mpsc::TryRecvError::Disconnected) => {
                    return Err("Harness RPC 通知通道已关闭".into());
                }
            }
        }
    }

    fn drain_notifications(&mut self) -> Result<bool, String> {
        self.collect_notifications()?;
        let refresh_threads = self.pending_thread_refresh;
        self.pending_thread_refresh = false;
        Ok(refresh_threads)
    }

    fn watch_queue(&mut self, thread_id: Option<String>, request_id: u64) {
        self.watched_queue_thread = thread_id;
        self.watched_queue_request_id = request_id;
        self.queue_refresh_pending = false;
        self.pending_queue_event = None;
    }

    fn stop(&mut self) {
        let _ = self.request_with_timeout("shutdown", json!({}), SHUTDOWN_TIMEOUT);
        self.stdin.take();
        let deadline = Instant::now() + Duration::from_secs(1);
        while Instant::now() < deadline {
            if self.child.try_wait().ok().flatten().is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(40));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for HarnessProcess {
    fn drop(&mut self) {
        self.stdin.take();
        if self.child.try_wait().ok().flatten().is_none() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

fn parse_thread_list_page(response: &Value) -> Result<ThreadPageRows, String> {
    let rows = response
        .get("threads")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness thread/list 响应缺少会话列表".to_owned())?;
    if rows.len() > THREAD_PAGE_LIMIT {
        return Err("Harness thread/list 响应超过请求数量".into());
    }
    let next_cursor = match response.get("nextCursor") {
        None | Some(Value::Null) => None,
        Some(Value::String(cursor))
            if !cursor.is_empty() && cursor.chars().count() <= MAX_CURSOR_CHARS =>
        {
            Some(cursor.to_owned())
        }
        _ => return Err("Harness thread/list 返回无效分页游标".into()),
    };
    if rows.is_empty() && next_cursor.is_some() {
        return Err("Harness thread/list 返回空页但仍有分页游标".into());
    }
    let mut ids = HashSet::new();
    let mut projected = Vec::with_capacity(rows.len());
    for row in rows {
        let id = row
            .get("id")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 200, false))
            .ok_or_else(|| "Harness thread/list 返回无效会话标识".to_owned())?;
        if !ids.insert(id.to_owned()) {
            return Err("Harness thread/list 返回重复会话标识".to_owned());
        }
        let title = row
            .get("title")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 500, true))
            .ok_or_else(|| "Harness thread/list 返回无效会话标题".to_owned())?;
        projected.push(ThreadRow {
            id: id.to_owned(),
            title: title.to_owned(),
        });
    }
    Ok(ThreadPageRows {
        raw_count: projected.len(),
        rows: projected,
        next_cursor,
    })
}

fn replace_thread_rows(list: &mut ThreadList, page: ThreadPageRows) -> Result<(), String> {
    if page.raw_count == 0 && page.next_cursor.is_some() {
        return Err("Harness thread/list 返回空页但仍有分页游标".into());
    }
    if page.raw_count > MAX_LOADED_THREADS {
        return Err("Harness thread/list 超过会话加载上限".into());
    }
    let mut ids = HashSet::new();
    for row in &page.rows {
        if !ids.insert(row.id.as_str()) {
            return Err("Harness thread/list 返回重复会话标识".into());
        }
    }
    list.rows = page.rows;
    list.seen_cursors.clear();
    if let Some(cursor) = &page.next_cursor {
        list.seen_cursors.insert(cursor.clone());
    }
    list.next_cursor = page.next_cursor;
    list.loading_first = false;
    list.refreshing = false;
    list.loading_more = false;
    list.loaded_more = false;
    list.pending_cursor = None;
    list.error = None;
    list.loaded = true;
    Ok(())
}

fn begin_load_more(list: &mut ThreadList, archived: bool, cursor: &str) -> bool {
    if list.archived != archived || list.loading_first || list.refreshing || list.loading_more {
        return false;
    }
    if list.rows.len() >= MAX_LOADED_THREADS {
        return false;
    }
    if list.next_cursor.as_deref() != Some(cursor) {
        return false;
    }
    list.loading_more = true;
    list.pending_cursor = Some(cursor.to_owned());
    list.error = None;
    true
}

fn apply_threads_first_page(list: &mut ThreadList, page: ThreadPageRows) -> Result<(), String> {
    if list.loaded_more {
        list.loading_first = false;
        list.refreshing = false;
        list.loading_more = false;
        list.pending_cursor = None;
        list.error = None;
        return Ok(());
    }
    replace_thread_rows(list, page)
}

fn append_thread_rows(
    list: &mut ThreadList,
    archived: bool,
    cursor: &str,
    page: ThreadPageRows,
) -> Result<(), String> {
    if list.archived != archived {
        return Err("Harness thread/list 分页筛选不匹配".into());
    }
    if list.pending_cursor.as_deref() != Some(cursor) {
        return Err("Harness thread/list 分页游标不匹配".into());
    }
    if page.raw_count == 0 && page.next_cursor.is_some() {
        return Err("Harness thread/list 返回空页但仍有分页游标".into());
    }
    if list.rows.len() + page.raw_count > MAX_LOADED_THREADS {
        return Err("Harness thread/list 超过会话加载上限".into());
    }
    let mut ids: HashSet<&str> = list.rows.iter().map(|row| row.id.as_str()).collect();
    for row in &page.rows {
        if !ids.insert(row.id.as_str()) {
            return Err("Harness thread/list 返回重复会话标识".into());
        }
    }
    if let Some(next_cursor) = &page.next_cursor {
        if list.seen_cursors.contains(next_cursor) {
            return Err("Harness thread/list 返回重复分页游标".into());
        }
    }
    if page.raw_count > 0 {
        list.loaded_more = true;
    }
    list.rows.extend(page.rows);
    if let Some(next_cursor) = page.next_cursor {
        list.seen_cursors.insert(next_cursor.clone());
        list.next_cursor = Some(next_cursor);
    } else {
        list.next_cursor = None;
    }
    list.loading_more = false;
    list.pending_cursor = None;
    list.error = None;
    Ok(())
}

fn fail_threads_page(list: &mut ThreadList, message: String) {
    list.loading_first = false;
    list.refreshing = false;
    list.loading_more = false;
    list.pending_cursor = None;
    list.error = Some(message);
}

fn selection_in_list(selected: Option<&str>, list: &ThreadList) -> bool {
    match selected {
        Some(id) => list.rows.iter().any(|row| row.id == id),
        None => true,
    }
}

fn parse_thread_header(response: &Value, requested_id: &str) -> Result<String, String> {
    let thread = response
        .get("thread")
        .and_then(Value::as_object)
        .ok_or_else(|| "Harness thread/read 响应缺少会话".to_owned())?;
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| *value == requested_id && valid_display_text(value, 200, false))
        .ok_or_else(|| "Harness thread/read 返回的会话标识不匹配".to_owned())?;
    let title = thread
        .get("title")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, 500, true))
        .ok_or_else(|| "Harness thread/read 返回无效会话标题".to_owned())?;
    let _ = id;
    Ok(title.to_owned())
}

fn parse_snapshot_header(
    response: &Value,
    requested_id: &str,
) -> Result<(String, String, usize), String> {
    let encoded =
        serde_json::to_vec(response).map_err(|_| "Harness thread/read 响应无法编码".to_owned())?;
    if encoded.len() > 1024 * 1024 {
        return Err("Harness thread/read 响应超过 1 MiB 展示上限".into());
    }
    let title = parse_thread_header(response, requested_id)?;
    let items = response
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness thread/read 响应缺少快照条目数组".to_owned())?;
    if !items.is_empty() {
        return Err("Harness snapshot thread/read 不应返回完整条目".into());
    }
    let snapshot_id = response
        .get("snapshotId")
        .and_then(Value::as_str)
        .filter(|value| {
            value.len() == MAX_SNAPSHOT_ID_CHARS
                && value
                    .chars()
                    .all(|character| character.is_ascii_digit() || ('a'..='f').contains(&character))
        })
        .ok_or_else(|| "Harness thread/read 返回无效快照标识".to_owned())?;
    let item_count = response
        .get("itemCount")
        .and_then(Value::as_u64)
        .and_then(|value| usize::try_from(value).ok())
        .filter(|value| *value <= MAX_SNAPSHOT_ITEMS)
        .ok_or_else(|| "Harness thread/read 返回无效条目数量".to_owned())?;
    Ok((title, snapshot_id.to_owned(), item_count))
}

fn parse_thread_page(response: &Value, requested_id: &str) -> Result<ThreadPage, String> {
    let encoded = serde_json::to_vec(response)
        .map_err(|_| "Harness thread/items/list 响应无法编码".to_owned())?;
    if encoded.len() > 1024 * 1024 {
        return Err("Harness thread/items/list 响应超过 1 MiB 展示上限".into());
    }
    let items = response
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness thread/items/list 响应缺少条目".to_owned())?;
    if items.len() > 200 {
        return Err("Harness thread/items/list 返回条目超过单页上限".into());
    }
    let next_cursor = match response.get("nextCursor") {
        Some(Value::Null) | None => None,
        Some(Value::String(cursor))
            if !cursor.is_empty() && cursor.chars().count() <= MAX_CURSOR_CHARS =>
        {
            Some(cursor.to_owned())
        }
        _ => return Err("Harness thread/items/list 返回无效分页游标".into()),
    };
    let mut ids = std::collections::HashSet::new();
    let mut projected = Vec::with_capacity(items.len());
    for item in items {
        if item.get("threadId").and_then(Value::as_str) != Some(requested_id) {
            return Err("Harness thread/items/list 条目会话标识不匹配".into());
        }
        let id = item
            .get("id")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 200, false))
            .ok_or_else(|| "Harness thread/items/list 返回无效条目标识".to_owned())?;
        if !ids.insert(id.to_owned()) {
            return Err("Harness thread/items/list 返回重复条目".into());
        }
        let kind = item.get("kind").and_then(Value::as_str).unwrap_or("");
        let (label, text, thinking, result_ref, text_ref, thinking_ref) = match kind {
            "userMessage" => (
                "用户",
                item_text(item).to_owned(),
                String::new(),
                None,
                None,
                None,
            ),
            "agentMessage" => {
                let content = parse_agent_content_item(item, requested_id, id);
                (
                    "助手",
                    content.text,
                    content.thinking,
                    None,
                    content.text_ref,
                    content.thinking_ref,
                )
            }
            "system" => (
                "系统",
                item_text(item).to_owned(),
                String::new(),
                None,
                None,
                None,
            ),
            "toolCall" => {
                let (summary, reference) = parse_tool_call_item(item, requested_id, id);
                ("工具", summary, String::new(), reference, None, None)
            }
            _ => return Err("Harness thread/items/list 返回未知条目类型".into()),
        };
        projected.push(DetailItem {
            id: id.to_owned(),
            label: label.to_owned(),
            text,
            thinking,
            result_ref,
            text_ref,
            thinking_ref,
        });
    }
    Ok(ThreadPage {
        raw_count: projected.len(),
        items: projected,
        next_cursor,
    })
}

fn append_thread_page(detail: &mut ThreadDetail, page: ThreadPage) -> Result<(), String> {
    if page.raw_count == 0 && page.next_cursor.is_some() {
        return Err("Harness 分页返回空条目但仍有游标".into());
    }
    if let Some(cursor) = &page.next_cursor {
        if !detail.seen_cursors.insert(cursor.clone()) {
            return Err("Harness 分页返回重复游标".into());
        }
    }
    if detail.loaded_item_count + page.raw_count > detail.item_count {
        return Err("Harness 分页条目数量超过快照总数".into());
    }
    for mut item in page.items {
        if !detail.seen_item_ids.insert(item.id.clone()) {
            return Err("Harness 分页返回重复条目".into());
        }
        let available = MAX_DETAIL_TOTAL_CHARS.saturating_sub(
            detail
                .items
                .iter()
                .map(|item| item.text.chars().count())
                .sum(),
        );
        if item.text.chars().count() > MAX_DETAIL_ITEM_CHARS {
            detail.truncated = true;
            item.text = item.text.chars().take(MAX_DETAIL_ITEM_CHARS).collect();
        }
        if available == 0 || detail.items.len() >= MAX_DETAIL_ITEMS {
            detail.truncated = true;
            continue;
        }
        if item.text.chars().count() > available {
            item.text = item.text.chars().take(available).collect();
            detail.truncated = true;
        }
        detail.items.push(item);
    }
    detail.loaded_item_count += page.raw_count;
    if detail.loaded_item_count == detail.item_count && page.next_cursor.is_some() {
        return Err("Harness 分页在条目总数完成后仍返回游标".into());
    }
    if detail.loaded_item_count < detail.item_count && page.next_cursor.is_none() {
        return Err("Harness 分页在条目总数完成前结束".into());
    }
    detail.next_cursor = page.next_cursor;
    Ok(())
}

#[cfg(test)]
fn parse_thread_detail(response: &Value, requested_id: &str) -> Result<ThreadDetail, String> {
    let encoded =
        serde_json::to_vec(response).map_err(|_| "Harness thread/read 响应无法编码".to_owned())?;
    if encoded.len() > 1024 * 1024 {
        return Err("Harness thread/read 响应超过 1 MiB 展示上限".into());
    }
    let title = parse_thread_header(response, requested_id)?;
    let id = requested_id;
    let items = response
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness thread/read 响应缺少条目".to_owned())?;
    if items
        .iter()
        .any(|item| item.get("threadId").and_then(Value::as_str) != Some(requested_id))
    {
        return Err("Harness thread/read 条目会话标识不匹配".into());
    }
    let mut total_chars = 0;
    let mut projected = Vec::new();
    let mut truncated = items.len() > MAX_DETAIL_ITEMS;
    for item in items.iter().take(MAX_DETAIL_ITEMS) {
        let kind = item.get("kind").and_then(Value::as_str).unwrap_or("");
        let item_id = item.get("id").and_then(Value::as_str).unwrap_or("");
        let (label, text, thinking, result_ref, text_ref, thinking_ref) = match kind {
            "userMessage" => (
                "用户",
                item_text(item).to_owned(),
                String::new(),
                None,
                None,
                None,
            ),
            "agentMessage" => {
                let content = parse_agent_content_item(item, requested_id, item_id);
                (
                    "助手",
                    content.text,
                    content.thinking,
                    None,
                    content.text_ref,
                    content.thinking_ref,
                )
            }
            "system" => (
                "系统",
                item_text(item).to_owned(),
                String::new(),
                None,
                None,
                None,
            ),
            "toolCall" => {
                let (summary, reference) = parse_tool_call_item(item, requested_id, item_id);
                ("工具", summary, String::new(), reference, None, None)
            }
            _ => return Err("Harness thread/read 返回未知条目类型".into()),
        };
        if text.chars().count() > MAX_DETAIL_ITEM_CHARS {
            truncated = true;
        }
        let available = MAX_DETAIL_TOTAL_CHARS.saturating_sub(total_chars);
        if available == 0 {
            truncated = true;
            break;
        }
        let item_limit = MAX_DETAIL_ITEM_CHARS.min(available);
        let bounded = text.chars().take(item_limit).collect::<String>();
        total_chars += bounded.chars().count();
        if bounded.chars().count() < text.chars().count() {
            truncated = true;
        }
        projected.push(DetailItem {
            id: item_id.to_owned(),
            label: label.to_owned(),
            text: bounded,
            thinking,
            result_ref,
            text_ref,
            thinking_ref,
        });
    }
    let projected_count = projected.len();
    let seen_item_ids = projected.iter().map(|item| item.id.clone()).collect();
    Ok(ThreadDetail {
        id: id.to_owned(),
        title,
        provider: None,
        model: None,
        items: projected,
        truncated,
        snapshot_id: String::new(),
        item_count: projected_count,
        loaded_item_count: projected_count,
        next_cursor: None,
        seen_item_ids,
        seen_cursors: std::collections::HashSet::new(),
    })
}

fn item_text(item: &Value) -> &str {
    item.get("text")
        .and_then(Value::as_str)
        .or_else(|| {
            item.get("textOmitted")
                .and_then(Value::as_bool)
                .filter(|omitted| *omitted)
                .map(|_| "内容省略")
        })
        .unwrap_or("")
}

fn is_thread_notification(frame: &Value) -> Result<bool, String> {
    if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0") || frame.get("id").is_some() {
        return Err("Harness 返回无效 JSON-RPC 通知".into());
    }
    let method = frame
        .get("method")
        .and_then(Value::as_str)
        .ok_or_else(|| "Harness 返回无效 JSON-RPC 通知方法".to_owned())?;
    let recognized = matches!(
        method,
        "thread/created"
            | "thread/updated"
            | "thread/renamed"
            | "thread/archived"
            | "thread/deleted"
            | "thread/unarchived"
            | "turn/started"
            | "turn/completed"
            | "session/error"
            | "queue/updated"
            | "item/started"
            | "agentMessage/delta"
            | "item/completed"
            | "approval/requested"
            | "approval/decided"
            | "thread/model/updated"
    );
    let approval_notification = matches!(method, "approval/requested" | "approval/decided");
    let model_notification = method == "thread/model/updated";
    let turn_notification = matches!(
        method,
        "turn/started" | "turn/completed" | "thread/updated" | "session/error"
    );
    let queue_notification = method == "queue/updated";
    let stream_notification = matches!(
        method,
        "item/started" | "agentMessage/delta" | "item/completed"
    );
    if recognized
        && frame
            .get("params")
            .is_some_and(|params| !params.is_object())
        && !turn_notification
        && !queue_notification
        && !stream_notification
        && !approval_notification
        && !model_notification
    {
        return Err("Harness 返回无效 JSON-RPC 通知参数".into());
    }
    Ok(recognized
        && ((!turn_notification
            && !queue_notification
            && !stream_notification
            && !approval_notification
            && !model_notification)
            || frame.get("params").is_some_and(Value::is_object)))
}

fn is_server_request(frame: &Value) -> bool {
    frame.get("jsonrpc").and_then(Value::as_str) == Some("2.0")
        && frame.get("id").is_some()
        && frame.get("method").and_then(Value::as_str).is_some()
}

fn server_request_not_found_reply(frame: &Value) -> Option<Value> {
    let id = frame.get("id").clone()?;
    Some(json!({
        "jsonrpc": "2.0",
        "id": id,
        "error": {"code": -32601, "message": "Method not found"}
    }))
}

fn response_result(frame: Value, id: u64) -> Result<Value, RpcError> {
    if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0")
        || frame.get("id").and_then(Value::as_u64) != Some(id)
    {
        return Err(RpcError::message(
            "Harness 返回与当前请求不匹配的 JSON-RPC 帧",
        ));
    }
    match (frame.get("result"), frame.get("error")) {
        (Some(result), None) => Ok(result.clone()),
        (None, Some(error)) => Err(RpcError::from_error(error)),
        _ => Err(RpcError::message("Harness 返回无效 JSON-RPC 响应")),
    }
}

#[derive(Clone, Debug)]
pub struct RpcError {
    message: String,
    pub code: Option<i64>,
    pub data: Option<Value>,
}

impl RpcError {
    fn message(message: &str) -> Self {
        Self {
            message: message.to_owned(),
            code: None,
            data: None,
        }
    }

    fn from_error(error: &Value) -> Self {
        let code = error.get("code").and_then(Value::as_i64);
        Self {
            message: format!("rpc error: {}", code.unwrap_or(0)),
            code,
            data: error.get("data").cloned(),
        }
    }

    pub fn is_method_not_found(&self) -> bool {
        self.code == Some(-32601)
    }

    pub fn rejection(&self) -> Option<ApprovalRpcRejection> {
        let code = self.code?;
        Some(match code {
            -32001 => ApprovalRpcRejection::Expired,
            -32002 => ApprovalRpcRejection::NoLongerActive,
            -32004 => ApprovalRpcRejection::Decision(
                self.data
                    .as_ref()
                    .and_then(|data| data.get("code"))
                    .and_then(Value::as_str)
                    .filter(|text| valid_display_text(text, 64, false))
                    .unwrap_or("决策无效")
                    .to_owned(),
            ),
            _ => return None,
        })
    }
}

impl std::fmt::Display for RpcError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl From<String> for RpcError {
    fn from(message: String) -> Self {
        Self {
            message,
            code: None,
            data: None,
        }
    }
}

fn read_frames(
    mut stdout: impl Read,
    sender: SyncSender<Result<Value, String>>,
    notification_sender: SyncSender<Value>,
) {
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 8192];
    loop {
        let count = match stdout.read(&mut chunk) {
            Ok(0) => break,
            Ok(count) => count,
            Err(error) => {
                let _ = sender.send(Err(format!("读取 Harness RPC 失败：{error}")));
                return;
            }
        };
        for byte in &chunk[..count] {
            if *byte == b'\n' {
                if buffer.is_empty() {
                    continue;
                }
                let frame = match serde_json::from_slice::<Value>(&buffer) {
                    Ok(frame) => frame,
                    Err(_) => {
                        let _ = sender.send(Err("Harness 返回无效 JSON-RPC 帧".into()));
                        return;
                    }
                };
                buffer.clear();
                let notification_method = frame.get("method").and_then(Value::as_str);
                if matches!(
                    notification_method,
                    Some(
                        "turn/started"
                            | "turn/completed"
                            | "thread/updated"
                            | "session/error"
                            | "queue/updated"
                            | "item/started"
                            | "agentMessage/delta"
                            | "item/completed"
                            | "approval/requested"
                            | "approval/decided"
                            | "thread/model/updated"
                    )
                ) && (frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0")
                    || frame.get("id").is_some()
                    || !frame.get("params").is_some_and(Value::is_object))
                {
                    continue;
                }
                match (frame.get("id"), frame.get("method").and_then(Value::as_str)) {
                    (Some(_), None)
                        if frame.get("jsonrpc").and_then(Value::as_str) == Some("2.0") =>
                    {
                        if sender.send(Ok(frame)).is_err() {
                            return;
                        }
                    }
                    (None, Some(_)) => {
                        let recognized = match is_thread_notification(&frame) {
                            Ok(recognized) => recognized,
                            Err(error) => {
                                let _ = sender.send(Err(error));
                                return;
                            }
                        };
                        if !recognized {
                            continue;
                        }
                        if notification_sender.send(frame).is_err() {
                            return;
                        }
                    }
                    (Some(_), Some(_))
                        if frame.get("jsonrpc").and_then(Value::as_str) == Some("2.0") =>
                    {
                        if notification_sender.send(frame).is_err() {
                            return;
                        }
                    }
                    _ => {
                        let _ = sender.send(Err("Harness 返回无效 JSON-RPC 响应帧".into()));
                        return;
                    }
                }
            } else {
                if buffer.len() >= MAX_FRAME_BYTES - 1 {
                    let _ = sender.send(Err("Harness RPC 帧超过 8 MiB 上限".into()));
                    return;
                }
                buffer.push(*byte);
            }
        }
    }
    let message = if buffer.is_empty() {
        "Harness 连接已关闭"
    } else {
        "Harness 连接在 JSON-RPC 帧结束前关闭"
    };
    let _ = sender.send(Err(message.into()));
}

fn drain_stderr(mut stderr: impl Read) {
    let mut chunk = [0_u8; STDERR_CHUNK_BYTES];
    loop {
        match stderr.read(&mut chunk) {
            Ok(0) | Err(_) => return,
            Ok(_) => {}
        }
    }
}

fn forward_turn_events(
    process: &mut HarnessProcess,
    generation: u64,
    events: &SyncSender<UiEvent>,
    waker: Option<&Waker>,
) -> Result<(), String> {
    let pending = process.turn_events.len();
    for _ in 0..pending {
        let Some(event) = process.turn_events.pop_front() else {
            break;
        };
        match events.try_send(UiEvent::TurnStatus { generation, event }) {
            Ok(()) => {}
            Err(mpsc::TrySendError::Full(UiEvent::TurnStatus { event, .. })) => {
                process.turn_events.push_front(event);
                if let Some(waker) = waker {
                    waker.wake();
                }
                break;
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                return Err("原生 UI 事件通道已关闭".into());
            }
            Err(mpsc::TrySendError::Full(_)) => unreachable!(),
        }
    }
    if let Some(waker) = waker {
        waker.wake();
    }
    Ok(())
}

fn enqueue_stream_delta(events: &mut VecDeque<StreamDelta>, delta: StreamDelta) {
    if events.len() >= stream::MAX_STREAM_EVENT_QUEUE {
        events.pop_front();
    }
    events.push_back(delta);
}

fn forward_stream_events(
    process: &mut HarnessProcess,
    generation: u64,
    events: &SyncSender<UiEvent>,
    waker: Option<&Waker>,
) -> Result<(), String> {
    let pending = process.stream_events.len();
    for _ in 0..pending {
        let Some(delta) = process.stream_events.pop_front() else {
            break;
        };
        match events.try_send(UiEvent::StreamDelta { generation, delta }) {
            Ok(()) => {}
            Err(mpsc::TrySendError::Full(UiEvent::StreamDelta { delta, .. })) => {
                process.stream_events.push_front(delta);
                if let Some(waker) = waker {
                    waker.wake();
                }
                break;
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                return Err("原生 UI 事件通道已关闭".into());
            }
            Err(mpsc::TrySendError::Full(_)) => unreachable!(),
        }
    }
    if let Some(waker) = waker {
        waker.wake();
    }
    Ok(())
}

fn forward_approval_notice_events(
    process: &mut HarnessProcess,
    generation: u64,
    events: &SyncSender<UiEvent>,
    waker: Option<&Waker>,
) -> Result<(), String> {
    let pending = process.approval_notice_events.len();
    for _ in 0..pending {
        let Some(event) = process.approval_notice_events.pop_front() else {
            break;
        };
        let ui_event = UiEvent::ApprovalNotice {
            generation,
            event: event.clone(),
        };
        match events.try_send(ui_event) {
            Ok(()) => {}
            Err(mpsc::TrySendError::Full(UiEvent::ApprovalNotice { event, .. })) => {
                process.approval_notice_events.push_front(event);
                if let Some(waker) = waker {
                    waker.wake();
                }
                break;
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                return Err("原生 UI 事件通道已关闭".into());
            }
            Err(mpsc::TrySendError::Full(_)) => unreachable!(),
        }
    }
    if let Some(waker) = waker {
        waker.wake();
    }
    Ok(())
}

fn forward_model_updated_events(
    process: &mut HarnessProcess,
    generation: u64,
    events: &SyncSender<UiEvent>,
    waker: Option<&Waker>,
) -> Result<(), String> {
    let pending = process.model_updated_events.len();
    for _ in 0..pending {
        let Some((thread_id, provider, model)) = process.model_updated_events.pop_front() else {
            break;
        };
        let ui_event = UiEvent::ThreadModelUpdated {
            generation,
            thread_id: thread_id.clone(),
            provider: provider.clone(),
            model: model.clone(),
        };
        match events.try_send(ui_event) {
            Ok(()) => {}
            Err(mpsc::TrySendError::Full(UiEvent::ThreadModelUpdated {
                thread_id,
                provider,
                model,
                ..
            })) => {
                process
                    .model_updated_events
                    .push_front((thread_id, provider, model));
                if let Some(waker) = waker {
                    waker.wake();
                }
                break;
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                return Err("原生 UI 事件通道已关闭".into());
            }
            Err(mpsc::TrySendError::Full(_)) => unreachable!(),
        }
    }
    if let Some(waker) = waker {
        waker.wake();
    }
    Ok(())
}

fn forward_approval_requests(
    process: &mut HarnessProcess,
    generation: u64,
    events: &SyncSender<UiEvent>,
    waker: Option<&Waker>,
) -> Result<(), String> {
    let pending = process.approval_requests.len();
    for _ in 0..pending {
        let Some(request) = process.approval_requests.pop_front() else {
            break;
        };
        let ui_event = UiEvent::ApprovalRequested {
            generation,
            request: request.clone(),
        };
        match events.try_send(ui_event) {
            Ok(()) => {}
            Err(mpsc::TrySendError::Full(UiEvent::ApprovalRequested { request, .. })) => {
                process.approval_requests.push_front(request);
                if let Some(waker) = waker {
                    waker.wake();
                }
                break;
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                return Err("原生 UI 事件通道已关闭".into());
            }
            Err(mpsc::TrySendError::Full(_)) => unreachable!(),
        }
    }
    if let Some(waker) = waker {
        waker.wake();
    }
    Ok(())
}

fn worker(commands: Receiver<WorkerCommand>, events: SyncSender<UiEvent>) {
    let mut process: Option<HarnessProcess> = None;
    let mut waker: Option<Waker> = None;
    let mut generation = 0_u64;
    let mut archived_filter = false;
    let mut list_request_id = 0_u64;
    let mut pending_skills = None;
    let mut pending_skill_body = None;
    let mut pending_skill_edit_body = None;
    let mut pending_skill_mutation = None;
    loop {
        if let Some(event) = pending_skills.take() {
            match events.try_send(event) {
                Ok(()) => {}
                Err(mpsc::TrySendError::Full(event)) => pending_skills = Some(event),
                Err(mpsc::TrySendError::Disconnected(_)) => break,
            }
            if let Some(waker) = &waker {
                waker.wake();
            }
        }
        if let Some(event) = pending_skill_body.take() {
            match events.try_send(event) {
                Ok(()) => {}
                Err(mpsc::TrySendError::Full(event)) => pending_skill_body = Some(event),
                Err(mpsc::TrySendError::Disconnected(_)) => break,
            }
            if let Some(waker) = &waker {
                waker.wake();
            }
        }
        if let Some(event) = pending_skill_edit_body.take() {
            match events.try_send(event) {
                Ok(()) => {}
                Err(mpsc::TrySendError::Full(event)) => pending_skill_edit_body = Some(event),
                Err(mpsc::TrySendError::Disconnected(_)) => break,
            }
            if let Some(waker) = &waker {
                waker.wake();
            }
        }
        if let Some(event) = pending_skill_mutation.take() {
            match events.try_send(event) {
                Ok(()) => {}
                Err(mpsc::TrySendError::Full(event)) => pending_skill_mutation = Some(event),
                Err(mpsc::TrySendError::Disconnected(_)) => break,
            }
            if let Some(waker) = &waker {
                waker.wake();
            }
        }
        let command = match commands.recv_timeout(Duration::from_millis(100)) {
            Ok(command) => command,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                let mut connection_error = None;
                if let Some(child) = process.as_mut() {
                    let watched_thread = child.watched_queue_thread.clone();
                    let watched_request_id = child.watched_queue_request_id;
                    let stream_thread = child.watched_stream_thread.clone();
                    let reconcile_pending = child.stream_reconcile_pending;
                    match child.drain_notifications() {
                        Ok(true) => match child.list_threads_page(archived_filter, None) {
                            Ok(page) => {
                                let _ = events.send(UiEvent::ThreadsFirstPage {
                                    generation,
                                    archived: archived_filter,
                                    request_id: list_request_id,
                                    result: Ok(page),
                                });
                            }
                            Err(ThreadListError::InvalidPage(message)) => {
                                let _ = events.send(UiEvent::ThreadsFirstPage {
                                    generation,
                                    archived: archived_filter,
                                    request_id: list_request_id,
                                    result: Err(message),
                                });
                            }
                            Err(ThreadListError::Connection(message)) => {
                                connection_error = Some(message);
                            }
                        },
                        Ok(false) => {}
                        Err(error) => {
                            connection_error = Some(error);
                        }
                    }
                    let mut queue_event_blocked = false;
                    if let Some(event) = child.pending_queue_event.take() {
                        match events.try_send(event) {
                            Ok(()) => {}
                            Err(mpsc::TrySendError::Full(event)) => {
                                child.pending_queue_event = Some(event);
                                queue_event_blocked = true;
                            }
                            Err(mpsc::TrySendError::Disconnected(_)) => {
                                connection_error = Some("原生 UI 事件通道已关闭".into());
                            }
                        }
                    }
                    if let Some(thread_id) = watched_thread {
                        if child.queue_refresh_pending && !queue_event_blocked {
                            child.queue_refresh_pending = false;
                            let result = child.read_queue(&thread_id);
                            let event = UiEvent::QueueList {
                                generation,
                                thread_id,
                                request_id: watched_request_id,
                                result,
                            };
                            if let Err(mpsc::TrySendError::Full(event)) = events.try_send(event) {
                                child.pending_queue_event = Some(event);
                            }
                        }
                    }
                    if reconcile_pending {
                        if let Some(thread_id) = stream_thread.as_deref() {
                            child.stream_state.reset_thread_for_turn_end(thread_id);
                            child.stream_events.clear();
                            child.stream_reconcile_pending = false;
                            let reconcile_event = UiEvent::StreamReconcile {
                                generation,
                                thread_id: thread_id.to_owned(),
                            };
                            match events.try_send(reconcile_event) {
                                Ok(()) => {}
                                Err(mpsc::TrySendError::Full(event)) => {
                                    child.stream_reconcile_pending = true;
                                    child.pending_stream_event = Some(event);
                                }
                                Err(mpsc::TrySendError::Disconnected(_)) => {
                                    connection_error = Some("原生 UI 事件通道已关闭".into());
                                }
                            }
                        }
                    }
                    if let Err(error) =
                        forward_turn_events(child, generation, &events, waker.as_ref())
                    {
                        connection_error = Some(error);
                    }
                    if let Err(error) =
                        forward_stream_events(child, generation, &events, waker.as_ref())
                    {
                        connection_error = Some(error);
                    }
                    if let Err(error) =
                        forward_approval_notice_events(child, generation, &events, waker.as_ref())
                    {
                        connection_error = Some(error);
                    }
                    if let Err(error) =
                        forward_approval_requests(child, generation, &events, waker.as_ref())
                    {
                        connection_error = Some(error);
                    }
                    if let Err(error) =
                        forward_model_updated_events(child, generation, &events, waker.as_ref())
                    {
                        connection_error = Some(error);
                    }
                    if let Some(event) = child.pending_stream_event.take() {
                        match events.try_send(event) {
                            Ok(()) => {}
                            Err(mpsc::TrySendError::Full(event)) => {
                                child.pending_stream_event = Some(event);
                            }
                            Err(mpsc::TrySendError::Disconnected(_)) => {
                                connection_error = Some("原生 UI 事件通道已关闭".into());
                            }
                        }
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
                if let Some(error) = connection_error {
                    process.take();
                    let _ = events.try_send(UiEvent::State {
                        generation,
                        state: ConnectionState::Failed(error),
                    });
                }
                continue;
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        };
        match command {
            WorkerCommand::SetWaker(value) => waker = Some(value),
            WorkerCommand::Reconnect {
                archived,
                request_id,
            } => {
                pending_skills = None;
                pending_skill_body = None;
                pending_skill_edit_body = None;
                pending_skill_mutation = None;
                generation = generation.wrapping_add(1);
                archived_filter = archived;
                list_request_id = request_id;
                if let Some(mut old) = process.take() {
                    old.stop();
                }
                let _ = events.send(UiEvent::State {
                    generation,
                    state: ConnectionState::Starting,
                });
                if let Some(waker) = &waker {
                    waker.wake();
                }
                let result = HarnessProcess::spawn()
                    .map(|child| {
                        process = Some(child);
                    })
                    .map_err(ThreadListError::Connection)
                    .and_then(|()| process.as_mut().expect("created process").connect(archived));
                match result {
                    Ok(page) => {
                        let _ = events.send(UiEvent::ThreadsFirstPage {
                            generation,
                            archived,
                            request_id,
                            result: Ok(page),
                        });
                    }
                    Err(error) => {
                        process.take();
                        let _ = events.send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error.message().to_owned()),
                        });
                    }
                }
                if let Some(child) = process.as_mut() {
                    match child.collect_notifications() {
                        Ok(()) => {}
                        Err(error) => {
                            process.take();
                            let _ = events.send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(error),
                            });
                        }
                    }
                }
                if let Some(child) = process.as_mut() {
                    let turn_error =
                        forward_turn_events(child, generation, &events, waker.as_ref()).err();
                    let stream_error =
                        forward_stream_events(child, generation, &events, waker.as_ref()).err();
                    let notice_error =
                        forward_approval_notice_events(child, generation, &events, waker.as_ref())
                            .err();
                    let request_error =
                        forward_approval_requests(child, generation, &events, waker.as_ref()).err();
                    let model_error =
                        forward_model_updated_events(child, generation, &events, waker.as_ref())
                            .err();
                    if let Some(error) = turn_error
                        .or(stream_error)
                        .or(notice_error)
                        .or(request_error)
                        .or(model_error)
                    {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                }
                if let Some(waker) = &waker {
                    waker.wake();
                }
            }
            WorkerCommand::Shutdown => {
                if let Some(mut child) = process.take() {
                    child.stop();
                }
                let _ = events.send(UiEvent::State {
                    generation,
                    state: ConnectionState::Stopped,
                });
                break;
            }
            WorkerCommand::RefreshThreads {
                archived,
                request_id,
            } => {
                archived_filter = archived;
                list_request_id = request_id;
                if let Some(child) = process.as_mut() {
                    match child.list_threads_page(archived, None) {
                        Ok(page) => {
                            let _ = events.send(UiEvent::ThreadsFirstPage {
                                generation,
                                archived,
                                request_id,
                                result: Ok(page),
                            });
                        }
                        Err(ThreadListError::InvalidPage(message)) => {
                            let _ = events.send(UiEvent::ThreadsFirstPage {
                                generation,
                                archived,
                                request_id,
                                result: Err(message),
                            });
                        }
                        Err(ThreadListError::Connection(message)) => {
                            process.take();
                            let _ = events.send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(message),
                            });
                        }
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SetThreadsFilter { archived } => {
                archived_filter = archived;
            }
            WorkerCommand::LoadThreadsPage {
                archived,
                cursor,
                request_id,
            } => {
                archived_filter = archived;
                list_request_id = request_id;
                if let Some(child) = process.as_mut() {
                    let result = match child.list_threads_page(archived, Some(&cursor)) {
                        Ok(page) => Ok(page),
                        Err(ThreadListError::InvalidPage(message)) => Err(message),
                        Err(ThreadListError::Connection(message)) => {
                            process.take();
                            let _ = events.send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(message),
                            });
                            if let Some(waker) = &waker {
                                waker.wake();
                            }
                            continue;
                        }
                    };
                    let _ = events.send(UiEvent::ThreadsPage {
                        generation,
                        archived,
                        cursor,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadThread {
                thread_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    child.watched_stream_thread = Some(thread_id.clone());
                    child.stream_reconcile_pending = false;
                    child.stream_state.reset_thread_for_turn_end(&thread_id);
                    child.stream_events.clear();
                    let result = child.read_thread(&thread_id);
                    let _ = events.send(UiEvent::ThreadDetail {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    match child.drain_notifications() {
                        Ok(true) => match child.list_threads_page(archived_filter, None) {
                            Ok(page) => {
                                let _ = events.send(UiEvent::ThreadsFirstPage {
                                    generation,
                                    archived: archived_filter,
                                    request_id: list_request_id,
                                    result: Ok(page),
                                });
                            }
                            Err(ThreadListError::InvalidPage(message)) => {
                                let _ = events.send(UiEvent::ThreadsFirstPage {
                                    generation,
                                    archived: archived_filter,
                                    request_id: list_request_id,
                                    result: Err(message),
                                });
                            }
                            Err(ThreadListError::Connection(message)) => {
                                process.take();
                                let _ = events.send(UiEvent::State {
                                    generation,
                                    state: ConnectionState::Failed(message),
                                });
                            }
                        },
                        Ok(false) => {}
                        Err(error) => {
                            process.take();
                            let _ = events.send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(error),
                            });
                        }
                    }
                    if let Some(child) = process.as_mut() {
                        let turn_error =
                            forward_turn_events(child, generation, &events, waker.as_ref()).err();
                        let stream_error =
                            forward_stream_events(child, generation, &events, waker.as_ref()).err();
                        let model_error = forward_model_updated_events(
                            child,
                            generation,
                            &events,
                            waker.as_ref(),
                        )
                        .err();
                        if let Some(error) = turn_error.or(stream_error).or(model_error) {
                            process.take();
                            let _ = events.try_send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(error),
                            });
                        }
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::CreateThread { request_id } => {
                if let Some(child) = process.as_mut() {
                    let result = child.create_thread();
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::ThreadCreated {
                            generation,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ArchiveThread {
                thread_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.archive_thread(&thread_id);
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::ThreadArchived {
                            generation,
                            archived: true,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::UnarchiveThread {
                thread_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.unarchive_thread(&thread_id);
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::ThreadArchived {
                            generation,
                            archived: false,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::RenameThread {
                thread_id,
                name,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.rename_thread(&thread_id, &name);
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::ThreadRenamed {
                            generation,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SearchThreads {
                query,
                include_archived,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.search_threads(&query, include_archived);
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::SearchResults {
                            generation,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::StartTurn {
                thread_id,
                input,
                client_user_message_id,
                skill_ids,
                auto_compaction,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let params = turn_start_params(
                        &thread_id,
                        &input,
                        &client_user_message_id,
                        &skill_ids,
                        auto_compaction,
                    );
                    let result = child
                        .request("turn/start", params)
                        .and_then(|response| parse_turn_start_response(&response));
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::TurnStarted {
                            generation,
                            thread_id,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::InterruptTurn {
                thread_id,
                turn_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let params = turn_interrupt_params(&thread_id, turn_id.as_deref());
                    let result = child
                        .request("turn/interrupt", params)
                        .and_then(|response| parse_turn_interrupt_response(&response));
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::TurnInterrupted {
                            generation,
                            thread_id,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::LoadThreadPage {
                thread_id,
                snapshot_id,
                cursor,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.read_thread_page(&thread_id, &snapshot_id, Some(&cursor));
                    let _ = events.send(UiEvent::ThreadPage {
                        generation,
                        thread_id,
                        snapshot_id,
                        request_id,
                        result,
                    });
                    match child.collect_notifications() {
                        Ok(()) => {
                            let turn_error =
                                forward_turn_events(child, generation, &events, waker.as_ref())
                                    .err();
                            let stream_error =
                                forward_stream_events(child, generation, &events, waker.as_ref())
                                    .err();
                            let notice_error = forward_approval_notice_events(
                                child,
                                generation,
                                &events,
                                waker.as_ref(),
                            )
                            .err();
                            let request_error = forward_approval_requests(
                                child,
                                generation,
                                &events,
                                waker.as_ref(),
                            )
                            .err();
                            let model_error = forward_model_updated_events(
                                child,
                                generation,
                                &events,
                                waker.as_ref(),
                            )
                            .err();
                            if let Some(error) = turn_error
                                .or(stream_error)
                                .or(notice_error)
                                .or(request_error)
                                .or(model_error)
                            {
                                process.take();
                                let _ = events.try_send(UiEvent::State {
                                    generation,
                                    state: ConnectionState::Failed(error),
                                });
                            }
                        }
                        Err(error) => {
                            process.take();
                            let _ = events.try_send(UiEvent::State {
                                generation,
                                state: ConnectionState::Failed(error),
                            });
                        }
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadQueue {
                thread_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    child.watch_queue(Some(thread_id.clone()), request_id);
                    let result = child.read_queue(&thread_id);
                    if let Err(mpsc::TrySendError::Full(event)) =
                        events.try_send(UiEvent::QueueList {
                            generation,
                            thread_id,
                            request_id,
                            result,
                        })
                    {
                        child.pending_queue_event = Some(event);
                    }
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::RemoveQueue {
                thread_id,
                queue_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.remove_queue(&thread_id, &queue_id);
                    if queue_remove_should_refresh(&result)
                        && child.watched_queue_thread.as_deref() == Some(thread_id.as_str())
                    {
                        child.queue_refresh_pending = true;
                    }
                    let _ = events.send(UiEvent::QueueRemoved {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::GetQueue {
                thread_id,
                queue_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.get_queue(&thread_id, &queue_id);
                    let _ = events.send(UiEvent::QueueItemRead {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::AddQueue {
                thread_id,
                input,
                client_user_message_id,
                skill_ids,
                auto_compaction,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.add_queue(
                        &thread_id,
                        &input,
                        &client_user_message_id,
                        &skill_ids,
                        auto_compaction,
                    );
                    if queue_add_should_refresh(&result)
                        && child.watched_queue_thread.as_deref() == Some(thread_id.as_str())
                    {
                        child.queue_refresh_pending = true;
                    }
                    let _ = events.send(UiEvent::QueueAdded {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::GetQueueForUpdate {
                thread_id,
                queue_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.get_queue(&thread_id, &queue_id);
                    let _ = events.send(UiEvent::QueueUpdateBodyLoaded {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::UpdateQueue {
                thread_id,
                queue_id,
                input,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.update_queue(&thread_id, &queue_id, &input);
                    if queue_update_should_refresh(&result)
                        && child.watched_queue_thread.as_deref() == Some(thread_id.as_str())
                    {
                        child.queue_refresh_pending = true;
                    }
                    let _ = events.send(UiEvent::QueueUpdated {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::GetQueueForSteer {
                thread_id,
                queue_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.get_queue_for_steer(&thread_id, &queue_id);
                    let _ = events.send(UiEvent::QueueSteerBodyLoaded {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SteerQueue {
                thread_id,
                queue_id,
                expected_turn_id,
                input,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result =
                        child.steer_queue(&thread_id, &queue_id, &expected_turn_id, &input);
                    if queue_steer_should_refresh(&result)
                        && child.watched_queue_thread.as_deref() == Some(thread_id.as_str())
                    {
                        child.queue_refresh_pending = true;
                    }
                    let _ = events.send(UiEvent::QueueSteered {
                        generation,
                        thread_id,
                        queue_id,
                        expected_turn_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::GetQueueForRetry {
                thread_id,
                queue_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.get_queue_for_retry(&thread_id, &queue_id);
                    let _ = events.send(UiEvent::QueueRetryBodyLoaded {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::RetryQueue {
                thread_id,
                queue_id,
                input,
                client_user_message_id,
                skill_ids,
                auto_compaction,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let add_result = child.add_queue_for_retry(
                        &thread_id,
                        &input,
                        &client_user_message_id,
                        &skill_ids,
                        auto_compaction.as_ref(),
                    );
                    let mut refresh = queue_retry_add_should_refresh(&add_result);
                    let result = match add_result {
                        Ok(addition) if addition.id == queue_id => Ok(QueueRetryResult {
                            addition_id: addition.id,
                            deduplicated: addition.deduplicated,
                            outcome: QueueRetryOutcome::DuplicateId,
                        }),
                        Ok(addition) => {
                            let remove_result = child.remove_queue(&thread_id, &queue_id);
                            let outcome = match &remove_result {
                                Ok(_) => QueueRetryOutcome::Retried,
                                Err(error) if error.code == Some(-32602) => {
                                    refresh = true;
                                    QueueRetryOutcome::PartialRejected
                                }
                                Err(_) => QueueRetryOutcome::PartialUnconfirmed,
                            };
                            Ok(QueueRetryResult {
                                addition_id: addition.id,
                                deduplicated: addition.deduplicated,
                                outcome,
                            })
                        }
                        Err(error) => Err(error),
                    };
                    if refresh && child.watched_queue_thread.as_deref() == Some(thread_id.as_str())
                    {
                        child.queue_refresh_pending = true;
                    }
                    let _ = events.send(UiEvent::QueueRetried {
                        generation,
                        thread_id,
                        queue_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadApprovals {
                thread_id,
                request_id,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = child.read_approvals(&thread_id);
                    let _ = events.send(UiEvent::Approvals {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::RespondApproval {
                approval_id,
                approved,
            } => {
                if let Some(child) = process.as_mut() {
                    let result = classify_respond_result(
                        child
                            .respond_approval(&approval_id, approved)
                            .map_err(|error| (error.code, error.data)),
                    );
                    let _ = events.send(UiEvent::ApprovalResponded {
                        generation,
                        approval_id,
                        result,
                    });
                    if let Err(error) = child.collect_notifications() {
                        process.take();
                        let _ = events.try_send(UiEvent::State {
                            generation,
                            state: ConnectionState::Failed(error),
                        });
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadSkills {
                generation: requested,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or(skills::ReadError::Failed)
                        .and_then(HarnessProcess::read_skills);
                    pending_skills = Some(UiEvent::Skills {
                        generation,
                        request_id,
                        result,
                    });
                }
            }
            WorkerCommand::ReadSkillBody {
                generation: requested,
                skill_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or(skills::ReadError::Failed)
                        .and_then(|child| child.read_skill_body(&skill_id));
                    pending_skill_body = Some(UiEvent::SkillBody {
                        generation,
                        skill_id,
                        request_id,
                        result,
                    });
                }
            }
            WorkerCommand::ReadSkillBodyForEdit {
                generation: requested,
                skill_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or(skills::ReadError::Failed)
                        .and_then(|child| child.read_skill_body(&skill_id));
                    pending_skill_edit_body = Some(UiEvent::SkillEditBody {
                        generation,
                        skill_id,
                        request_id,
                        result,
                    });
                }
            }
            WorkerCommand::MutateSkill {
                generation: requested,
                request_id,
                kind,
                target_id,
                method,
                params,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 不可用"))
                        .and_then(|child| child.mutate_skill(kind, &target_id, method, params));
                    pending_skill_mutation = Some(UiEvent::SkillMutated {
                        generation,
                        request_id,
                        kind,
                        target_id,
                        result,
                    });
                }
            }
            WorkerCommand::ReadCapabilities { request_id } => {
                if let Some(child) = process.as_mut() {
                    let (config, tools) = child.read_capabilities();
                    let _ = events.send(UiEvent::Capabilities {
                        generation,
                        request_id,
                        config,
                        tools,
                        session_branch_summary_read: child.session_branch_summary_read,
                        thread_export: child.thread_export,
                        session_leaf: child.session_leaf,
                        session_branch_tree: child.session_branch_tree,
                        session_branch_views: child.session_branch_views,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadReasoning {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| REASONING_READ_FAILED.to_owned())
                        .and_then(|child| child.read_reasoning(&thread_id));
                    let _ = events.send(UiEvent::ReasoningRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SetReasoning {
                generation: requested,
                thread_id,
                effort,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| child.set_reasoning(&thread_id, effort.as_deref()));
                    let _ = events.send(UiEvent::ReasoningSet {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadModelList {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message(MODEL_READ_FAILED))
                        .and_then(|child| child.read_model_list());
                    let _ = events.send(UiEvent::ModelListRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SetThreadModel {
                generation: requested,
                thread_id,
                provider,
                model,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| child.set_thread_model(&thread_id, &provider, &model));
                    let _ = events.send(UiEvent::ThreadModelSet {
                        generation,
                        thread_id,
                        provider,
                        model,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadCompactPlan {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| child.read_compact_plan(&thread_id));
                    let _ = events.send(UiEvent::CompactPlanRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadContextEdit {
                generation: requested,
                thread_id,
                item_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| CONTEXT_EDIT_READ_FAILED.to_owned())
                        .and_then(|child| child.read_context_edit(&thread_id, &item_id));
                    let _ = events.send(UiEvent::ContextEditRead {
                        generation,
                        thread_id,
                        item_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::SubmitContextEdit {
                generation: requested,
                thread_id,
                item_id,
                source_digest,
                replacement_text,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| {
                            child.submit_context_edit(
                                &thread_id,
                                &item_id,
                                &source_digest,
                                replacement_text.as_deref(),
                            )
                        });
                    let _ = events.send(UiEvent::ContextEdited {
                        generation,
                        thread_id,
                        item_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadToolResult {
                generation: requested,
                thread_id,
                item_id,
                reference,
                cursor,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message(TOOL_RESULT_READ_FAILED))
                        .and_then(|child| child.read_tool_result(&reference, cursor.as_deref()));
                    let sha256 = reference.sha256.clone();
                    let _ = events.send(UiEvent::ToolResultRead {
                        generation,
                        thread_id,
                        item_id,
                        sha256,
                        cursor,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadItemContent {
                generation: requested,
                thread_id,
                item_id,
                part,
                reference,
                cursor,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message(CONTENT_READ_FAILED))
                        .and_then(|child| child.read_item_content(&reference, cursor.as_deref()));
                    let sha256 = reference.sha256.clone();
                    let _ = events.send(UiEvent::ItemContentRead {
                        generation,
                        thread_id,
                        item_id,
                        part,
                        sha256,
                        cursor,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadContext {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| CONTEXT_READ_FAILED.to_owned())
                        .and_then(|child| child.read_context(&thread_id));
                    let _ = events.send(UiEvent::ContextRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadExportPreview {
                generation: requested,
                thread_id,
                request,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| child.read_export_preview(&thread_id, request));
                    let _ = events.send(UiEvent::ExportPreviewRead {
                        generation,
                        thread_id,
                        request,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadCompactionJob {
                generation: requested,
                thread_id,
                job_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| "Harness 宿主不可用".to_owned())
                        .and_then(|child| child.read_compaction_job(&job_id));
                    let _ = events.send(UiEvent::CompactionJobRead {
                        generation,
                        thread_id,
                        job_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::StartCompaction {
                generation: requested,
                thread_id,
                through_turn_id,
                source_digest,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| {
                            child.start_compaction(
                                &thread_id,
                                &through_turn_id,
                                &source_digest,
                                None,
                            )
                        });
                    let _ = events.send(UiEvent::CompactionStarted {
                        generation,
                        thread_id,
                        through_turn_id,
                        source_digest,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::AbortCompaction {
                generation: requested,
                thread_id,
                job_id,
                source_digest,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主不可用"))
                        .and_then(|child| {
                            child.abort_compaction(&job_id, &thread_id, &source_digest)
                        });
                    let _ = events.send(UiEvent::CompactionAborted {
                        generation,
                        thread_id,
                        job_id,
                        source_digest,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadTaskCheck {
                generation: requested,
                thread_id,
                kind,
                id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| "Harness 宿主不可用".to_owned())
                        .and_then(|child| child.read_task_check(&thread_id, kind, &id));
                    let _ = events.send(UiEvent::TaskCheckRead {
                        generation,
                        thread_id,
                        kind,
                        id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadRecovery {
                generation: requested,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| recovery::RECOVERY_FAILED.to_owned())
                        .and_then(|child| child.read_recovery());
                    let _ = events.send(UiEvent::RecoveryRead {
                        generation,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadRuntimeResources {
                generation: requested,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| runtime_resources::RESOURCES_FAILED.to_owned())
                        .and_then(|child| child.read_runtime_resources());
                    let _ = events.send(UiEvent::RuntimeResourcesRead {
                        generation,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadConnectionReport {
                generation: requested,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| connection_report::CONNECTION_FAILED.to_owned())
                        .and_then(|child| child.read_connection_report());
                    let _ = events.send(UiEvent::ConnectionReportRead {
                        generation,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadLeafState {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| LEAF_FAILED.to_owned())
                        .and_then(|child| child.read_leaf_state(&thread_id));
                    let _ = events.send(UiEvent::LeafStateRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadBranchEndpoints {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| BRANCHES_FAILED.to_owned())
                        .and_then(|child| child.read_branch_endpoints(&thread_id));
                    let _ = events.send(UiEvent::BranchEndpointsRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadTurn {
                generation: requested,
                thread_id,
                turn_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| TURN_READ_BUSY.to_owned())
                        .and_then(|child| child.read_turn(&thread_id, &turn_id));
                    let _ = events.send(UiEvent::TurnRead {
                        generation,
                        thread_id,
                        turn_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadContinuationPrecheck {
                generation: requested,
                thread_id,
                source_turn_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| CONTINUATION_BUSY.to_owned())
                        .and_then(|child| {
                            child.read_continuation_precheck(&thread_id, &source_turn_id)
                        });
                    let _ = events.send(UiEvent::ContinuationPrecheck {
                        generation,
                        thread_id,
                        source_turn_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadRequestSnapshots {
                generation: requested,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| SNAPSHOT_FAILED.to_owned())
                        .and_then(|child| child.read_request_snapshots());
                    let _ = events.send(UiEvent::RequestSnapshotsRead {
                        generation,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadUsage {
                generation: requested,
                thread_id,
                view,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| usage_error_text(None).to_owned())
                        .and_then(|child| child.read_usage(&thread_id, view));
                    let _ = events.send(UiEvent::UsageRead {
                        generation,
                        thread_id,
                        view,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadBranchSummary {
                generation: requested,
                thread_id,
                entry_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| BRANCH_SUMMARY_FAILED.to_owned())
                        .and_then(|child| child.read_branch_summary(&thread_id, &entry_id));
                    let _ = events.send(UiEvent::BranchSummaryRead {
                        generation,
                        thread_id,
                        entry_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::ReadInstructions {
                generation: requested,
                thread_id,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| instructions::INSTRUCTIONS_READ_FAILED.to_owned())
                        .and_then(|child| child.read_instructions());
                    let _ = events.send(UiEvent::InstructionsRead {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::WriteInstructions {
                generation: requested,
                thread_id,
                content,
                expected_digest,
                request_id,
            } => {
                if requested == generation {
                    let result = process
                        .as_mut()
                        .ok_or_else(|| RpcError::message("Harness 宿主已关闭"))
                        .and_then(|child| {
                            child.write_instructions(&content, expected_digest.as_deref())
                        });
                    let _ = events.send(UiEvent::InstructionsWritten {
                        generation,
                        thread_id,
                        request_id,
                        result,
                    });
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
            WorkerCommand::UnwatchQueue { request_id } => {
                if let Some(child) = process.as_mut() {
                    child.watch_queue(None, request_id);
                }
            }
        }
    }
}

fn render_thread_list(
    ui: &mut Ui<'_>,
    list: &ThreadList,
    selected_thread: Option<&str>,
    turn_states: &HashMap<String, TurnState>,
    selected: &mut Option<String>,
    load_more: &mut Option<(bool, String)>,
    compact: bool,
) {
    if list.loading_first {
        ui.row().gap(8).children(|ui| {
            ui.spinner();
            ui.text("正在读取会话…");
        });
        return;
    }
    if list.rows.is_empty() && list.error.is_none() {
        ui.text(if list.archived {
            "暂无已归档会话"
        } else {
            "暂无会话"
        });
    }
    if !list.rows.is_empty() {
        ui.list(list.rows.len())
            .h_fill()
            .row_key(|row| list.rows[row].id.clone())
            .show(|ui, row| {
                let thread = &list.rows[row];
                ui.key(thread.id.clone(), |ui| {
                    let status = turn_states
                        .get(&thread.id)
                        .map(|state| format!(" · {}", state.status.label()))
                        .unwrap_or_default();
                    let label = if compact && !thread.title.is_empty() {
                        format!("{}{}", thread.title, status)
                    } else {
                        format!("{}  ·  {}{}", thread.title, thread.id, status)
                    };
                    let button = ui.button(label);
                    let button = if selected_thread == Some(thread.id.as_str()) {
                        button.primary()
                    } else {
                        button
                    };
                    if button
                        .aria_label(format!("打开会话 {}", thread.title))
                        .clicked()
                    {
                        *selected = Some(thread.id.clone());
                    }
                });
            });
    }
    if let Some(message) = &list.error {
        ui.alert(message).danger().title("读取会话列表失败");
    }
    if let Some(cursor) = &list.next_cursor {
        if list.rows.len() >= MAX_LOADED_THREADS {
            ui.text("已达到会话加载上限");
        } else if ui
            .button("加载更多")
            .aria_label("加载更多会话")
            .loading(list.loading_more)
            .disabled(list.loading_more || list.refreshing)
            .clicked()
            && !list.loading_more
            && !list.refreshing
        {
            *load_more = Some((list.archived, cursor.clone()));
        }
    }
}

fn live_queue_followup(queue_state: &QueueState, queue_id: &str) -> bool {
    matches!(queue_state, QueueState::Loaded { snapshot, .. } if snapshot.items.iter().any(|item| {
        item.id == queue_id
            && item.kind == queue::QueueKind::FollowUp
            && item.status == QueueStatus::Queued
    }))
}

fn running_turn_id<'a>(
    turn_states: &'a HashMap<String, TurnState>,
    thread_id: &str,
) -> Option<&'a str> {
    turn_states
        .get(thread_id)
        .filter(|state| state.status == TurnStatus::Running)
        .map(TurnState::turn_id)
        .filter(|turn_id| queue_steer_turn_valid(turn_id))
}

fn live_queue_status(queue_state: &QueueState, queue_id: &str) -> Option<QueueStatus> {
    match queue_state {
        QueueState::Loaded { snapshot, .. } => snapshot
            .items
            .iter()
            .find(|item| item.id == queue_id)
            .map(|item| item.status),
        _ => None,
    }
}

fn live_queue_paused_followup(queue_state: &QueueState, queue_id: &str) -> bool {
    match queue_state {
        QueueState::Loaded { snapshot, .. } => snapshot.items.iter().any(|item| {
            item.id == queue_id
                && item.kind == queue::QueueKind::FollowUp
                && item.status == QueueStatus::Paused
        }),
        _ => false,
    }
}

fn render_queue_panel(
    ui: &mut Ui<'_>,
    queue_state: &QueueState,
    remove_busy: bool,
    panel_message: Option<&str>,
    focus_pending: &mut Option<QueueFocusPending>,
    get_busy: bool,
    get_target_id: Option<&str>,
    get_focus_pending: &mut Option<String>,
    retry: &mut bool,
    refresh: &mut bool,
    start_remove: &mut Option<QueueRemoveTarget>,
    start_get: &mut Option<QueueGetTarget>,
    start_update: &mut Option<QueueUpdateTarget>,
    update_busy: bool,
    start_steer: &mut Option<QueueSteerTarget>,
    steer_busy: bool,
    steer_available: bool,
    start_retry: &mut Option<QueueRetryTarget>,
    retry_busy: bool,
) {
    if let Some(message) = panel_message {
        ui.alert(message).danger().title("撤回队列消息");
    }
    match queue_state {
        QueueState::Idle => {
            ui.text("选择会话查看队列");
        }
        QueueState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取队列…");
            });
        }
        QueueState::Failed => {
            ui.alert("队列读取失败").danger();
            if ui.button("重试").aria_label("重试读取队列").clicked() {
                *retry = true;
            }
        }
        QueueState::Loaded {
            snapshot,
            refreshing,
            error,
        } => {
            ui.text(format!(
                "{} 项待处理 · 共 {} 项",
                snapshot.active_items, snapshot.total_items
            ));
            ui.text(format!(
                "排队中 {} · 投递中 {} · 已暂停 {}",
                snapshot.counts.queued, snapshot.counts.delivering, snapshot.counts.paused
            ));
            if snapshot.truncated {
                ui.text("仅显示部分队列记录");
            }
            if !steer_available {
                ui.text("需要当前会话存在已知运行中的回合才能转为当前回合");
            }
            if *refreshing {
                ui.text("正在更新队列…");
            }
            if error.is_some() {
                ui.text("更新失败，显示上次读取");
            }
            let refresh_response = ui
                .button("刷新队列")
                .aria_label("刷新队列")
                .loading(*refreshing)
                .disabled(*refreshing)
                .response();
            if refresh_response.clicked() && !*refreshing {
                *refresh = true;
            }
            let mut remove_buttons: Vec<(String, cpui::Response)> = Vec::new();
            let mut view_buttons: Vec<(String, cpui::Response)> = Vec::new();
            if snapshot.items.is_empty() {
                ui.text("队列为空");
            } else {
                ui.scroll().w_fill().h_fill().gap(8).children(|ui| {
                    for item in &snapshot.items {
                        ui.key(item.id.clone(), |ui| {
                            ui.text(format!(
                                "{} · {} · {}",
                                item.id,
                                item.kind.label(),
                                item.status.label()
                            ));
                            ui.text(item_preview(&item.input));
                            if item.input_truncated {
                                ui.text("正文已截断");
                                let viewing = get_target_id == Some(item.id.as_str());
                                let response = ui
                                    .button("查看正文")
                                    .aria_label(format!("查看队列消息 {} 的正文", item.id))
                                    .loading(get_busy && viewing)
                                    .disabled(get_busy)
                                    .response();
                                if response.clicked() && !get_busy {
                                    *start_get = queue_get_target_for(snapshot, &item.id);
                                }
                                view_buttons.push((item.id.clone(), response));
                            }
                            if item.kind == queue::QueueKind::FollowUp
                                && item.status == QueueStatus::Queued
                            {
                                let response = ui
                                    .button("编辑")
                                    .aria_label(format!("编辑排队消息 {}", item.id))
                                    .disabled(update_busy)
                                    .response();
                                if response.clicked() && !update_busy {
                                    *start_update = queue_update_target_for(snapshot, &item.id);
                                }
                                let steer_response = ui
                                    .button("转为当前回合")
                                    .aria_label(format!("将排队消息 {} 转为当前回合", item.id))
                                    .disabled(steer_busy || !steer_available)
                                    .response();
                                if steer_response.clicked() && !steer_busy && steer_available {
                                    *start_steer = queue_steer_target_for(snapshot, &item.id);
                                }
                            }
                            if item.kind == queue::QueueKind::FollowUp
                                && item.status == QueueStatus::Paused
                            {
                                let response = ui
                                    .button("重试")
                                    .aria_label(format!("重试暂停消息 {}", item.id))
                                    .disabled(retry_busy)
                                    .response();
                                if response.clicked() && !retry_busy {
                                    *start_retry = queue_retry_target_for(snapshot, &item.id);
                                }
                            }
                            if queue_item_removable(item.status) {
                                let response = ui
                                    .button("撤回")
                                    .aria_label(format!("撤回排队消息 {}", item.id))
                                    .disabled(remove_busy)
                                    .response();
                                if response.clicked() && !remove_busy {
                                    *start_remove = queue_remove_target_for(snapshot, &item.id);
                                }
                                remove_buttons.push((item.id.clone(), response));
                            }
                        });
                    }
                });
            }
            if let Some(pending) = focus_pending.take() {
                let current_ids: Vec<String> =
                    remove_buttons.iter().map(|(id, _)| id.clone()).collect();
                let removed_still_present = current_ids.iter().any(|id| id == &pending.removed_id);
                if let Some(target_id) = queue_focus_after_removal(
                    &pending.previous_order,
                    &current_ids,
                    &pending.removed_id,
                ) {
                    if let Some((_, response)) =
                        remove_buttons.iter().find(|(id, _)| *id == target_id)
                    {
                        ui.focus(response);
                    } else {
                        *focus_pending = Some(pending);
                    }
                } else if !removed_still_present {
                    ui.focus(&refresh_response);
                } else {
                    *focus_pending = Some(pending);
                }
            }
            if let Some(pending_id) = get_focus_pending.take() {
                if let Some((_, response)) = view_buttons.iter().find(|(id, _)| *id == pending_id) {
                    ui.focus(response);
                } else {
                    ui.focus(&refresh_response);
                }
            }
        }
    }
}

fn render_queue_remove_dialog(
    ui: &mut Ui<'_>,
    target: &QueueRemoveTarget,
    live_status: Option<QueueStatus>,
    busy: bool,
    message: Option<&str>,
) -> Option<bool> {
    let live_available = live_status.is_some_and(queue_item_removable);
    let mut confirm = false;
    let mut cancelled = false;
    let shown = ui
        .dialog("queue-remove")
        .title("撤回排队消息")
        .children(|ui| {
            let status_text = live_status
                .map(QueueStatus::label)
                .unwrap_or("已不在当前列表");
            ui.text(format!("{} · {}", target.kind.label(), status_text));
            ui.text("撤回后这条消息不会再投递，正文也不会自动恢复。");
            ui.text(target.input.clone());
            if target.input_truncated {
                ui.text("列表只显示前 600 字符；撤回的是内核保存的完整消息。");
            }
            if live_status.is_none() {
                ui.text("这条消息已不在队列中；可能已被投递或撤回。");
            } else if !live_available {
                ui.text(format!(
                    "这条消息{}，已无法撤回。",
                    live_status.expect("checked above").label()
                ));
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("取消").disabled(busy).response();
                let confirm_button = ui
                    .button(if busy {
                        "正在撤回…"
                    } else {
                        "确认撤回"
                    })
                    .danger()
                    .loading(busy)
                    .disabled(busy || !live_available)
                    .response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy {
                    ui.close_dialog("queue-remove");
                    cancelled = true;
                }
                if confirm_button.clicked() && !busy && live_available {
                    confirm = true;
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("queue-remove") {
        cancelled = true;
    }
    if cancelled {
        Some(false)
    } else if confirm {
        Some(true)
    } else {
        None
    }
}

enum QueueUpdateAction {
    Cancel,
    Save,
    Reload,
}

fn compaction_defaults(config: &ConfigSummary) -> Option<CompactionOverride> {
    Some(CompactionOverride {
        enabled: config.compaction_enabled?,
        trigger_percent: u32::try_from(config.compaction_trigger_percent?).ok()?,
        keep_recent_tokens: u32::try_from(config.compaction_keep_recent_tokens?).ok()?,
    })
}

enum ReasoningAction {
    None,
    Close,
    Reload,
    Save(Option<String>),
}

fn render_reasoning_dialog(ui: &mut Ui<'_>, state: &ReasoningState) -> ReasoningAction {
    let mut action = ReasoningAction::None;
    let shown = ui.dialog("reasoning").title("会话推理档位").children(|ui| {
        ui.row()
            .w_fill()
            .items_center()
            .justify_between()
            .gap(12)
            .children(|ui| {
                let close_button = ui.button("关闭").aria_label("关闭会话推理档位").response();
                ui.focus_on_open(&close_button);
                if close_button.clicked() {
                    ui.close_dialog("reasoning");
                    action = ReasoningAction::Close;
                }
            });
        match state {
            ReasoningState::Idle | ReasoningState::Loading => {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取会话推理设置…");
                });
            }
            ReasoningState::Failed(message) => {
                ui.alert(message.as_str()).danger().title("读取失败");
                if ui
                    .button("重新读取")
                    .aria_label("重新读取推理设置")
                    .clicked()
                {
                    action = ReasoningAction::Reload;
                }
            }
            ReasoningState::Loaded {
                settings,
                busy,
                error,
                uncertain,
            } => {
                ui.text(format!("模型：{}", settings.model));
                ui.text(format!(
                    "当前档位：{} · 配置默认：{}",
                    settings.effort.as_deref().unwrap_or("默认"),
                    settings.configured_effort.as_deref().unwrap_or("默认")
                ));
                ui.text(format!(
                    "支持状态：{} · 摘要任务占用：{}",
                    if settings.supported {
                        "支持"
                    } else {
                        "不支持"
                    },
                    if settings.summary_active {
                        "是"
                    } else {
                        "否"
                    }
                ));
                ui.text(format!(
                    "能力来源：{}{}",
                    settings.capability_source,
                    if settings.capability_is_estimate {
                        "（估算）"
                    } else {
                        ""
                    }
                ));
                if let Some(message) = error {
                    ui.alert(message.as_str()).danger();
                }
                if *uncertain {
                    ui.text("上次保存结果未确认；请重新读取核对后再操作。");
                    if ui
                        .button("重新读取")
                        .aria_label("重新读取推理设置")
                        .clicked()
                    {
                        action = ReasoningAction::Reload;
                    }
                } else {
                    ui.row().gap(6).children(|ui| {
                        if ui
                            .button("默认")
                            .aria_label("恢复配置默认推理档位")
                            .disabled(*busy || settings.effort.is_none())
                            .clicked()
                        {
                            action = ReasoningAction::Save(None);
                        }
                        for effort in &settings.available_efforts {
                            let selected = settings.effort.as_deref() == Some(effort.as_str());
                            let button = ui.button(effort);
                            let button = if selected { button.primary() } else { button };
                            if button
                                .aria_label(format!("设置推理档位 {effort}"))
                                .disabled(*busy || selected)
                                .clicked()
                            {
                                action = ReasoningAction::Save(Some(effort.clone()));
                            }
                        }
                    });
                    if *busy {
                        ui.row().gap(8).children(|ui| {
                            ui.spinner();
                            ui.text("正在保存…");
                        });
                    }
                }
            }
        }
    });
    if shown.is_none() && ui.dialog_dismissed("reasoning") {
        action = ReasoningAction::Close;
    }
    action
}

enum ModelAction {
    None,
    Close,
    Reload,
    Select(String, String),
}

fn render_tool_result_dialog(
    ui: &mut Ui<'_>,
    open: bool,
    state: &ToolResultState,
) -> ToolResultAction {
    if !open {
        if ui.is_dialog_open("tool-result") {
            ui.close_dialog("tool-result");
        }
        return ToolResultAction::None;
    }
    let mut action = ToolResultAction::None;
    let busy = matches!(state, ToolResultState::Loading)
        || matches!(state, ToolResultState::Loaded { busy: true, .. });
    let shown = ui.dialog("tool-result").title("工具结果").children(|ui| {
        ui.row()
            .w_fill()
            .items_center()
            .justify_between()
            .gap(12)
            .children(|ui| {
                let close_button = ui.button("关闭").aria_label("关闭工具结果").response();
                ui.focus_on_open(&close_button);
                if close_button.clicked() {
                    ui.close_dialog("tool-result");
                    action = ToolResultAction::Close;
                }
            });
        match state {
            ToolResultState::Idle | ToolResultState::Loading => {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取工具结果…");
                });
            }
            ToolResultState::Failed {
                reference,
                error,
                uncertain,
            } => {
                ui.text(format!(
                    "共 {} 字符，按需读取。每次最多显示 16,384 字符。",
                    reference.character_length
                ));
                ui.alert(error.as_str()).danger();
                if *uncertain {
                    ui.text("上次读取结果未确认；请重新读取核对后再操作，不会自动重试。");
                    if ui
                        .button("重新读取")
                        .aria_label("重新读取工具结果")
                        .clicked()
                    {
                        action = ToolResultAction::Retry;
                    }
                } else if ui
                    .button("重新读取")
                    .aria_label("重新读取工具结果")
                    .clicked()
                {
                    action = ToolResultAction::Retry;
                }
            }
            ToolResultState::Loaded {
                reference,
                chunk,
                cursor,
                history,
                busy,
                error,
                notice,
                whole,
                whole_busy,
                ..
            } => {
                let length = chunk.text.chars().count() as u64;
                let end = chunk.offset + length;
                ui.text(format!(
                    "字符 {}–{} / {}{}",
                    chunk.offset + 1,
                    end,
                    reference.character_length,
                    if chunk.next_cursor.is_none() {
                        " · 已到末尾"
                    } else {
                        ""
                    }
                ));
                if let Some(message) = error {
                    ui.alert(message.as_str()).danger();
                }
                if let Some(message) = notice {
                    ui.text(message.as_str());
                }
                ui.row().gap(8).items_center().children(|ui| {
                    if cursor.is_none()
                        && ui
                            .button("读取第一段")
                            .aria_label("读取工具结果第一段")
                            .disabled(*busy)
                            .clicked()
                    {
                        action = ToolResultAction::First;
                    }
                    if cursor.is_some()
                        && ui
                            .button("上一段")
                            .aria_label("读取工具结果上一段")
                            .disabled(*busy)
                            .clicked()
                    {
                        action = ToolResultAction::Prev;
                    }
                    if chunk.next_cursor.is_some() {
                        if ui
                            .button("下一段")
                            .aria_label("读取工具结果下一段")
                            .disabled(*busy)
                            .clicked()
                        {
                            action = ToolResultAction::Next;
                        }
                    }
                });
                let over_limit = reference.character_length > MAX_WHOLE_RESULT_CHARS;
                ui.row().gap(8).items_center().children(|ui| {
                    if !over_limit
                        && ui
                            .button("复制完整结果")
                            .aria_label("复制完整工具结果")
                            .disabled(*busy || *whole_busy || whole.is_some())
                            .loading(*whole_busy)
                            .clicked()
                    {
                        action = ToolResultAction::CopyWhole;
                    }
                    if ui
                        .button("复制当前分段")
                        .aria_label("复制当前工具结果分段")
                        .clicked()
                    {
                        action = ToolResultAction::CopyChunk;
                    }
                });
                if over_limit {
                    ui.text("结果超过整体复制上限（1,000,000 字符），请分段查看。");
                }
                let _ = history;
                ui.scroll().w_fill().max_h(320).children(|ui| {
                    ui.text(chunk.text.as_str()).selectable();
                });
            }
        }
    });
    if shown.is_none() && ui.dialog_dismissed("tool-result") && !busy {
        action = ToolResultAction::Close;
    }
    action
}

fn render_item_content_dialog(
    ui: &mut Ui<'_>,
    open: bool,
    target: Option<&ItemContentTarget>,
    state: &ItemContentState,
) -> ItemContentAction {
    if !open {
        if ui.is_dialog_open("item-content") {
            ui.close_dialog("item-content");
        }
        return ItemContentAction::None;
    }
    let mut action = ItemContentAction::None;
    let busy = matches!(state, ItemContentState::Loading)
        || matches!(state, ItemContentState::Loaded { busy: true, .. });
    let title = target
        .map(|target| format!("助手{}", target.part_label()))
        .unwrap_or_else(|| "会话内容".to_owned());
    let shown = ui.dialog("item-content").title(title).children(|ui| {
        ui.row()
            .w_fill()
            .items_center()
            .justify_between()
            .gap(12)
            .children(|ui| {
                let close_button = ui.button("关闭").aria_label("关闭会话内容").response();
                ui.focus_on_open(&close_button);
                if close_button.clicked() {
                    ui.close_dialog("item-content");
                    action = ItemContentAction::Close;
                }
            });
        match state {
            ItemContentState::Idle | ItemContentState::Loading => {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取会话内容…");
                });
            }
            ItemContentState::Failed {
                reference,
                error,
                uncertain,
            } => {
                ui.text(format!(
                    "共 {} 字符，按需读取。每次最多显示 16,384 字符。",
                    reference.character_length
                ));
                ui.alert(error.as_str()).danger();
                if *uncertain {
                    ui.text("上次读取结果未确认；请重新读取核对后再操作，不会自动重试。");
                }
                if ui
                    .button("重新读取")
                    .aria_label("重新读取会话内容")
                    .clicked()
                {
                    action = ItemContentAction::Retry;
                }
            }
            ItemContentState::Loaded {
                reference,
                chunk,
                cursor,
                busy,
                error,
                notice,
                whole,
                whole_busy,
                ..
            } => {
                let length = chunk.text.chars().count() as u64;
                let end = chunk.offset + length;
                ui.text(format!(
                    "字符 {}–{} / {}{}",
                    chunk.offset + 1,
                    end,
                    reference.character_length,
                    if chunk.next_cursor.is_none() {
                        " · 已到末尾"
                    } else {
                        ""
                    }
                ));
                if let Some(message) = error {
                    ui.alert(message.as_str()).danger();
                }
                if let Some(message) = notice {
                    ui.text(message.as_str());
                }
                ui.row().gap(8).items_center().children(|ui| {
                    if cursor.is_none()
                        && ui
                            .button("读取第一段")
                            .aria_label("读取会话内容第一段")
                            .disabled(*busy)
                            .clicked()
                    {
                        action = ItemContentAction::First;
                    }
                    if cursor.is_some()
                        && ui
                            .button("上一段")
                            .aria_label("读取会话内容上一段")
                            .disabled(*busy)
                            .clicked()
                    {
                        action = ItemContentAction::Prev;
                    }
                    if chunk.next_cursor.is_some() {
                        if ui
                            .button("下一段")
                            .aria_label("读取会话内容下一段")
                            .disabled(*busy)
                            .clicked()
                        {
                            action = ItemContentAction::Next;
                        }
                    }
                });
                let over_limit = reference.character_length > MAX_WHOLE_CONTENT_CHARS;
                ui.row().gap(8).items_center().children(|ui| {
                    if !over_limit
                        && ui
                            .button("复制完整内容")
                            .aria_label("复制完整会话内容")
                            .disabled(*busy || *whole_busy || whole.is_some())
                            .loading(*whole_busy)
                            .clicked()
                    {
                        action = ItemContentAction::CopyWhole;
                    }
                    if ui
                        .button("复制当前分段")
                        .aria_label("复制当前会话内容分段")
                        .clicked()
                    {
                        action = ItemContentAction::CopyChunk;
                    }
                });
                if over_limit {
                    ui.text("会话内容超过整体读取上限（1,000,000 字符），请分段查看。");
                }
                ui.scroll().w_fill().max_h(320).children(|ui| {
                    ui.text(chunk.text.as_str()).selectable();
                });
            }
        }
    });
    if shown.is_none() && ui.dialog_dismissed("item-content") && !busy {
        action = ItemContentAction::Close;
    }
    action
}

fn render_model_dialog(ui: &mut Ui<'_>, state: &ModelState) -> ModelAction {
    let mut action = ModelAction::None;
    let shown = ui.dialog("model").title("会话模型线路").children(|ui| {
        ui.row()
            .w_fill()
            .items_center()
            .justify_between()
            .gap(12)
            .children(|ui| {
                let close_button = ui.button("关闭").aria_label("关闭会话模型线路").response();
                ui.focus_on_open(&close_button);
                if close_button.clicked() {
                    ui.close_dialog("model");
                    action = ModelAction::Close;
                }
            });
        match state {
            ModelState::Idle | ModelState::Loading => {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取模型线路…");
                });
            }
            ModelState::Failed(message) => {
                ui.alert(message.as_str()).danger().title("读取失败");
                if ui
                    .button("重新读取")
                    .aria_label("重新读取模型线路")
                    .clicked()
                {
                    action = ModelAction::Reload;
                }
            }
            ModelState::Loaded {
                models,
                current,
                busy,
                pending,
                error,
                uncertain,
            } => {
                if let Some((provider, model)) = current {
                    ui.text(format!("当前线路：{provider} · {model}"));
                } else {
                    ui.text("当前线路：未记录");
                }
                if let Some(message) = error {
                    ui.alert(message.as_str()).danger();
                }
                if *uncertain {
                    ui.text("上次切换结果未确认；请重新读取核对后再操作。");
                    if ui
                        .button("重新读取")
                        .aria_label("重新读取模型线路")
                        .clicked()
                    {
                        action = ModelAction::Reload;
                    }
                } else {
                    let available: Vec<&ModelDescriptor> = models
                        .iter()
                        .filter(|entry| entry.configured && entry.available)
                        .collect();
                    if available.is_empty() {
                        ui.text("没有可用模型线路。");
                    } else {
                        for entry in available {
                            let selected = current.as_ref().is_some_and(|(provider, model)| {
                                provider == &entry.provider && model == &entry.id
                            });
                            let label = format!("{} · {}", entry.provider, entry.id);
                            let button = ui.button(label.as_str());
                            let button = if selected { button.primary() } else { button };
                            let detail = entry
                                .capabilities
                                .as_ref()
                                .map(|capabilities| {
                                    format!(
                                        "上下文 {} · 输出 {}{}",
                                        capabilities.context_window,
                                        capabilities.max_output_tokens,
                                        if capabilities.capacity_is_estimate {
                                            "（估算）"
                                        } else {
                                            ""
                                        }
                                    )
                                })
                                .unwrap_or_default();
                            let aria = if detail.is_empty() {
                                format!("切换到模型线路 {}", label)
                            } else {
                                format!("切换到模型线路 {}（{detail}）", label)
                            };
                            if button
                                .aria_label(aria)
                                .disabled(*busy || selected)
                                .clicked()
                            {
                                action =
                                    ModelAction::Select(entry.provider.clone(), entry.id.clone());
                            }
                        }
                    }
                    if *busy {
                        let label = pending
                            .as_ref()
                            .map(|(provider, model)| format!("正在切换到 {provider} · {model}…"))
                            .unwrap_or_else(|| "正在切换…".to_owned());
                        ui.row().gap(8).children(|ui| {
                            ui.spinner();
                            ui.text(label.as_str());
                        });
                    }
                }
            }
        }
    });
    if shown.is_none() && ui.dialog_dismissed("model") {
        action = ModelAction::Close;
    }
    action
}

fn render_auto_compaction_dialog(ui: &mut Ui<'_>, state: &mut AutoCompactionState) -> bool {
    let mut closed = false;
    let mut applied = false;
    let mut cleared = false;
    let shown = ui
        .dialog("auto-compaction")
        .title("下一回合自动压缩覆盖")
        .children(|ui| {
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    let close_button = ui.button("关闭").aria_label("关闭自动压缩覆盖").response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() {
                        ui.close_dialog("auto-compaction");
                        closed = true;
                    }
                });
            ui.text("只作用于下一条发送（直接发送或排队），不修改会话或全局配置。");
            ui.row().gap(8).items_center().children(|ui| {
                if ui
                    .toggle(&mut state.draft.enabled, "开启自动压缩")
                    .changed()
                {
                    state.dirty = true;
                }
            });
            ui.row().gap(8).items_center().children(|ui| {
                ui.text("触发阈值（%）");
                if ui
                    .text_input(&mut state.draft.trigger_percent)
                    .placeholder("1 - 100")
                    .changed()
                {
                    state.dirty = true;
                }
            });
            ui.row().gap(8).items_center().children(|ui| {
                ui.text("近期保留目标（token）");
                if ui
                    .text_input(&mut state.draft.keep_recent_tokens)
                    .placeholder("1 - 1000000")
                    .changed()
                {
                    state.dirty = true;
                }
            });
            if let Some(message) = &state.error {
                ui.alert(message.as_str()).danger();
            }
            ui.row().gap(8).children(|ui| {
                if ui
                    .button("应用到下一条")
                    .aria_label("应用自动压缩覆盖")
                    .clicked()
                {
                    applied = true;
                }
                if ui
                    .button("清除覆盖")
                    .aria_label("清除自动压缩覆盖")
                    .clicked()
                {
                    cleared = true;
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("auto-compaction") {
        closed = true;
    }
    if applied {
        let _ = state.apply();
    }
    if cleared {
        state.clear();
    }
    closed
}

fn render_queue_update_dialog(
    ui: &mut Ui<'_>,
    target: &QueueUpdateTarget,
    input: &mut String,
    busy: bool,
    loading: bool,
    uncertain: bool,
    message: Option<&str>,
    live_status: Option<QueueStatus>,
) -> Option<QueueUpdateAction> {
    let mut action = None;
    let eligible = live_status == Some(QueueStatus::Queued);
    let chars = input.chars().count();
    let shown = ui
        .dialog("queue-update")
        .title("编辑排队消息")
        .children(|ui| {
            ui.text(format!("队列消息 {}", target.id));
            if loading {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取完整正文…");
                });
            } else if uncertain {
                ui.text("编辑结果需要核对队列中的当前正文。");
            } else {
                ui.text_input(input)
                    .placeholder("输入要投递的正文")
                    .multiline(6)
                    .w_fill();
                ui.text(format!("{chars} / {MAX_QUEUE_INPUT_CHARS}"));
            }
            if !eligible {
                ui.alert("这条消息已不在排队状态，不能编辑。请刷新队列核对状态。")
                    .danger();
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("取消").disabled(busy || loading).response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy && !loading {
                    ui.close_dialog("queue-update");
                    action = Some(QueueUpdateAction::Cancel);
                }
                if uncertain {
                    if ui
                        .button("刷新核对")
                        .loading(loading)
                        .disabled(loading || busy)
                        .clicked()
                    {
                        action = Some(QueueUpdateAction::Reload);
                    }
                } else {
                    let save_button = ui
                        .button(if busy {
                            "正在保存…"
                        } else {
                            "保存修改"
                        })
                        .primary()
                        .loading(busy)
                        .disabled(
                            busy || loading
                                || !eligible
                                || input.trim().is_empty()
                                || chars > MAX_QUEUE_INPUT_CHARS,
                        )
                        .response();
                    if save_button.clicked()
                        && !busy
                        && !loading
                        && eligible
                        && !input.trim().is_empty()
                        && chars <= MAX_QUEUE_INPUT_CHARS
                    {
                        action = Some(QueueUpdateAction::Save);
                    }
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("queue-update") && !busy && !loading {
        Some(QueueUpdateAction::Cancel)
    } else {
        action
    }
}

enum QueueSteerAction {
    Cancel,
    Send,
    Reload,
}

fn render_queue_steer_dialog(
    ui: &mut Ui<'_>,
    target: &QueueSteerTarget,
    source: Option<&QueueSteerSource>,
    running_turn_id: Option<&str>,
    live_queued_followup: bool,
    busy: bool,
    loading: bool,
    uncertain: bool,
    message: Option<&str>,
) -> Option<QueueSteerAction> {
    let mut action = None;
    let expected_turn_id = target.expected_turn_id.as_deref();
    let turn_matches = expected_turn_id.is_some() && expected_turn_id == running_turn_id;
    let source_eligible = source.is_some_and(queue_steer_source_eligible);
    let can_send = queue_steer_can_send(
        source,
        expected_turn_id,
        running_turn_id,
        live_queued_followup,
    );
    let needs_reload = source.is_none() || uncertain || !source_eligible;
    let shown = ui
        .dialog("queue-steer")
        .title("转为当前回合")
        .children(|ui| {
            ui.text(format!("队列消息 {}", target.id));
            if let Some(turn_id) = expected_turn_id {
                ui.text(format!("目标回合 {turn_id}"));
            }
            if loading {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在核对完整正文与队列状态…");
                });
            } else if uncertain {
                ui.text("转为当前回合的结果尚未确认，请刷新队列并核对状态。");
            } else if source.is_some() && source_eligible {
                ui.text("消息将在当前回合结束时优先作为转向投递。");
            }
            if !live_queued_followup {
                ui.alert("这条消息已不在排队状态，不能转为当前回合。")
                    .danger();
            } else if !turn_matches && !loading && !uncertain {
                ui.alert("目标回合已经结束或发生变化，不能转为当前回合。")
                    .danger();
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("取消").disabled(busy || loading).response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy && !loading {
                    ui.close_dialog("queue-steer");
                    action = Some(QueueSteerAction::Cancel);
                }
                if needs_reload {
                    if ui
                        .button("刷新核对")
                        .loading(loading)
                        .disabled(loading || busy)
                        .clicked()
                        && !loading
                        && !busy
                    {
                        action = Some(QueueSteerAction::Reload);
                    }
                } else {
                    let send_button = ui
                        .button(if busy {
                            "正在提交…"
                        } else {
                            "转为当前回合"
                        })
                        .primary()
                        .loading(busy)
                        .disabled(busy || loading || !can_send)
                        .response();
                    if send_button.clicked() && !busy && !loading && can_send {
                        action = Some(QueueSteerAction::Send);
                    }
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("queue-steer") && !busy && !loading {
        Some(QueueSteerAction::Cancel)
    } else {
        action
    }
}

enum QueueRetryAction {
    Cancel,
    Reload,
    Retry,
}

fn render_queue_retry_dialog(
    ui: &mut Ui<'_>,
    target: &QueueRetryTarget,
    source: Option<&QueueRetrySource>,
    live_paused_followup: bool,
    has_client_id: bool,
    busy: bool,
    loading: bool,
    uncertain: bool,
    message: Option<&str>,
) -> Option<QueueRetryAction> {
    let mut action = None;
    let source_eligible = source.is_some_and(queue_retry_source_eligible);
    let can_retry = live_paused_followup && source_eligible && has_client_id;
    let needs_reload = source.is_none() || uncertain || !source_eligible;
    let shown = ui
        .dialog("queue-retry")
        .title("重试暂停消息")
        .children(|ui| {
            ui.text(format!("队列消息 {}", target.id));
            if loading {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在核对完整正文与暂停原因…");
                });
            } else if uncertain {
                ui.text("重试结果尚未确认，请刷新队列并核对状态。");
            } else if source_eligible {
                ui.text("将按原正文、技能与自动压缩设置重新入队，再撤回原暂停项。");
            }
            if !live_paused_followup {
                ui.alert("这条消息已不在暂停状态，不能重试。").danger();
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("取消").disabled(busy || loading).response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy && !loading {
                    ui.close_dialog("queue-retry");
                    action = Some(QueueRetryAction::Cancel);
                }
                if needs_reload {
                    if ui
                        .button("刷新核对")
                        .loading(loading)
                        .disabled(loading || busy)
                        .clicked()
                        && !loading
                        && !busy
                    {
                        action = Some(QueueRetryAction::Reload);
                    }
                } else {
                    let retry_button = ui
                        .button(if busy { "正在重试…" } else { "重试" })
                        .primary()
                        .loading(busy)
                        .disabled(busy || loading || !can_retry)
                        .response();
                    if retry_button.clicked() && !busy && !loading && can_retry {
                        action = Some(QueueRetryAction::Retry);
                    }
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("queue-retry") && !busy && !loading {
        Some(QueueRetryAction::Cancel)
    } else {
        action
    }
}

fn render_queue_get_dialog(
    ui: &mut Ui<'_>,
    target: &QueueGetTarget,
    detail: Option<&QueueItemDetail>,
    busy: bool,
    error: Option<&str>,
) -> bool {
    let mut closed = false;
    let shown = ui
        .dialog("queue-get")
        .title("查看队列消息正文")
        .children(|ui| {
            let (kind, status) = detail
                .map(|detail| (detail.kind, detail.status))
                .unwrap_or((target.kind, target.status));
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    ui.text(format!("{} · {}", kind.label(), status.label()));
                    let close_button = ui.button("关闭").aria_label("关闭正文").response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() {
                        ui.close_dialog("queue-get");
                        closed = true;
                    }
                });
            match detail {
                Some(detail) => {
                    ui.scroll().w_fill().max_h(420).children(|ui| {
                        ui.text(detail.input.as_str()).selectable();
                    });
                    if detail.input_truncated {
                        ui.text("内核返回的正文仍超过上限，已截断。");
                    }
                }
                None => {
                    ui.scroll().w_fill().max_h(420).children(|ui| {
                        ui.text(target.preview.as_str()).selectable();
                    });
                    if busy {
                        ui.row().gap(8).children(|ui| {
                            ui.spinner();
                            ui.text("正在读取正文…");
                        });
                    }
                }
            }
            if let Some(message) = error {
                ui.alert(message).danger();
            }
        });
    if shown.is_none() && ui.dialog_dismissed("queue-get") {
        closed = true;
    }
    closed
}

fn render_search_panel(
    ui: &mut Ui<'_>,
    search: &mut SearchState,
    contains_thread: &dyn Fn(&str) -> bool,
) -> Option<String> {
    ui.text_input(&mut search.query)
        .placeholder("输入关键词搜索会话内容")
        .submitted();
    if ui
        .button("搜索")
        .aria_label("搜索会话内容")
        .loading(search.searching)
        .disabled(search.searching || !search_query_valid(&search.query))
        .clicked()
        && search_query_valid(&search.query)
        && !search.searching
    {
        search.pending_query = Some(search.query.trim().to_owned());
    }
    if let Some(message) = &search.error {
        ui.alert(message).danger().title("搜索失败");
    }
    if search.click_miss {
        ui.text("该会话不在当前列表，请刷新会话列表后再试");
    }
    match &search.results {
        None => {
            if search.searching {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在搜索…");
                });
            } else {
                ui.text("输入关键词搜索历史会话内容");
            }
        }
        Some(results) => {
            if results.truncated {
                ui.text("仅显示部分结果");
            }
            if results.matches.is_empty() {
                ui.text("未找到匹配的会话内容");
            } else {
                let mut opened = None;
                ui.scroll().w_fill().h_fill().gap(8).children(|ui| {
                    for item in &results.matches {
                        ui.key(item.item_id.clone(), |ui| {
                            let title = if item.thread_title.is_empty() {
                                "未命名会话".to_owned()
                            } else {
                                item.thread_title.clone()
                            };
                            let branch = match item.on_branch {
                                Some(true) => "",
                                Some(false) => " · 其他分支",
                                None => "",
                            };
                            ui.text(format!(
                                "{} · {} · {}{}",
                                title,
                                item.role.label(),
                                item.snippet,
                                branch
                            ));
                            if ui
                                .button("打开会话")
                                .aria_label(format!("打开会话 {}", title))
                                .clicked()
                            {
                                if contains_thread(&item.thread_id) {
                                    opened = Some(item.thread_id.clone());
                                } else {
                                    search.click_miss = true;
                                }
                            }
                        });
                    }
                });
                return opened;
            }
        }
    }
    None
}

fn usage_tokens(value: Option<u64>) -> String {
    match value {
        Some(value) => value.to_string(),
        None => "—".to_owned(),
    }
}

fn render_usage_bucket(ui: &mut Ui<'_>, title: &str, bucket: &usage::UsageBucket) {
    ui.text(format!(
        "{title}：{} 次请求 · 输入 {} · 未缓存输入 {} · 输出 {} · 缓存读 {} · 缓存写 {} · 推理 {}",
        bucket.requests,
        bucket.prompt_tokens,
        bucket.uncached_input_tokens,
        bucket.output_tokens,
        usage_tokens(bucket.cache_read_tokens),
        usage_tokens(bucket.cache_write_tokens),
        usage_tokens(bucket.reasoning_tokens),
    ));
    if bucket.unreported_requests > 0 {
        ui.text(format!(
            "provider 未上报用量 {} 次：这些请求没有 token 数据，不按 0 计入。",
            bucket.unreported_requests
        ));
    }
    if !bucket.unverified_reasons.is_empty() {
        let reasons: Vec<String> = bucket
            .unverified_reasons
            .iter()
            .map(|(reason, count)| format!("{} {count}", usage_display_text(reason)))
            .collect();
        ui.text(format!("未验证原因：{}", reasons.join(" · ")));
    }
}

fn render_usage_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    view: UsageView,
    state: &UsageState,
    selected_view: &mut UsageView,
    refresh: &mut bool,
) {
    let mut switched = false;
    ui.row().gap(8).children(|ui| {
        let log = ui.button("全部记录");
        let log = if view == UsageView::Log {
            log.primary()
        } else {
            log
        };
        if log.aria_label("查看全部记录用量").clicked() && view != UsageView::Log {
            *selected_view = UsageView::Log;
            switched = true;
        }
        let branch = ui.button("当前分支");
        let branch = if view == UsageView::Branch {
            branch.primary()
        } else {
            branch
        };
        if branch.aria_label("查看当前分支用量").clicked() && view != UsageView::Branch {
            *selected_view = UsageView::Branch;
            switched = true;
        }
    });
    if selected_thread.is_none() {
        ui.text("选择一个会话后查看用量");
        return;
    }
    if switched {
        *refresh = true;
    }
    let refreshing = matches!(
        state,
        UsageState::Loaded {
            refreshing: true,
            ..
        }
    );
    if ui
        .button("刷新用量")
        .aria_label("刷新会话用量")
        .loading(refreshing)
        .clicked()
        && !refreshing
    {
        *refresh = true;
    }
    match state {
        UsageState::Idle => {
            ui.text("读取用量");
        }
        UsageState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取用量…");
            });
        }
        UsageState::Failed(message) => {
            ui.alert(message).danger().title("读取用量失败");
            if ui.button("重试").aria_label("重试读取用量").clicked() {
                *refresh = true;
            }
        }
        UsageState::Loaded {
            snapshot,
            refreshing,
            error,
        } if snapshot.view != view => {
            if error.is_none() {
                ui.row().gap(8).children(|ui| {
                    ui.spinner();
                    ui.text("正在读取用量…");
                });
            } else if let Some(message) = error {
                ui.alert(message).danger().title("读取用量失败");
            }
            let _ = refreshing;
        }
        UsageState::Loaded {
            snapshot,
            refreshing,
            error,
        } => {
            if *refreshing {
                ui.text("正在更新用量…");
            }
            if let Some(message) = error {
                ui.alert(message).danger().title("更新失败，显示上次读取");
            }
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                ui.text("费用：未计价");
                render_usage_bucket(ui, "合计", &snapshot.totals);
                render_usage_bucket(ui, "摘要任务", &snapshot.summary_tasks);
                if let Some(cache) = &snapshot.cache_waste {
                    ui.text(format!(
                        "缓存未命中：{} 次 / {} token（仅统计超过 1024 token 的未命中）",
                        cache.miss_count, cache.missed_tokens
                    ));
                    if let Some(compaction) = &cache.compaction {
                        ui.text(format!(
                            "其中压缩导致：{} 次 · 压缩前输入 {}（缓存读 {}）→ 压缩后输入 {}（缓存读 {}）",
                            compaction.count,
                            compaction.before_prompt_tokens,
                            compaction.before_cache_read_tokens,
                            compaction.after_prompt_tokens,
                            compaction.after_cache_read_tokens
                        ));
                    }
                } else if snapshot.view == UsageView::Branch {
                    ui.text("缓存未命中只在“全部记录”视图统计；旧内核不返回该统计。");
                }
                if let Some(jobs) = &snapshot.summary_jobs {
                    let suffix = if jobs.truncated {
                        format!("，仅显示最近 {}", jobs.jobs.len())
                    } else {
                        String::new()
                    };
                    ui.heading(format!("摘要任务明细：共 {}{}", jobs.count, suffix));
                    for job in &jobs.jobs {
                        let kind = match job.kind {
                            Some("compaction") => "压缩",
                            Some("branchSummary") => "分支摘要",
                            _ => "摘要任务",
                        };
                        let state = if job.active { " · 进行中" } else { "" };
                        ui.text(format!(
                            "{kind} {}{state}：{} 次请求 · 输入 {} · 输出 {} · 缓存读 {}",
                            usage_display_text(&job.job_id),
                            job.bucket.requests,
                            job.bucket.prompt_tokens,
                            job.bucket.output_tokens,
                            usage_tokens(job.bucket.cache_read_tokens)
                        ));
                    }
                }
                let count_note = if snapshot.truncated {
                    format!(
                        "，仅显示前 {} 个",
                        snapshot.turns.len()
                    )
                } else {
                    String::new()
                };
                ui.heading(format!(
                    "每回合用量：{} 个回合有记录{}",
                    snapshot.turn_count, count_note
                ));
                if !snapshot.turns.is_empty() {
                    ui.list(snapshot.turns.len())
                    .row_key(|row| snapshot.turns[row].turn_id.clone())
                    .show(|ui, row| {
                        let turn = &snapshot.turns[row];
                        let models = if turn.models.is_empty() {
                            "未知模型".to_owned()
                        } else {
                            turn.models
                                .iter()
                                .map(|model| usage_display_text(model))
                                .collect::<Vec<_>>()
                                .join(" / ")
                        };
                        let status = match turn.status {
                            Some("running") => " · 进行中",
                            Some("interrupted") => " · 已中断",
                            Some("blocked") => " · 已阻止",
                            Some("error") => " · 失败",
                            _ => "",
                        };
                        ui.text(format!(
                            "{} · {models}{status}",
                            usage_display_text(&turn.turn_id)
                        ));
                        ui.text(format!(
                            "请求 {} · 输入 {} · 未缓存 {} · 输出 {} · 缓存读 {} · 缓存写 {} · 推理 {}",
                            turn.bucket.requests,
                            turn.bucket.prompt_tokens,
                            turn.bucket.uncached_input_tokens,
                            turn.bucket.output_tokens,
                            usage_tokens(turn.bucket.cache_read_tokens),
                            usage_tokens(turn.bucket.cache_write_tokens),
                            usage_tokens(turn.bucket.reasoning_tokens)
                        ));
                        if turn.bucket.unreported_requests > 0 {
                            ui.text(format!(
                                "provider 未上报用量 {} 次",
                                turn.bucket.unreported_requests
                            ));
                        }
                    });
                }
            });
        }
    }
}

fn render_context_edit_dialog(
    ui: &mut Ui<'_>,
    open: bool,
    item_id: &mut String,
    input: &mut String,
    state: &ContextEditState,
) -> ContextEditAction {
    if !open {
        if ui.is_dialog_open("context-edit") {
            ui.close_dialog("context-edit");
        }
        return ContextEditAction::None;
    }
    let mut action = ContextEditAction::None;
    let busy = matches!(state, ContextEditState::Loading)
        || matches!(state, ContextEditState::Loaded { busy: true, .. });
    let shown = ui
        .dialog("context-edit")
        .title("编辑上下文消息")
        .children(|ui| {
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    ui.text("提交前会核对消息摘要");
                    let close_button = ui
                        .button("关闭")
                        .aria_label("关闭编辑上下文消息")
                        .disabled(busy)
                        .response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() && !busy {
                        ui.close_dialog("context-edit");
                        action = ContextEditAction::Close;
                    }
                });
            match state {
                ContextEditState::Idle | ContextEditState::Failed(_) => {
                    if let ContextEditState::Failed(message) = state {
                        ui.alert(message.as_str()).danger().title("读取失败");
                    }
                    ui.text_input(item_id).placeholder("输入消息标识").w_fill();
                    let valid = valid_item_id(item_id.trim());
                    ui.row().gap(8).justify_end().children(|ui| {
                        if ui
                            .button("读取消息")
                            .aria_label("读取上下文消息")
                            .disabled(!valid || busy)
                            .clicked()
                            && valid
                        {
                            action = ContextEditAction::Reload;
                        }
                    });
                }
                ContextEditState::Loading => {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在读取消息编辑状态…");
                    });
                }
                ContextEditState::Loaded {
                    view,
                    busy,
                    uncertain,
                    error,
                    notice,
                } => {
                    ui.text(format!("消息：{}", view.item_id));
                    ui.text(format!(
                        "可编辑：{} · 已排除：{}",
                        if view.can_edit { "是" } else { "否" },
                        if view.excluded { "是" } else { "否" }
                    ));
                    if let Some(reason) = &view.reason {
                        ui.text(reason.as_str());
                    }
                    ui.text("原始正文：");
                    ui.scroll().w_fill().max_h(160).children(|ui| {
                        ui.text(view.original_text.as_str()).selectable();
                    });
                    if let Some(current) = &view.current_text {
                        ui.text("当前正文：");
                        ui.scroll().w_fill().max_h(160).children(|ui| {
                            ui.text(current.as_str()).selectable();
                        });
                    }
                    if let Some(message) = notice {
                        ui.text(message.as_str());
                    }
                    if let Some(message) = error {
                        ui.alert(message.as_str()).danger();
                    }
                    if *uncertain {
                        ui.text("上次提交结果未确认；请重新读取核对后再操作。");
                    } else if view.can_edit {
                        ui.text_input(input)
                            .placeholder("输入替换正文")
                            .multiline(8)
                            .w_fill();
                        let chars = input.chars().count();
                        ui.text(format!(
                            "{chars} / {} 字符 · {} / {} 字节",
                            context_edit::MAX_REPLACEMENT_CHARS,
                            input.len(),
                            context_edit::MAX_REPLACEMENT_BYTES
                        ));
                    } else {
                        ui.text("当前消息不可编辑。");
                    }
                    ui.row().gap(8).justify_end().children(|ui| {
                        if ui
                            .button("重新读取")
                            .aria_label("重新读取上下文消息")
                            .disabled(*busy)
                            .clicked()
                            && !*busy
                        {
                            action = ContextEditAction::Reload;
                        }
                        if !*uncertain && view.can_edit {
                            if ui
                                .button("保存替换")
                                .aria_label("保存替换正文")
                                .disabled(*busy || !replacement_text_ok(input))
                                .loading(*busy)
                                .clicked()
                                && !*busy
                                && replacement_text_ok(input)
                            {
                                action = ContextEditAction::Submit(Some(input.clone()));
                            }
                            if ui
                                .button("排除消息")
                                .aria_label("排除该消息")
                                .disabled(*busy)
                                .clicked()
                                && !*busy
                            {
                                action = ContextEditAction::Submit(None);
                            }
                        }
                    });
                }
            }
        });
    if shown.is_none() && ui.dialog_dismissed("context-edit") && !busy {
        action = ContextEditAction::Close;
    }
    action
}

enum CompactionDialogAction {
    None,
    Close,
    Reload,
    Confirm,
}

fn render_compaction_start_dialog(
    ui: &mut Ui<'_>,
    target: &CompactionStartTarget,
    busy: bool,
    uncertain: bool,
    message: Option<&str>,
) -> CompactionDialogAction {
    let mut action = CompactionDialogAction::None;
    let shown = ui
        .dialog("compaction-start")
        .title("开始手动整理")
        .children(|ui| {
            ui.text(format!("会话：{}", compact_plan_display(&target.thread_id)));
            ui.text(format!(
                "截断到回合：{}",
                compact_plan_display(&target.through_turn_id)
            ));
            ui.text(format!(
                "来源条目 {} · 保留条目 {} · 估算保留 {} token",
                target.source_item_count,
                target.retained_item_count,
                target.estimated_retained_tokens
            ));
            if uncertain {
                ui.text("开始整理结果未确认，请先重新预览压缩计划并核对摘要任务。");
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("取消").disabled(busy).response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy {
                    ui.close_dialog("compaction-start");
                    action = CompactionDialogAction::Close;
                }
                if uncertain {
                    if ui.button("重新预览计划").disabled(busy).clicked() && !busy {
                        action = CompactionDialogAction::Reload;
                    }
                } else if ui
                    .button("确认开始整理")
                    .primary()
                    .loading(busy)
                    .disabled(busy)
                    .clicked()
                    && !busy
                {
                    action = CompactionDialogAction::Confirm;
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("compaction-start") && !busy {
        CompactionDialogAction::Close
    } else {
        action
    }
}

fn render_compaction_abort_dialog(
    ui: &mut Ui<'_>,
    target: &CompactionAbortTarget,
    busy: bool,
    uncertain: bool,
    message: Option<&str>,
) -> CompactionDialogAction {
    let mut action = CompactionDialogAction::None;
    let shown = ui
        .dialog("compaction-abort")
        .title("取消摘要任务")
        .children(|ui| {
            ui.text(format!("摘要任务：{}", target.job_id));
            ui.text(format!("会话：{}", compact_plan_display(&target.thread_id)));
            if uncertain {
                ui.text("取消结果未确认，请先重新读取摘要任务核对状态。");
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel_button = ui.button("返回").disabled(busy).response();
                ui.focus_on_open(&cancel_button);
                if cancel_button.clicked() && !busy {
                    ui.close_dialog("compaction-abort");
                    action = CompactionDialogAction::Close;
                }
                if uncertain {
                    if ui.button("重新读取任务").disabled(busy).clicked() && !busy {
                        action = CompactionDialogAction::Reload;
                    }
                } else if ui
                    .button("确认取消摘要")
                    .danger()
                    .loading(busy)
                    .disabled(busy)
                    .clicked()
                    && !busy
                {
                    action = CompactionDialogAction::Confirm;
                }
            });
        });
    if shown.is_none() && ui.dialog_dismissed("compaction-abort") && !busy {
        CompactionDialogAction::Close
    } else {
        action
    }
}

fn render_context_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    state: &ContextState,
    refresh: &mut bool,
    instructions_open: &mut bool,
    refresh_instructions: &mut bool,
    session_branch_summary_read: bool,
    branch_summary_request: &mut Option<String>,
    compact_plan_state: &CompactPlanState,
    compact_plan_request: &mut bool,
    compaction_start_open: &mut bool,
    context_edit_open: &mut bool,
) {
    if selected_thread.is_none() {
        ui.text("选择一个会话后查看上下文预算");
        return;
    }
    let refreshing = matches!(
        state,
        ContextState::Loaded {
            refreshing: true,
            ..
        }
    );
    if ui
        .button("预览压缩计划")
        .aria_label("预览压缩计划")
        .loading(matches!(compact_plan_state, CompactPlanState::Loading))
        .clicked()
    {
        *compact_plan_request = true;
    }
    if ui.button("编辑消息").aria_label("编辑上下文消息").clicked() {
        *context_edit_open = true;
    }
    if ui
        .button("刷新上下文预算")
        .aria_label("刷新上下文预算")
        .loading(refreshing)
        .clicked()
        && !refreshing
    {
        *refresh = true;
    }
    match state {
        ContextState::Idle => {
            ui.text("读取上下文预算");
        }
        ContextState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取上下文预算…");
            });
        }
        ContextState::Failed(message) => {
            ui.alert(message).danger().title("读取上下文预算失败");
            if ui.button("重试").aria_label("重试读取上下文预算").clicked() {
                *refresh = true;
            }
        }
        ContextState::Loaded {
            snapshot,
            refreshing,
            error,
        } => {
            if *refreshing {
                ui.text("正在更新上下文预算…");
            }
            if let Some(message) = error {
                ui.alert(message).danger().title("更新失败，显示上次读取");
            }
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                render_context_snapshot(
                    ui,
                    snapshot,
                    instructions_open,
                    refresh_instructions,
                    session_branch_summary_read,
                    branch_summary_request,
                );
                render_compact_plan_panel(ui, compact_plan_state, compaction_start_open);
            });
        }
    }
    if !matches!(state, ContextState::Loaded { .. }) {
        render_compact_plan_panel(ui, compact_plan_state, compaction_start_open);
    }
}

fn render_compact_plan_panel(
    ui: &mut Ui<'_>,
    state: &CompactPlanState,
    start_requested: &mut bool,
) {
    match state {
        CompactPlanState::Idle => {}
        CompactPlanState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取压缩计划…");
            });
        }
        CompactPlanState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取压缩计划失败");
        }
        CompactPlanState::Loaded(plan) => {
            ui.text("压缩计划预览（只读，不会启动或修改压缩）");
            ui.text(format!(
                "来源条目 {} · 保留条目 {} · 估算保留 {} token",
                plan.source_item_count, plan.retained_item_count, plan.estimated_retained_tokens
            ));
            ui.text(format!(
                "保留回合 {} · 首条保留条目 {}",
                plan.retained_turn_ids.len(),
                plan.first_kept_item_id.as_deref().unwrap_or("无")
            ));
            if plan.retention_usage_applied {
                ui.text(format!(
                    "已使用 {} 个用量锚点校准",
                    plan.retention_usage_anchor_count
                ));
            }
            ui.text(format!(
                "截断到回合 {} · 来源条目 {} 至 {}",
                compact_plan_display(&plan.through_turn_id),
                compact_plan_display(&plan.first_item_id),
                compact_plan_display(&plan.last_item_id)
            ));
            if ui
                .button("开始整理")
                .aria_label("开始手动整理")
                .primary()
                .clicked()
            {
                *start_requested = true;
            }
        }
    }
}

fn compact_plan_display(value: &str) -> String {
    value
        .chars()
        .filter(|character| {
            !character.is_control()
                && !matches!(
                    character,
                    '\u{061c}'
                        | '\u{200e}'
                        | '\u{200f}'
                        | '\u{202a}'..='\u{202e}'
                        | '\u{2066}'..='\u{206f}'
                )
        })
        .collect()
}

fn render_context_snapshot(
    ui: &mut Ui<'_>,
    snapshot: &ContextSnapshot,
    instructions_open: &mut bool,
    refresh_instructions: &mut bool,
    session_branch_summary_read: bool,
    branch_summary_request: &mut Option<String>,
) {
    let source_label = match snapshot.request_source {
        "active" => "当前回合",
        "preview" => "预览",
        _ => "默认",
    };
    ui.text(format!("请求来源：{source_label}"));
    if snapshot.context_window > 0 {
        ui.progress(snapshot.estimated_input_tokens as f64 / snapshot.context_window as f64);
    }
    ui.text(format!(
        "估算输入：{} / 上下文窗口 {} token",
        snapshot.estimated_input_tokens, snapshot.context_window
    ));
    if snapshot.input_budget < 0 {
        ui.text(format!(
            "无可用输入预算（{} token，输出预留 {}）",
            snapshot.input_budget, snapshot.output_reserve
        ));
    } else {
        ui.text(format!(
            "输入预算：{} token（输出预留 {}）",
            snapshot.input_budget, snapshot.output_reserve
        ));
    }
    ui.text(format!(
        "输出请求：{} / 模型上限 {} token",
        snapshot.requested_output_tokens, snapshot.model_max_output_tokens
    ));
    ui.text(format!("消息数：{}", snapshot.message_count));
    ui.text(format!(
        "预算状态：{}",
        if snapshot.within_budget {
            "在预算内"
        } else {
            "超出预算"
        }
    ));
    ui.text(format!("模型：{} · {}", snapshot.provider, snapshot.model));
    ui.text(format!(
        "估算方式：{} · 能力来源：{}",
        snapshot.estimate_method, snapshot.capability_source
    ));
    if snapshot.capacity_is_estimate {
        ui.text("模型容量为估算值");
    }
    ui.text(format!(
        "用量校准：{}",
        if snapshot.usage_applied {
            "已应用"
        } else {
            "未应用"
        }
    ));
    if let Some(available) = snapshot.summary_available {
        ui.text(format!(
            "摘要线路：{}",
            if available { "可用" } else { "不可用" }
        ));
    }
    ui.text(format!(
        "摘要检查点：{}",
        if snapshot.has_checkpoint {
            "存在"
        } else {
            "无"
        }
    ));
    if let Some(issue) = &snapshot.checkpoint_issue {
        ui.alert(issue).title("摘要检查点未生效");
    }
    ui.text(format!(
        "用量记录：{}",
        if snapshot.has_usage { "有" } else { "无" }
    ));
    if let Some((visible, total)) = snapshot.branch_summary_issues {
        ui.text(format!("分支摘要异常：{total} 条（列出 {visible} 条）"));
    }
    if let Some(summaries) = &snapshot.branch_summaries {
        if !summaries.summaries.is_empty() || summaries.dropped > 0 {
            ui.text(format!("被放弃分支摘要：{} 条", summaries.summaries.len()));
        }
        if summaries.dropped > 0 {
            ui.text(format!(
                "已忽略 {} 条格式无法识别的分支摘要",
                summaries.dropped
            ));
        }
        for summary in &summaries.summaries {
            ui.row().gap(8).items_center().children(|ui| {
                ui.text(format!(
                    "摘要 {} · {} 个被放弃回合 · {} 字符",
                    summary.entry_id, summary.abandoned_turns, summary.characters
                ));
                if session_branch_summary_read
                    && ui
                        .button("查看摘要正文")
                        .aria_label("查看被放弃分支摘要正文")
                        .clicked()
                {
                    *branch_summary_request = Some(summary.entry_id.clone());
                }
            });
        }
    }
    if let Some(prompt) = &snapshot.system_prompt {
        match prompt.section_count {
            Some(count) => {
                ui.text(format!("系统提示：{} 字节 · {count} 段", prompt.bytes));
            }
            None => {
                ui.text(format!("系统提示：{} 字节", prompt.bytes));
            }
        }
    }
    if let Some(instructions) = &snapshot.workspace_instructions {
        let status = match instructions.status {
            "loaded" => "已加载",
            "empty" => "为空",
            "too_large" => "超过上限",
            _ => "不可读",
        };
        let bytes = instructions
            .bytes
            .map(|value| format!("{value} 字节"))
            .unwrap_or_else(|| format!("上限 {} 字节", instructions.limit_bytes));
        ui.row().gap(8).items_center().children(|ui| {
            ui.text(format!(
                "工作区说明：{} · {status} · {bytes}",
                instructions.path
            ));
            if ui
                .button("查看工作区说明")
                .aria_label("查看工作区说明")
                .clicked()
            {
                *instructions_open = true;
                *refresh_instructions = true;
            }
        });
    }
}

enum BranchSummaryState {
    Idle,
    Loading,
    Loaded {
        body: Option<BranchSummaryBody>,
        loading: bool,
        error: Option<String>,
    },
    Failed(String),
}

fn render_branch_summary_dialog(
    ui: &mut Ui<'_>,
    state: &BranchSummaryState,
    open: &mut bool,
    reload: &mut bool,
) {
    if !*open {
        return;
    }
    let mut closed = false;
    ui.dialog("branch-summary")
        .title("被放弃分支摘要")
        .children(|ui| {
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    ui.text("模型生成的被放弃分支摘要");
                    let close_button = ui
                        .button("关闭")
                        .aria_label("关闭被放弃分支摘要")
                        .response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() {
                        ui.close_dialog("branch-summary");
                        closed = true;
                    }
                });
            let loading = matches!(state, BranchSummaryState::Loading)
                || matches!(state, BranchSummaryState::Loaded { loading: true, .. });
            if ui
                .button("重新读取")
                .aria_label("重新读取被放弃分支摘要")
                .loading(loading)
                .clicked()
                && !loading
            {
                *reload = true;
            }
            match state {
                BranchSummaryState::Idle => {
                    ui.text("尚未读取摘要正文");
                }
                BranchSummaryState::Loading => {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在读取摘要正文…");
                    });
                }
                BranchSummaryState::Failed(message) => {
                    ui.alert(message.as_str()).danger().title("读取失败");
                }
                BranchSummaryState::Loaded { body, error, .. } => {
                    if let Some(message) = error {
                        ui.alert(message.as_str())
                            .danger()
                            .title("更新失败，显示上次读取");
                    }
                    if let Some(body) = body {
                        ui.text(format!("分支条目：{}", body.entry_id));
                        ui.text("摘要属于模型判断，平台事实以原始工具结果为准，不扩大操作授权。");
                        ui.scroll().w_fill().max_h(360).children(|ui| {
                            ui.text(body.summary.as_str()).selectable();
                        });
                    }
                }
            }
        });
    if (ui.dialog_dismissed("branch-summary") && !*reload) || closed {
        *open = false;
    }
}

fn render_instructions_dialog(
    ui: &mut Ui<'_>,
    state: &InstructionsState,
    open: &mut bool,
    reload: &mut bool,
    edit_requested: &mut bool,
) {
    if !*open {
        return;
    }
    let mut closed = false;
    let shown = ui
        .dialog("instructions-read")
        .title("查看工作区说明")
        .children(|ui| {
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    ui.text("当前生效候选");
                    let close_button = ui.button("关闭").aria_label("关闭工作区说明").response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() {
                        ui.close_dialog("instructions-read");
                        closed = true;
                    }
                });
            let loading = matches!(state, InstructionsState::Loading);
            if ui
                .button("重新读取")
                .aria_label("重新读取工作区说明")
                .loading(loading)
                .clicked()
                && !loading
            {
                *reload = true;
            }
            match state {
                InstructionsState::Idle => {
                    ui.text("读取工作区说明");
                }
                InstructionsState::Loading => {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在读取工作区说明…");
                    });
                }
                InstructionsState::Failed(message) => {
                    ui.alert(message).danger().title("读取工作区说明失败");
                }
                InstructionsState::Loaded { view, error } => {
                    if let Some(message) = error {
                        ui.alert(message).danger().title("更新失败，显示上次读取");
                    }
                    render_instructions_view(ui, view);
                    if instructions_editable(view)
                        && ui
                            .button("编辑工作区说明")
                            .aria_label("编辑工作区说明")
                            .clicked()
                    {
                        *edit_requested = true;
                    }
                }
            }
        });
    if (shown.is_none() && ui.dialog_dismissed("instructions-read")) || closed {
        *open = false;
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum InstructionsEditAction {
    None,
    Close,
    Save,
    Reload,
}

fn render_instructions_edit_dialog(
    ui: &mut Ui<'_>,
    open: &mut bool,
    view: Option<&WorkspaceInstructionsView>,
    input: &mut String,
    busy: bool,
    uncertain: bool,
    message: Option<&str>,
    reload: &mut bool,
) -> InstructionsEditAction {
    if !*open {
        if ui.is_dialog_open("instructions-edit") {
            ui.close_dialog("instructions-edit");
        }
        return InstructionsEditAction::None;
    }
    let mut action = InstructionsEditAction::None;
    let eligible = view.is_some_and(instructions_editable);
    let bytes = input.len();
    let over_limit = !instructions_content_bytes_ok(input);
    let can_save = view.is_some_and(|view| instructions_can_save(view, input));
    let shown = ui
        .dialog("instructions-edit")
        .title("编辑工作区说明")
        .children(|ui| {
            ui.row()
                .w_fill()
                .items_center()
                .justify_between()
                .gap(12)
                .children(|ui| {
                    ui.text("保存前会核对当前文件摘要");
                    let close_button = ui
                        .button("关闭")
                        .aria_label("关闭编辑工作区说明")
                        .disabled(busy)
                        .response();
                    ui.focus_on_open(&close_button);
                    if close_button.clicked() && !busy {
                        ui.close_dialog("instructions-edit");
                        action = InstructionsEditAction::Close;
                    }
                });
            if uncertain {
                ui.text("保存结果需要核对工作区说明的当前内容。");
            } else if eligible {
                ui.text_input(input)
                    .placeholder("输入工作区说明正文")
                    .multiline(12)
                    .w_fill();
                ui.text(format!("{bytes} / {MAX_INSTRUCTIONS_BYTES} 字节"));
            } else {
                ui.alert("当前文件无法安全编辑，请先重新读取工作区说明。")
                    .danger();
            }
            if over_limit && !uncertain {
                ui.alert("工作区说明超过 8192 字节上限，无法保存。")
                    .danger();
            }
            if let Some(message) = message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                if uncertain {
                    if ui
                        .button("刷新核对")
                        .aria_label("刷新核对工作区说明")
                        .disabled(busy)
                        .clicked()
                        && !busy
                    {
                        *reload = true;
                        action = InstructionsEditAction::Reload;
                    }
                } else if ui
                    .button("保存")
                    .aria_label("保存工作区说明")
                    .disabled(busy || !can_save)
                    .loading(busy)
                    .clicked()
                    && !busy
                    && can_save
                {
                    action = InstructionsEditAction::Save;
                }
            });
        });
    if (shown.is_none() && ui.dialog_dismissed("instructions-edit"))
        || action == InstructionsEditAction::Close
    {
        if !busy {
            *open = false;
            action = InstructionsEditAction::Close;
        }
    }
    action
}

fn render_instructions_view(ui: &mut Ui<'_>, view: &WorkspaceInstructionsView) {
    let status = match view.status {
        "loaded" => "已加载",
        "empty" => "空文件，未注入",
        "too_large" => "超过上限，已忽略",
        _ => "无法读取（需普通 UTF-8 文件且不是符号链接）",
    };
    ui.text(format!("状态：{status}"));
    ui.text(format!("读取路径：{}", view.path));
    if view.path != view.path_preferred {
        ui.text(format!(
            "首选路径：{}（当前仍从旧位置生效）",
            view.path_preferred
        ));
    }
    let bytes = view
        .bytes
        .map(|value| format!("{value} 字节"))
        .unwrap_or_else(|| "未知".to_owned());
    ui.text(format!(
        "文件大小：{bytes} · 上限 {} 字节",
        view.limit_bytes
    ));
    ui.text(format!(
        "内容摘要：{}",
        if view.digest.is_some() {
            "已计算"
        } else {
            "无"
        }
    ));
    if matches!(view.status, "loaded" | "empty") {
        ui.separator();
        ui.scroll().w_fill().max_h(360).children(|ui| {
            if view.content.is_empty() {
                ui.text("（无正文）");
            } else {
                ui.text(view.content.as_str()).selectable();
            }
        });
    }
}

fn render_capabilities_panel(ui: &mut Ui<'_>, state: &CapabilityState, refresh: &mut bool) {
    let refreshing = matches!(
        state,
        CapabilityState::Loaded {
            refreshing: true,
            ..
        }
    );
    if ui
        .button("刷新运行能力")
        .aria_label("刷新运行能力")
        .loading(refreshing)
        .clicked()
        && !refreshing
    {
        *refresh = true;
    }
    match state {
        CapabilityState::Idle => {
            ui.text("读取本机配置与工具清单");
        }
        CapabilityState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取运行能力…");
            });
        }
        CapabilityState::Failed(message) => {
            ui.alert(message).danger().title("读取运行能力失败");
            if ui.button("重试").aria_label("重试读取运行能力").clicked() {
                *refresh = true;
            }
        }
        CapabilityState::Loaded {
            snapshot,
            refreshing,
            error,
        } => {
            if *refreshing {
                ui.text("正在更新运行能力…");
            }
            if let Some(message) = error {
                ui.alert(message).danger().title("更新失败，显示上次读取");
            }
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                match (&snapshot.config, snapshot.config_unsupported) {
                    (Some(config), _) => {
                        render_config_summary(ui, config);
                    }
                    (None, true) => {
                        ui.text("当前内核不支持配置读取");
                    }
                    (None, false) => {
                        ui.text("配置读取不可用");
                    }
                }
                ui.separator();
                match (&snapshot.tools, snapshot.tools_unsupported) {
                    (Some(tools), _) if tools.is_empty() => {
                        ui.text("内核未声明可用工具");
                    }
                    (Some(tools), _) => {
                        for tool in tools {
                            ui.key(tool.name.clone(), |ui| {
                                ui.text(format!("{} · {}", tool.name, tool.access_label()));
                                if !tool.description.is_empty() {
                                    ui.text(&tool.description);
                                }
                                if let Some(mode) = &tool.execution_mode {
                                    ui.text(if mode == "sequential" {
                                        "串行"
                                    } else {
                                        "并行"
                                    });
                                }
                            });
                        }
                    }
                    (None, true) => {
                        ui.text("当前内核不支持工具清单");
                    }
                    (None, false) => {
                        ui.text("工具清单读取不可用");
                    }
                }
            });
        }
    }
}

impl ToolSummary {
    fn access_label(&self) -> &'static str {
        if self.requires_approval {
            "需要批准"
        } else if self.read_only {
            "只读"
        } else {
            "无需批准"
        }
    }
}

fn render_config_summary(ui: &mut Ui<'_>, config: &ConfigSummary) {
    if let Some(provider) = &config.provider {
        ui.text(format!("线路：{provider}"));
    }
    if let Some(model) = &config.model {
        ui.text(format!("模型：{model}"));
    }
    if let Some(disabled) = config.model_calls_disabled {
        ui.text(if disabled {
            "模型调用：进程已禁用"
        } else {
            "模型调用：未由进程禁用"
        });
    }
    if let Some(value) = config.parallel_threads {
        ui.text(format!("并发会话：{value}"));
    }
    if let Some(value) = config.max_retained_turns {
        ui.text(format!("保留回合：{value}"));
    }
    if let Some(value) = config.max_model_requests {
        ui.text(format!("并发模型请求：{value}"));
    }
    if let Some(value) = config.context_window {
        ui.text(format!("上下文窗口：{value}"));
    }
    if let Some(value) = config.max_output_tokens {
        ui.text(format!("最大输出 token：{value}"));
    }
    if config.capacity_is_estimate == Some(true) {
        ui.text("模型容量为估算值");
    }
    if !config.reasoning_efforts.is_empty() {
        ui.text(format!("推理档位：{}", config.reasoning_efforts.join("、")));
    }
    if let Some(enabled) = config.compaction_enabled {
        let label = if enabled { "启用" } else { "关闭" };
        let trigger = config
            .compaction_trigger_percent
            .map(|value| format!(" · 触发 {value}%"))
            .unwrap_or_default();
        let keep = config
            .compaction_keep_recent_tokens
            .map(|value| format!(" · 保留 {value} token"))
            .unwrap_or_default();
        ui.text(format!("自动压缩：{label}{trigger}{keep}"));
    }
    if let Some(source) = &config.compaction_source {
        let label = match source.as_str() {
            "environment" => "环境",
            "stored" => "已保存",
            "default" => "默认",
            _ => "显式配置",
        };
        ui.text(format!("压缩策略来源：{label}"));
    }
    if let Some(policy) = &config.approval_policy {
        let label = if policy == "each-consequential-call" {
            "每次重要调用"
        } else {
            "其他策略"
        };
        let timeout = config
            .approval_timeout_seconds
            .map(|value| format!(" · {value} 秒超时"))
            .unwrap_or_default();
        ui.text(format!("审批策略：{label}{timeout}"));
    }
}

fn item_preview(input: &str) -> String {
    const PREVIEW_CHARS: usize = 160;
    let mut preview: String = input.chars().take(PREVIEW_CHARS).collect();
    if input.chars().count() > PREVIEW_CHARS {
        preview.push('…');
    }
    preview
}

fn render_detail(
    ui: &mut Ui<'_>,
    detail_state: &DetailState,
    turn_state: Option<&TurnState>,
    load_more: &mut Option<(String, String, String)>,
    stream_drafts: Option<&HashMap<String, StreamDraft>>,
    approvals: Option<&ApprovalState>,
    refresh_approvals: &mut bool,
    now: i64,
    desk: Option<(&mut ApprovalDesk, &Option<String>, &Option<String>)>,
    respond: &mut Option<(String, bool)>,
    composer: Option<&mut ComposerState>,
    reasoning_request: &mut bool,
    model_request: &mut bool,
    open_tool_result: &mut Option<ToolResultTarget>,
    open_item_content: &mut Option<ItemContentTarget>,
    skill_choices: Option<&[(String, String)]>,
    skill_selection_valid: bool,
    archive: Option<(&mut Option<String>, bool)>,
    rename: Option<(
        &mut Option<String>,
        &mut Option<String>,
        &mut String,
        &mut Option<String>,
    )>,
) {
    match detail_state {
        DetailState::Idle => {
            ui.text("选择会话查看只读历史");
        }
        DetailState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取会话…");
            });
        }
        DetailState::Failed(message) => {
            ui.alert(message).danger().title("读取会话失败");
        }
        DetailState::Loaded {
            detail,
            loading_more,
            error,
        } => {
            ui.heading(&detail.title);
            if let Some(turn) = turn_state {
                ui.text(format!("回合状态：{}", turn.status.label()));
            }
            ui.scroll().w_fill().h_fill().gap(8).children(|ui| {
                if detail.items.is_empty() {
                    ui.text("此会话暂无可显示条目");
                }
                for item in &detail.items {
                    ui.key(item.id.clone(), |ui| {
                        ui.text(&item.label);
                        if !item.thinking.is_empty() {
                            ui.text(format!("思考过程：{}", item.thinking));
                        }
                        ui.text(&item.text);
                        for (part, reference) in
                            [("text", &item.text_ref), ("thinking", &item.thinking_ref)]
                        {
                            let Some(reference) = reference else {
                                continue;
                            };
                            ui.text(format!(
                                "共 {} 字符，按需读取。每次最多显示 16,384 字符。",
                                reference.character_length
                            ));
                            let label = if part == "thinking" {
                                "查看思考"
                            } else {
                                "查看正文"
                            };
                            if ui
                                .button(label)
                                .aria_label(format!("{label} {}", item.id))
                                .clicked()
                            {
                                *open_item_content = Some(ItemContentTarget {
                                    thread_id: detail.id.clone(),
                                    item_id: item.id.clone(),
                                    part: part.to_owned(),
                                    reference: reference.clone(),
                                });
                            }
                        }
                        if let Some(reference) = &item.result_ref {
                            ui.text(format!(
                                "共 {} 字符，按需读取。每次最多显示 16,384 字符。",
                                reference.character_length
                            ));
                            if ui
                                .button("查看工具结果")
                                .aria_label(format!("查看工具结果 {}", item.id))
                                .clicked()
                            {
                                *open_tool_result = Some(ToolResultTarget {
                                    thread_id: detail.id.clone(),
                                    item_id: item.id.clone(),
                                    reference: reference.clone(),
                                });
                            }
                        }
                    });
                }
                if detail.truncated {
                    ui.text("较早或较长的内容已省略");
                }
                if let Some(drafts) = stream_drafts {
                    for (item_id, draft) in drafts {
                        ui.key(format!("stream-{item_id}"), |ui| {
                            ui.text("助手（正在生成）");
                            ui.text(&draft.text);
                            if draft.truncated {
                                ui.text("内容较长已截断");
                            }
                        });
                    }
                }
                if let Some(message) = error {
                    ui.alert(message).danger().title("读取部分历史失败");
                }
                if let Some(cursor) = &detail.next_cursor {
                    if ui
                        .button("加载更多")
                        .aria_label("加载更多会话历史")
                        .loading(*loading_more)
                        .clicked()
                        && !*loading_more
                    {
                        *load_more = Some((
                            detail.id.clone(),
                            detail.snapshot_id.clone(),
                            cursor.clone(),
                        ));
                    }
                }
            });
            if let Some((desk_state, desk_message, in_flight)) = desk {
                desk_state.expire(now);
                if let Some(message) = desk_message {
                    ui.alert(message).title("审批裁决");
                }
                for request in desk_state.pending() {
                    let locked = in_flight.is_some();
                    let busy = in_flight.as_deref() == Some(request.approval_id.as_str());
                    ui.key(format!("desk-{}", request.approval_id), |ui| {
                        ui.text(&request.tool_name);
                        if !request.summary.is_empty() {
                            ui.text(&request.summary);
                        }
                        ui.text(deadline_label(request.deadline, now));
                        if request.consequential {
                            ui.badge("重要").warning();
                        }
                        let approved_clicked = ui
                            .button("批准")
                            .aria_label("批准该操作")
                            .disabled(locked && !busy)
                            .loading(busy)
                            .clicked();
                        let rejected_clicked = ui
                            .button("拒绝")
                            .aria_label("拒绝该操作")
                            .disabled(locked && !busy)
                            .loading(busy)
                            .clicked();
                        if approved_clicked && !locked {
                            *respond = Some((request.approval_id.clone(), true));
                        }
                        if rejected_clicked && !locked {
                            *respond = Some((request.approval_id.clone(), false));
                        }
                    });
                }
            }
            if let Some(approval_state) = approvals {
                match approval_state {
                    ApprovalState::Idle => {}
                    ApprovalState::Loaded { list, error, .. } => {
                        if list.approvals.is_empty() {
                            match error {
                                Some(message) => {
                                    ui.alert(message).danger().title("待审批读取失败");
                                }
                                None => {
                                    ui.text("暂无待审批操作");
                                }
                            }
                        } else if list.truncated {
                            ui.badge("已截断").warning();
                        }
                    }
                }
                if ui.button("刷新审批").aria_label("刷新待审批列表").clicked() {
                    *refresh_approvals = true;
                }
            }
            if let Some(composer) = composer {
                let running = turn_state.is_some_and(|turn| turn.status == TurnStatus::Running);
                let can_send =
                    !composer.input.trim().is_empty() && !composer.sending && skill_selection_valid;
                let submitted = ui
                    .text_input(&mut composer.input)
                    .placeholder(if running {
                        "输入消息，Enter 排队"
                    } else {
                        "输入消息，Enter 发送"
                    })
                    .submitted();
                if let Some(choices) = skill_choices {
                    if !choices.is_empty() {
                        ui.row().gap(6).children(|ui| {
                            ui.text(format!(
                                "技能 {}/{}",
                                composer.skill_ids.len(),
                                MAX_TURN_SKILLS
                            ));
                        });
                        ui.scroll().w_fill().max_h(96).children(|ui| {
                            ui.row().gap(6).children(|ui| {
                                for (id, name) in choices {
                                    let selected = composer.skill_ids.iter().any(|s| s == id);
                                    let button = ui.button(name);
                                    let button = if selected { button.primary() } else { button };
                                    if button
                                        .aria_label(format!(
                                            "{}技能 {}",
                                            if selected { "取消选择" } else { "选择" },
                                            name
                                        ))
                                        .disabled(composer.sending)
                                        .clicked()
                                    {
                                        toggle_skill(&mut composer.skill_ids, id);
                                    }
                                }
                            });
                        });
                    }
                } else {
                    ui.text("正在读取技能目录…");
                }
                ui.row().gap(8).items_center().children(|ui| {
                    if ui
                        .button("推理档位")
                        .aria_label("设置会话推理档位")
                        .disabled(composer.sending)
                        .clicked()
                    {
                        ui.open_dialog("reasoning");
                        *reasoning_request = true;
                    }
                    if ui
                        .button("模型线路")
                        .aria_label("切换会话模型线路")
                        .disabled(composer.sending)
                        .clicked()
                    {
                        ui.open_dialog("model");
                        *model_request = true;
                    }
                    if ui
                        .button("自动压缩覆盖")
                        .aria_label("设置下一回合自动压缩覆盖")
                        .disabled(composer.sending)
                        .clicked()
                    {
                        composer.auto_compaction.error = None;
                        ui.open_dialog("auto-compaction");
                    }
                    if let Some(status) = composer.auto_compaction.status_text() {
                        ui.text(status);
                    }
                });
                let send_label = if running { "排队" } else { "发送" };
                let send_clicked = ui
                    .button(send_label)
                    .aria_label(if running {
                        "排队发送消息"
                    } else {
                        "发送消息"
                    })
                    .disabled(!can_send)
                    .loading(composer.sending)
                    .clicked();
                let stop_clicked = if running {
                    ui.button("停止")
                        .aria_label("停止当前回合")
                        .disabled(composer.interrupting)
                        .loading(composer.interrupting)
                        .clicked()
                } else {
                    false
                };
                if (submitted || send_clicked) && can_send {
                    composer.pending_send = Some(composer.input.trim().to_owned());
                }
                if stop_clicked && running && !composer.interrupting {
                    composer.pending_interrupt = true;
                }
                if let Some(message) = &composer.error {
                    ui.alert(message).title("发送提示");
                }
            }
            if let Some((pending_archive, archived_view)) = archive {
                let running = turn_state.is_some_and(|turn| turn.status == TurnStatus::Running);
                let label = if archived_view {
                    "恢复会话"
                } else {
                    "归档会话"
                };
                if ui
                    .button(label)
                    .aria_label(label)
                    .loading(pending_archive.is_some())
                    .disabled(pending_archive.is_some() || (!archived_view && running))
                    .clicked()
                    && pending_archive.is_none()
                {
                    *pending_archive = Some(label.to_owned());
                }
            }
            if let Some((pending_rename, editing, input, error)) = rename {
                if editing.is_none() {
                    if ui
                        .button("重命名会话")
                        .aria_label("重命名会话")
                        .loading(pending_rename.is_some())
                        .disabled(pending_rename.is_some())
                        .clicked()
                        && pending_rename.is_none()
                    {
                        *editing = Some(String::new());
                        *input = detail.title.clone();
                        *error = None;
                    }
                } else {
                    ui.text_input(input).placeholder("输入会话名称");
                    let save = ui
                        .button("保存")
                        .aria_label("保存会话名称")
                        .loading(pending_rename.is_some())
                        .disabled(pending_rename.is_some() || !rename_name_valid(input))
                        .clicked();
                    let cancel = ui
                        .button("取消")
                        .aria_label("取消重命名")
                        .disabled(pending_rename.is_some())
                        .clicked();
                    if save && rename_name_valid(input) && pending_rename.is_none() {
                        *pending_rename = Some(input.trim().to_owned());
                    }
                    if cancel && pending_rename.is_none() {
                        *editing = None;
                        input.clear();
                        *error = None;
                    }
                }
                if let Some(message) = error {
                    ui.alert(message).title("重命名会话");
                }
            }
        }
    }
}

enum InstructionsState {
    Idle,
    Loading,
    Loaded {
        view: WorkspaceInstructionsView,
        error: Option<String>,
    },
    Failed(String),
}

struct NativeApp {
    state: ConnectionState,
    lists: ThreadLists,
    commands: SyncSender<WorkerCommand>,
    events: Receiver<UiEvent>,
    initialized: bool,
    selected_thread: Option<String>,
    detail: DetailState,
    generation: u64,
    request_id: u64,
    list_request_id: u64,
    turn_states: HashMap<String, TurnState>,
    queue_state: QueueState,
    approval_state: ApprovalState,
    approval_request_id: u64,
    approval_refresh: bool,
    view: WorkbenchView,
    skills: skills::Panel,
    skill_editor: skill_write::Editor,
    skill_mutation_request_id: u64,
    queue_request_id: u64,
    queue_remove_target: Option<QueueRemoveTarget>,
    queue_remove_busy: bool,
    queue_remove_message: Option<String>,
    queue_remove_order: Vec<String>,
    queue_remove_request_id: u64,
    queue_focus_pending: Option<QueueFocusPending>,
    queue_get_target: Option<QueueGetTarget>,
    queue_get_detail: Option<QueueItemDetail>,
    queue_get_busy: bool,
    queue_get_error: Option<String>,
    queue_get_request_id: u64,
    queue_get_focus_pending: Option<String>,
    queue_update_target: Option<QueueUpdateTarget>,
    queue_update_input: String,
    queue_update_busy: bool,
    queue_update_loading: bool,
    queue_update_uncertain: bool,
    queue_update_message: Option<String>,
    queue_update_request_id: u64,
    queue_steer_target: Option<QueueSteerTarget>,
    queue_steer_source: Option<QueueSteerSource>,
    queue_steer_busy: bool,
    queue_steer_loading: bool,
    queue_steer_uncertain: bool,
    queue_steer_message: Option<String>,
    queue_steer_request_id: u64,
    queue_retry_target: Option<QueueRetryTarget>,
    queue_retry_source: Option<QueueRetrySource>,
    queue_retry_busy: bool,
    queue_retry_loading: bool,
    queue_retry_uncertain: bool,
    queue_retry_message: Option<String>,
    queue_retry_request_id: u64,
    queue_retry_client_id: Option<String>,
    queue_add_request_id: u64,
    capability_state: CapabilityState,
    capability_request_id: u64,
    context_state: ContextState,
    reasoning_state: ReasoningState,
    reasoning_request_id: u64,
    reasoning_dialog_open: bool,
    model_state: ModelState,
    model_request_id: u64,
    model_current: Option<(String, String)>,
    compact_plan_state: CompactPlanState,
    compact_plan_request_id: u64,
    compaction_start_target: Option<CompactionStartTarget>,
    compaction_start_busy: bool,
    compaction_start_uncertain: bool,
    compaction_start_message: Option<String>,
    compaction_abort_target: Option<CompactionAbortTarget>,
    compaction_abort_busy: bool,
    compaction_abort_uncertain: bool,
    compaction_abort_message: Option<String>,
    compaction_request_id: u64,
    context_edit_state: ContextEditState,
    context_edit_item: Option<String>,
    context_edit_request_id: u64,
    context_edit_input: String,
    context_edit_open: bool,
    tool_result_target: Option<ToolResultTarget>,
    tool_result_state: ToolResultState,
    tool_result_request_id: u64,
    tool_result_open: bool,
    tool_result_pending_cursor: Option<Option<String>>,
    tool_result_pending_whole: bool,
    item_content_target: Option<ItemContentTarget>,
    item_content_state: ItemContentState,
    item_content_request_id: u64,
    item_content_open: bool,
    item_content_pending_cursor: Option<Option<String>>,
    item_content_pending_whole: bool,
    context_request_id: u64,
    usage_view: UsageView,
    usage_state: UsageState,
    usage_request_id: u64,
    export_view: ExportView,
    export_format: ExportFormat,
    export_include_tools: bool,
    export_confirmed_tools: bool,
    export_state: ExportState,
    export_request_id: u64,
    compaction_job_id: String,
    compaction_job_state: CompactionJobState,
    compaction_job_request_id: u64,
    task_check_kind: TaskKind,
    task_check_id: String,
    task_check_state: TaskCheckState,
    task_check_request_id: u64,
    recovery_state: RecoveryState,
    recovery_request_id: u64,
    recovery_message: Option<String>,
    resources_state: RuntimeResourcesState,
    resources_request_id: u64,
    connection_state: ConnectionReportState,
    connection_request_id: u64,
    leaf_state: LeafStateState,
    leaf_request_id: u64,
    branch_endpoints_state: BranchEndpointsState,
    branch_endpoints_request_id: u64,
    snapshots_state: RequestSnapshotsState,
    snapshots_request_id: u64,
    turn_read_id: String,
    turn_read_state: TurnReadState,
    turn_read_request_id: u64,
    continuation_source_turn_id: String,
    continuation_state: ContinuationPrecheckState,
    continuation_request_id: u64,
    session_branch_tree: bool,
    session_branch_views: bool,
    thread_export: bool,
    branch_summary_state: BranchSummaryState,
    branch_summary_request_id: u64,
    branch_summary_entry: Option<String>,
    session_branch_summary_read: bool,
    session_leaf: bool,
    instructions_state: InstructionsState,
    instructions_request_id: u64,
    instructions_open: bool,
    instructions_edit_open: bool,
    instructions_edit_input: String,
    instructions_write_busy: bool,
    instructions_write_uncertain: bool,
    instructions_write_message: Option<String>,
    instructions_write_request_id: u64,
    instructions_refresh_pending: bool,
    worker: Option<JoinHandle<()>>,
    stream_drafts: HashMap<String, HashMap<String, StreamDraft>>,
    composer: ComposerState,
    notifications: Option<Notifications>,
    notice_book: ApprovalNoticeBook,
    pending_notice_thread: Option<String>,
    approval_desk: ApprovalDesk,
    approval_respond_in_flight: Option<String>,
    approval_desk_message: Option<String>,
    creating_thread: bool,
    create_request_id: u64,
    create_error: Option<String>,
    archiving: Option<String>,
    archive_request_id: u64,
    archive_error: Option<String>,
    renaming: Option<String>,
    rename_request_id: u64,
    rename_error: Option<String>,
    rename_editing: Option<String>,
    rename_input: String,
    search: SearchState,
    search_request_id: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct StreamDraft {
    text: String,
    truncated: bool,
}

#[derive(Clone, Debug, Default)]
struct ComposerState {
    input: String,
    skill_ids: Vec<String>,
    pending_skill_ids: Option<Vec<String>>,
    auto_compaction: AutoCompactionState,
    pending_auto_compaction: Option<(CompactionOverride, u64)>,
    sending: bool,
    error: Option<String>,
    pending_send: Option<String>,
    client_user_message_id: Option<String>,
    interrupting: bool,
    pending_interrupt: bool,
    turn_id: Option<String>,
}

impl NativeApp {
    fn new() -> Self {
        let (command_tx, command_rx) = mpsc::sync_channel(WORKER_COMMAND_CAPACITY);
        let (event_tx, event_rx) = mpsc::sync_channel(WORKER_COMMAND_CAPACITY);
        let worker = thread::Builder::new()
            .name("harness-host".into())
            .spawn(move || worker(command_rx, event_tx))
            .expect("启动 Harness 宿主线程");
        Self {
            state: ConnectionState::Starting,
            lists: ThreadLists::new(),
            commands: command_tx,
            events: event_rx,
            initialized: false,
            selected_thread: None,
            detail: DetailState::Idle,
            generation: 0,
            request_id: 0,
            list_request_id: 0,
            turn_states: HashMap::new(),
            queue_state: QueueState::Idle,
            approval_state: ApprovalState::Idle,
            approval_request_id: 0,
            approval_refresh: false,
            view: WorkbenchView::History,
            skills: skills::Panel::default(),
            skill_editor: skill_write::Editor::default(),
            skill_mutation_request_id: 0,
            queue_request_id: 0,
            queue_remove_target: None,
            queue_remove_busy: false,
            queue_remove_message: None,
            queue_remove_order: Vec::new(),
            queue_remove_request_id: 0,
            queue_focus_pending: None,
            queue_get_target: None,
            queue_get_detail: None,
            queue_get_busy: false,
            queue_get_error: None,
            queue_get_request_id: 0,
            queue_get_focus_pending: None,
            queue_update_target: None,
            queue_update_input: String::new(),
            queue_update_busy: false,
            queue_update_loading: false,
            queue_update_uncertain: false,
            queue_update_message: None,
            queue_update_request_id: 0,
            queue_steer_target: None,
            queue_steer_source: None,
            queue_steer_busy: false,
            queue_steer_loading: false,
            queue_steer_uncertain: false,
            queue_steer_message: None,
            queue_steer_request_id: 0,
            queue_retry_target: None,
            queue_retry_source: None,
            queue_retry_busy: false,
            queue_retry_loading: false,
            queue_retry_uncertain: false,
            queue_retry_message: None,
            queue_retry_request_id: 0,
            queue_retry_client_id: None,
            queue_add_request_id: 0,
            capability_state: CapabilityState::Idle,
            capability_request_id: 0,
            context_state: ContextState::Idle,
            reasoning_state: ReasoningState::Idle,
            reasoning_request_id: 0,
            reasoning_dialog_open: false,
            model_state: ModelState::Idle,
            model_request_id: 0,
            model_current: None,
            compact_plan_state: CompactPlanState::Idle,
            compact_plan_request_id: 0,
            compaction_start_target: None,
            compaction_start_busy: false,
            compaction_start_uncertain: false,
            compaction_start_message: None,
            compaction_abort_target: None,
            compaction_abort_busy: false,
            compaction_abort_uncertain: false,
            compaction_abort_message: None,
            compaction_request_id: 0,
            context_edit_state: ContextEditState::Idle,
            context_edit_item: None,
            context_edit_request_id: 0,
            context_edit_input: String::new(),
            context_edit_open: false,
            tool_result_target: None,
            tool_result_state: ToolResultState::Idle,
            tool_result_request_id: 0,
            tool_result_open: false,
            tool_result_pending_cursor: None,
            tool_result_pending_whole: false,
            item_content_target: None,
            item_content_state: ItemContentState::Idle,
            item_content_request_id: 0,
            item_content_open: false,
            item_content_pending_cursor: None,
            item_content_pending_whole: false,
            context_request_id: 0,
            usage_view: UsageView::Log,
            usage_state: UsageState::Idle,
            usage_request_id: 0,
            export_view: ExportView::Log,
            export_format: ExportFormat::Markdown,
            export_include_tools: false,
            export_confirmed_tools: false,
            export_state: ExportState::Idle,
            export_request_id: 0,
            compaction_job_id: String::new(),
            compaction_job_state: CompactionJobState::Idle,
            compaction_job_request_id: 0,
            task_check_kind: TaskKind::Turn,
            task_check_id: String::new(),
            task_check_state: TaskCheckState::Idle,
            task_check_request_id: 0,
            recovery_state: RecoveryState::Idle,
            recovery_request_id: 0,
            recovery_message: None,
            resources_state: RuntimeResourcesState::Idle,
            resources_request_id: 0,
            connection_state: ConnectionReportState::Idle,
            connection_request_id: 0,
            leaf_state: LeafStateState::Idle,
            leaf_request_id: 0,
            branch_endpoints_state: BranchEndpointsState::Idle,
            branch_endpoints_request_id: 0,
            snapshots_state: RequestSnapshotsState::Idle,
            snapshots_request_id: 0,
            turn_read_id: String::new(),
            turn_read_state: TurnReadState::Idle,
            turn_read_request_id: 0,
            continuation_source_turn_id: String::new(),
            continuation_state: ContinuationPrecheckState::Idle,
            continuation_request_id: 0,
            session_branch_tree: false,
            session_branch_views: false,
            thread_export: false,
            branch_summary_state: BranchSummaryState::Idle,
            branch_summary_request_id: 0,
            branch_summary_entry: None,
            session_branch_summary_read: false,
            session_leaf: false,
            instructions_state: InstructionsState::Idle,
            instructions_request_id: 0,
            instructions_open: false,
            instructions_edit_open: false,
            instructions_edit_input: String::new(),
            instructions_write_busy: false,
            instructions_write_uncertain: false,
            instructions_write_message: None,
            instructions_write_request_id: 0,
            instructions_refresh_pending: false,
            worker: Some(worker),
            stream_drafts: HashMap::new(),
            composer: ComposerState::default(),
            notifications: None,
            notice_book: ApprovalNoticeBook::default(),
            pending_notice_thread: None,
            approval_desk: ApprovalDesk::default(),
            approval_respond_in_flight: None,
            approval_desk_message: None,
            creating_thread: false,
            create_request_id: 0,
            create_error: None,
            archiving: None,
            archive_request_id: 0,
            archive_error: None,
            renaming: None,
            rename_request_id: 0,
            rename_error: None,
            rename_editing: None,
            rename_input: String::new(),
            search: SearchState::default(),
            search_request_id: 0,
        }
    }

    fn reset_compaction_job(&mut self) {
        self.compaction_job_request_id = self.compaction_job_request_id.wrapping_add(1);
        self.compaction_job_state = CompactionJobState::Idle;
    }

    fn reset_task_check(&mut self) {
        self.task_check_request_id = self.task_check_request_id.wrapping_add(1);
        self.task_check_state = TaskCheckState::Idle;
    }

    fn reset_recovery(&mut self) {
        self.recovery_request_id = self.recovery_request_id.wrapping_add(1);
        self.recovery_state = RecoveryState::Idle;
        self.recovery_message = None;
    }

    fn reset_runtime_resources(&mut self) {
        self.resources_request_id = self.resources_request_id.wrapping_add(1);
        self.resources_state = RuntimeResourcesState::Idle;
    }

    fn reset_connection_report(&mut self) {
        self.connection_request_id = self.connection_request_id.wrapping_add(1);
        self.connection_state = ConnectionReportState::Idle;
    }

    fn reset_request_snapshots(&mut self) {
        self.snapshots_request_id = self.snapshots_request_id.wrapping_add(1);
        self.snapshots_state = RequestSnapshotsState::Idle;
    }

    fn reset_turn_read(&mut self) {
        self.turn_read_request_id = self.turn_read_request_id.wrapping_add(1);
        self.turn_read_state = TurnReadState::Idle;
    }

    fn reset_continuation_precheck(&mut self) {
        self.continuation_request_id = self.continuation_request_id.wrapping_add(1);
        self.continuation_state = ContinuationPrecheckState::Idle;
    }

    fn reset_leaf_state(&mut self) {
        self.leaf_request_id = self.leaf_request_id.wrapping_add(1);
        self.leaf_state = LeafStateState::Idle;
    }

    fn reset_branch_endpoints(&mut self) {
        self.branch_endpoints_request_id = self.branch_endpoints_request_id.wrapping_add(1);
        self.branch_endpoints_state = BranchEndpointsState::Idle;
    }

    fn reset_export(&mut self) {
        self.export_request_id = self.export_request_id.wrapping_add(1);
        self.export_state = ExportState::Idle;
        self.export_confirmed_tools = false;
    }

    fn reset_usage(&mut self) {
        self.usage_request_id = self.usage_request_id.wrapping_add(1);
        self.usage_state = UsageState::Idle;
    }

    fn clear_selection(&mut self) {
        self.request_id = self.request_id.wrapping_add(1);
        self.queue_request_id = self.queue_request_id.wrapping_add(1);
        self.reset_queue_remove();
        self.reset_queue_get();
        self.reset_queue_update();
        self.reset_queue_steer();
        self.reset_queue_retry();
        self.queue_add_request_id = self.queue_add_request_id.wrapping_add(1);
        self.composer.sending = false;
        self.composer.pending_send = None;
        self.composer.pending_skill_ids = None;
        self.composer.pending_auto_compaction = None;
        self.composer.auto_compaction.reset();
        self.composer.skill_ids.clear();
        self.composer.client_user_message_id = None;
        self.capability_request_id = self.capability_request_id.wrapping_add(1);
        self.context_request_id = self.context_request_id.wrapping_add(1);
        self.reset_usage();
        self.reset_export();
        self.reset_compaction_job();
        self.reset_task_check();
        self.reset_recovery();
        self.reset_runtime_resources();
        self.reset_connection_report();
        self.reset_request_snapshots();
        self.reset_turn_read();
        self.reset_continuation_precheck();
        self.reset_leaf_state();
        self.reset_branch_endpoints();
        self.reset_branch_summary();
        self.reset_instructions();
        self.approval_request_id = self.approval_request_id.wrapping_add(1);
        self.selected_thread = None;
        self.detail = DetailState::Idle;
        self.queue_state = QueueState::Idle;
        self.approval_state = ApprovalState::Idle;
        self.approval_refresh = false;
        self.capability_state = CapabilityState::Idle;
        self.context_state = ContextState::Idle;
        self.reset_compact_plan();
        self.reset_compaction_control();
        self.reset_context_edit();
        self.reset_tool_result();
        self.reset_item_content();
        self.reset_reasoning();
        self.reset_model_switch();
        self.usage_state = UsageState::Idle;
        self.stream_drafts.clear();
        self.notice_book.clear();
        self.approval_desk.clear();
        self.approval_respond_in_flight = None;
        self.approval_desk_message = None;
        self.creating_thread = false;
        self.create_error = None;
        self.archiving = None;
        self.archive_error = None;
        self.renaming = None;
        self.rename_error = None;
        self.rename_editing = None;
        self.rename_input.clear();
        self.search.searching = false;
        if let Some(notifications) = &self.notifications {
            notifications.clear();
        }
        let _ = self.commands.try_send(WorkerCommand::UnwatchQueue {
            request_id: self.queue_request_id,
        });
    }

    fn select_thread(&mut self, thread_id: String) {
        self.request_id = self.request_id.wrapping_add(1);
        self.queue_request_id = self.queue_request_id.wrapping_add(1);
        self.reset_queue_remove();
        self.reset_queue_get();
        self.reset_queue_update();
        self.reset_queue_steer();
        self.reset_queue_retry();
        self.queue_add_request_id = self.queue_add_request_id.wrapping_add(1);
        self.composer.sending = false;
        self.composer.pending_send = None;
        self.composer.pending_skill_ids = None;
        self.composer.pending_auto_compaction = None;
        self.composer.auto_compaction.reset();
        self.composer.skill_ids.clear();
        self.composer.client_user_message_id = None;
        self.approval_request_id = self.approval_request_id.wrapping_add(1);
        self.context_request_id = self.context_request_id.wrapping_add(1);
        self.context_state = ContextState::Idle;
        self.reset_compact_plan();
        self.reset_compaction_control();
        self.reset_context_edit();
        self.reset_tool_result();
        self.reset_item_content();
        self.reset_reasoning();
        self.reset_model_switch();
        self.reset_usage();
        self.reset_export();
        self.reset_compaction_job();
        self.reset_task_check();
        self.reset_recovery();
        self.reset_runtime_resources();
        self.reset_request_snapshots();
        self.reset_turn_read();
        self.reset_continuation_precheck();
        self.reset_leaf_state();
        self.reset_branch_endpoints();
        self.reset_branch_summary();
        self.reset_instructions();
        let request_id = self.request_id;
        let queue_request_id = self.queue_request_id;
        let approval_request_id = self.approval_request_id;
        self.selected_thread = Some(thread_id.clone());
        self.queue_state = QueueState::Loading;
        self.approval_state = ApprovalState::Idle;
        self.approval_refresh = false;
        self.stream_drafts.remove(&thread_id);
        self.detail = match self.commands.try_send(WorkerCommand::ReadThread {
            thread_id: thread_id.clone(),
            request_id,
        }) {
            Ok(()) => DetailState::Loading,
            Err(mpsc::TrySendError::Full(_)) => {
                DetailState::Failed("会话读取繁忙，请稍后重试".into())
            }
            Err(mpsc::TrySendError::Disconnected(_)) => {
                DetailState::Failed("Harness 宿主已关闭，请重新连接".into())
            }
        };
        let queue_result = self.commands.try_send(WorkerCommand::ReadQueue {
            thread_id: thread_id.clone(),
            request_id: queue_request_id,
        });
        if queue_result.is_err() {
            self.queue_state = QueueState::Failed;
        }
        let approvals_result = self.commands.try_send(WorkerCommand::ReadApprovals {
            thread_id: thread_id.clone(),
            request_id: approval_request_id,
        });
        if approvals_result.is_err() {
            self.approval_state = ApprovalState::Loaded {
                list: ApprovalList {
                    approvals: Vec::new(),
                    truncated: false,
                    thread_counts: Vec::new(),
                },
                error: Some("审批读取繁忙，请稍后重试".into()),
            };
        }
    }

    fn reset_queue_remove(&mut self) {
        self.queue_remove_request_id = self.queue_remove_request_id.wrapping_add(1);
        self.queue_remove_target = None;
        self.queue_remove_busy = false;
        self.queue_remove_message = None;
        self.queue_remove_order.clear();
        self.queue_focus_pending = None;
    }

    fn reset_queue_get(&mut self) {
        self.queue_get_request_id = self.queue_get_request_id.wrapping_add(1);
        self.queue_get_target = None;
        self.queue_get_detail = None;
        self.queue_get_busy = false;
        self.queue_get_error = None;
        self.queue_get_focus_pending = None;
    }

    fn reset_queue_update(&mut self) {
        self.queue_update_request_id = self.queue_update_request_id.wrapping_add(1);
        self.queue_update_target = None;
        self.queue_update_input.clear();
        self.queue_update_busy = false;
        self.queue_update_loading = false;
        self.queue_update_uncertain = false;
        self.queue_update_message = None;
    }

    fn reset_queue_steer(&mut self) {
        self.queue_steer_request_id = self.queue_steer_request_id.wrapping_add(1);
        self.queue_steer_target = None;
        self.queue_steer_source = None;
        self.queue_steer_busy = false;
        self.queue_steer_loading = false;
        self.queue_steer_uncertain = false;
        self.queue_steer_message = None;
    }

    fn reset_queue_retry(&mut self) {
        self.queue_retry_request_id = self.queue_retry_request_id.wrapping_add(1);
        self.queue_retry_target = None;
        self.queue_retry_source = None;
        self.queue_retry_busy = false;
        self.queue_retry_loading = false;
        self.queue_retry_uncertain = false;
        self.queue_retry_message = None;
        self.queue_retry_client_id = None;
    }

    fn reset_branch_summary(&mut self) {
        self.branch_summary_request_id = self.branch_summary_request_id.wrapping_add(1);
        self.branch_summary_state = BranchSummaryState::Idle;
        self.branch_summary_entry = None;
    }

    fn reset_reasoning(&mut self) {
        self.reasoning_request_id = self.reasoning_request_id.wrapping_add(1);
        self.reasoning_state = ReasoningState::Idle;
        self.reasoning_dialog_open = false;
    }

    fn reset_model_switch(&mut self) {
        self.model_request_id = self.model_request_id.wrapping_add(1);
        self.model_state = ModelState::Idle;
        self.model_current = None;
    }

    fn reset_compact_plan(&mut self) {
        self.compact_plan_request_id = self.compact_plan_request_id.wrapping_add(1);
        self.compact_plan_state = CompactPlanState::Idle;
    }

    fn reset_compaction_control(&mut self) {
        self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
        self.compaction_start_target = None;
        self.compaction_start_busy = false;
        self.compaction_start_uncertain = false;
        self.compaction_start_message = None;
        self.compaction_abort_target = None;
        self.compaction_abort_busy = false;
        self.compaction_abort_uncertain = false;
        self.compaction_abort_message = None;
    }

    fn reset_tool_result(&mut self) {
        self.tool_result_request_id = self.tool_result_request_id.wrapping_add(1);
        self.tool_result_state = ToolResultState::Idle;
        self.tool_result_target = None;
        self.tool_result_open = false;
        self.tool_result_pending_cursor = None;
        self.tool_result_pending_whole = false;
    }

    fn request_tool_result(
        &mut self,
        target: &ToolResultTarget,
        cursor: Option<String>,
        whole: bool,
    ) {
        self.tool_result_request_id = self.tool_result_request_id.wrapping_add(1);
        self.tool_result_pending_cursor = Some(cursor.clone());
        self.tool_result_pending_whole = whole;
        if let ToolResultState::Loaded {
            busy,
            whole_busy,
            error,
            ..
        } = &mut self.tool_result_state
        {
            if whole {
                *whole_busy = true;
            } else {
                *busy = true;
            }
            *error = None;
        }
        let sent = self.commands.try_send(WorkerCommand::ReadToolResult {
            generation: self.generation,
            thread_id: target.thread_id.clone(),
            item_id: target.item_id.clone(),
            reference: target.reference.clone(),
            cursor,
            request_id: self.tool_result_request_id,
        });
        if sent.is_err() {
            self.tool_result_pending_cursor = None;
            self.tool_result_pending_whole = false;
            match &mut self.tool_result_state {
                ToolResultState::Loading => {
                    self.tool_result_state = ToolResultState::Failed {
                        reference: target.reference.clone(),
                        error: TOOL_RESULT_BUSY.to_owned(),
                        uncertain: false,
                    };
                }
                ToolResultState::Loaded {
                    busy,
                    whole_busy,
                    error,
                    whole,
                    whole_chunks,
                    ..
                } => {
                    *busy = false;
                    *whole_busy = false;
                    *error = Some(TOOL_RESULT_BUSY.to_owned());
                    if whole.is_some() {
                        *whole = None;
                        *whole_chunks = 0;
                    }
                }
                _ => {}
            }
        }
    }

    fn reset_item_content(&mut self) {
        self.item_content_request_id = self.item_content_request_id.wrapping_add(1);
        self.item_content_state = ItemContentState::Idle;
        self.item_content_target = None;
        self.item_content_open = false;
        self.item_content_pending_cursor = None;
        self.item_content_pending_whole = false;
    }

    fn request_item_content(
        &mut self,
        target: &ItemContentTarget,
        cursor: Option<String>,
        whole: bool,
    ) {
        self.item_content_request_id = self.item_content_request_id.wrapping_add(1);
        self.item_content_pending_cursor = Some(cursor.clone());
        self.item_content_pending_whole = whole;
        if let ItemContentState::Loaded {
            busy,
            whole_busy,
            error,
            ..
        } = &mut self.item_content_state
        {
            if whole {
                *whole_busy = true;
            } else {
                *busy = true;
            }
            *error = None;
        }
        let sent = self.commands.try_send(WorkerCommand::ReadItemContent {
            generation: self.generation,
            thread_id: target.thread_id.clone(),
            item_id: target.item_id.clone(),
            part: target.part.clone(),
            reference: target.reference.clone(),
            cursor,
            request_id: self.item_content_request_id,
        });
        if sent.is_err() {
            self.item_content_pending_cursor = None;
            self.item_content_pending_whole = false;
            match &mut self.item_content_state {
                ItemContentState::Loading => {
                    self.item_content_state = ItemContentState::Failed {
                        reference: target.reference.clone(),
                        error: CONTENT_BUSY.to_owned(),
                        uncertain: false,
                    };
                }
                ItemContentState::Loaded {
                    busy,
                    whole_busy,
                    error,
                    whole,
                    whole_characters,
                    whole_bytes,
                    whole_chunks,
                    ..
                } => {
                    *busy = false;
                    *whole_busy = false;
                    *error = Some(CONTENT_BUSY.to_owned());
                    if whole.is_some() {
                        *whole = None;
                        *whole_characters = 0;
                        *whole_bytes = 0;
                        *whole_chunks = 0;
                    }
                }
                _ => {}
            }
        }
    }

    fn reset_context_edit(&mut self) {
        self.context_edit_request_id = self.context_edit_request_id.wrapping_add(1);
        self.context_edit_state = ContextEditState::Idle;
        self.context_edit_item = None;
        self.context_edit_input.clear();
        self.context_edit_open = false;
    }

    fn reset_instructions(&mut self) {
        self.instructions_request_id = self.instructions_request_id.wrapping_add(1);
        self.instructions_write_request_id = self.instructions_write_request_id.wrapping_add(1);
        self.instructions_state = InstructionsState::Idle;
        self.instructions_open = false;
        self.instructions_edit_open = false;
        self.instructions_edit_input.clear();
        self.instructions_write_busy = false;
        self.instructions_write_uncertain = false;
        self.instructions_write_message = None;
        self.instructions_refresh_pending = false;
    }

    fn request_skills_refresh(&mut self) {
        let request_id = self.skills.begin();
        let generation = self.generation;
        if self
            .commands
            .try_send(WorkerCommand::ReadSkills {
                generation,
                request_id,
            })
            .is_err()
        {
            self.skills.finish(
                generation,
                generation,
                request_id,
                Err(skills::ReadError::Busy),
            );
        }
    }

    fn open_skill_edit(&mut self, skill_id: String, _digest: String) {
        let Some(digest) = self.skills.digest_of(&skill_id) else {
            return;
        };
        let request_id = self.skill_editor.open_edit(skill_id.clone(), digest);
        let generation = self.generation;
        if self
            .commands
            .try_send(WorkerCommand::ReadSkillBodyForEdit {
                generation,
                skill_id: skill_id.clone(),
                request_id,
            })
            .is_err()
        {
            self.skill_editor.finish_edit_body(
                generation,
                generation,
                request_id,
                &skill_id,
                Err(skills::ReadError::Busy),
            );
        }
    }

    fn handle_skill_editor_action(&mut self, action: skill_write::EditorAction) {
        match action {
            skill_write::EditorAction::None => {}
            skill_write::EditorAction::Close => self.skill_editor.close(),
            skill_write::EditorAction::ReloadCatalog => {
                self.skill_editor.close();
                self.request_skills_refresh();
            }
            skill_write::EditorAction::RequestEditBody {
                skill_id,
                request_id,
            } => {
                let generation = self.generation;
                if self
                    .commands
                    .try_send(WorkerCommand::ReadSkillBodyForEdit {
                        generation,
                        skill_id: skill_id.clone(),
                        request_id,
                    })
                    .is_err()
                {
                    self.skill_editor.finish_edit_body(
                        generation,
                        generation,
                        request_id,
                        &skill_id,
                        Err(skills::ReadError::Busy),
                    );
                }
            }
            skill_write::EditorAction::Submit {
                request_id,
                mutation,
            } => {
                let kind = mutation.kind();
                let target_id = match &mutation {
                    skill_write::Mutation::Create { id, .. }
                    | skill_write::Mutation::Write { id, .. }
                    | skill_write::Mutation::Delete { id, .. } => id.clone(),
                };
                let (method, params) = mutation.request();
                self.skill_mutation_request_id = request_id;
                let generation = self.generation;
                if self
                    .commands
                    .try_send(WorkerCommand::MutateSkill {
                        generation,
                        request_id,
                        kind,
                        target_id: target_id.clone(),
                        method,
                        params,
                    })
                    .is_err()
                {
                    let _ = self.skill_editor.finish_mutation(
                        generation,
                        generation,
                        request_id,
                        kind,
                        Err(RpcError::message("Harness 宿主已关闭")),
                    );
                }
            }
        }
    }

    fn start_skill_body(&mut self, skill_id: String) {
        let request_id = self.skills.select(skill_id.clone());
        let generation = self.generation;
        if self
            .commands
            .try_send(WorkerCommand::ReadSkillBody {
                generation,
                skill_id: skill_id.clone(),
                request_id,
            })
            .is_err()
        {
            self.skills.finish_detail(
                generation,
                generation,
                request_id,
                &skill_id,
                Err(skills::ReadError::Busy),
            );
        }
    }

    fn close_queue_get(&mut self) -> Option<String> {
        let closed_id = self.queue_get_target.take().map(|target| target.id);
        self.queue_get_request_id = self.queue_get_request_id.wrapping_add(1);
        self.queue_get_detail = None;
        self.queue_get_busy = false;
        self.queue_get_error = None;
        closed_id
    }
}

impl App for NativeApp {
    fn update(&mut self, app: &mut AppControl<'_>) {
        if !self.initialized {
            self.initialized = true;
            self.notifications = match Notifications::new("BOSS Harness", app.waker()) {
                Ok(notifications) => Some(notifications),
                Err(_) => None,
            };
            let _ = self.commands.try_send(WorkerCommand::SetWaker(app.waker()));
            self.list_request_id = self.list_request_id.wrapping_add(1);
            let request_id = self.list_request_id;
            let archived = self.lists.show_archived;
            let _ = self.commands.try_send(WorkerCommand::Reconnect {
                archived,
                request_id,
            });
        }
        while let Ok(event) = self.events.try_recv() {
            match event {
                UiEvent::State { generation, state } => {
                    if generation < self.generation {
                        continue;
                    }
                    if generation != self.generation || !matches!(state, ConnectionState::Ready) {
                        self.skills.reset();
                        self.skill_editor.reset();
                        self.composer.skill_ids.clear();
                        self.composer.pending_skill_ids = None;
                        self.composer.pending_auto_compaction = None;
                        self.composer.auto_compaction.reset();
                        self.reset_tool_result();
                        self.reset_item_content();
                        self.reset_reasoning();
                        self.reset_branch_summary();
                        self.session_branch_summary_read = false;
                        self.reset_export();
                        self.reset_compaction_job();
                        self.reset_compaction_control();
                        self.reset_task_check();
                        self.reset_recovery();
                        self.reset_runtime_resources();
                        self.reset_connection_report();
                        self.reset_request_snapshots();
                        self.reset_turn_read();
                        self.reset_continuation_precheck();
                        self.reset_leaf_state();
                        self.reset_branch_endpoints();
                        self.session_leaf = false;
                        self.session_branch_tree = false;
                        self.session_branch_views = false;
                        self.thread_export = false;
                    }
                    let failed_queue_get_target =
                        if matches!(state, ConnectionState::Failed(_) | ConnectionState::Stopped) {
                            self.queue_get_target.clone()
                        } else {
                            None
                        };
                    self.generation = generation;
                    if matches!(
                        state,
                        ConnectionState::Starting
                            | ConnectionState::Failed(_)
                            | ConnectionState::Stopped
                    ) {
                        self.turn_states.clear();
                        self.clear_selection();
                        let show_archived = self.lists.show_archived;
                        self.lists.reset(show_archived);
                    }
                    if let Some(target) = failed_queue_get_target {
                        self.queue_get_target = Some(target);
                        self.queue_get_error = Some(QUEUE_GET_UNCONFIRMED.to_owned());
                    }
                    self.state = state;
                }
                UiEvent::ThreadsFirstPage {
                    generation,
                    archived,
                    request_id,
                    result,
                } => {
                    if generation != self.generation || request_id != self.list_request_id {
                        continue;
                    }
                    match result {
                        Ok(page) => {
                            let list = self.lists.get_mut(archived);
                            if let Err(message) = apply_threads_first_page(list, page) {
                                fail_threads_page(list, message.clone());
                                if matches!(self.state, ConnectionState::Starting) {
                                    self.state = ConnectionState::Failed(message);
                                }
                                continue;
                            }
                            self.state = ConnectionState::Ready;
                            self.turn_states
                                .retain(|thread_id, _| self.lists.contains_thread(thread_id));
                            if archived == self.lists.show_archived
                                && !selection_in_list(
                                    self.selected_thread.as_deref(),
                                    self.lists.active(),
                                )
                            {
                                self.clear_selection();
                            }
                        }
                        Err(message) => {
                            if matches!(self.state, ConnectionState::Starting) {
                                self.state = ConnectionState::Failed(message);
                            } else {
                                fail_threads_page(self.lists.get_mut(archived), message);
                            }
                        }
                    }
                }
                UiEvent::ThreadsPage {
                    generation,
                    archived,
                    cursor,
                    request_id,
                    result,
                } => {
                    if generation != self.generation || request_id != self.list_request_id {
                        continue;
                    }
                    let list = self.lists.get_mut(archived);
                    if list.pending_cursor.as_deref() != Some(cursor.as_str()) {
                        continue;
                    }
                    match result {
                        Ok(page) => {
                            if let Err(message) = append_thread_rows(list, archived, &cursor, page)
                            {
                                fail_threads_page(list, message);
                            }
                        }
                        Err(message) => fail_threads_page(list, message),
                    }
                }
                UiEvent::ThreadDetail {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if accepts_event(generation, self.generation, request_id, self.request_id)
                        && self.selected_thread.as_deref() == Some(&thread_id)
                    {
                        self.detail = match result {
                            Ok(detail) => {
                                self.model_current = detail
                                    .provider
                                    .as_ref()
                                    .zip(detail.model.as_ref())
                                    .map(|(provider, model)| (provider.clone(), model.clone()));
                                DetailState::Loaded {
                                    detail,
                                    loading_more: false,
                                    error: None,
                                }
                            }
                            Err(error) => DetailState::Failed(error),
                        };
                    }
                }
                UiEvent::ThreadCreated {
                    generation,
                    request_id,
                    result,
                } => {
                    if generation != self.generation
                        || request_id != self.create_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    self.creating_thread = false;
                    match result {
                        Ok(created) => {
                            self.create_error = None;
                            if self.lists.show_archived {
                                self.create_error =
                                    Some("已归档筛选下不显示新建会话，请切回会话列表".into());
                                continue;
                            }
                            let inserted = {
                                let list = self.lists.get_mut(false);
                                insert_created_thread(
                                    &mut list.rows,
                                    created.clone(),
                                    MAX_LOADED_THREADS,
                                )
                            };
                            if inserted {
                                self.clear_selection();
                                self.turn_states.clear();
                                self.select_thread(created.id);
                            }
                        }
                        Err(error) => {
                            self.create_error = Some(thread_start_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::ThreadArchived {
                    generation,
                    archived,
                    request_id,
                    result,
                } => {
                    if generation != self.generation
                        || request_id != self.archive_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    self.archiving = None;
                    match result {
                        Ok(row) => {
                            self.archive_error = None;
                            let removed = {
                                let list = self.lists.get_mut(archived);
                                remove_thread_row(&mut list.rows, &row.id)
                            };
                            if removed {
                                self.clear_selection();
                                self.turn_states.clear();
                            } else {
                                self.archive_error = Some("会话不在当前列表，已为你刷新".into());
                            }
                            self.list_request_id = self.list_request_id.wrapping_add(1);
                            let list_request_id = self.list_request_id;
                            let sent = self
                                .commands
                                .try_send(WorkerCommand::RefreshThreads {
                                    archived,
                                    request_id: list_request_id,
                                })
                                .is_ok();
                            let list = self.lists.get_mut(archived);
                            if sent {
                                list.refreshing = true;
                                list.error = None;
                            } else {
                                list.error = Some("刷新队列繁忙，请稍后重试".into());
                            }
                        }
                        Err(error) => {
                            let text = if archived {
                                archive_error_text(&error)
                            } else {
                                unarchive_error_text(&error)
                            };
                            self.archive_error = Some(text.to_owned());
                        }
                    }
                }
                UiEvent::ThreadRenamed {
                    generation,
                    request_id,
                    result,
                } => {
                    if generation != self.generation
                        || request_id != self.rename_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    self.renaming = None;
                    match result {
                        Ok(row) => {
                            self.rename_error = None;
                            self.rename_editing = None;
                            self.rename_input.clear();
                            let updated = {
                                let list = self.lists.get_mut(self.lists.show_archived);
                                update_thread_title(&mut list.rows, &row.id, &row.title)
                            };
                            if !updated {
                                self.rename_error = Some("会话不在当前列表，已为你刷新".into());
                            }
                            if let DetailState::Loaded { detail, .. } = &mut self.detail {
                                if detail.id == row.id {
                                    detail.title = row.title.clone();
                                }
                            }
                            self.list_request_id = self.list_request_id.wrapping_add(1);
                            let list_request_id = self.list_request_id;
                            let archived = self.lists.show_archived;
                            let sent = self
                                .commands
                                .try_send(WorkerCommand::RefreshThreads {
                                    archived,
                                    request_id: list_request_id,
                                })
                                .is_ok();
                            let list = self.lists.get_mut(archived);
                            if sent {
                                list.refreshing = true;
                                list.error = None;
                            } else {
                                list.error = Some("刷新队列繁忙，请稍后重试".into());
                            }
                        }
                        Err(error) => {
                            self.rename_error = Some(rename_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::SearchResults {
                    generation,
                    request_id,
                    result,
                } => {
                    if generation != self.generation
                        || request_id != self.search_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    self.search.searching = false;
                    match result {
                        Ok(results) => {
                            self.search.error = None;
                            self.search.results = Some(results);
                        }
                        Err(error) => {
                            self.search.error = Some(search_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::ThreadPage {
                    generation,
                    thread_id,
                    snapshot_id,
                    request_id,
                    result,
                } => {
                    if !accepts_event(generation, self.generation, request_id, self.request_id)
                        || self.selected_thread.as_deref() != Some(&thread_id)
                    {
                        continue;
                    }
                    if let DetailState::Loaded {
                        detail,
                        loading_more,
                        error,
                    } = &mut self.detail
                    {
                        if detail.snapshot_id != snapshot_id {
                            continue;
                        }
                        *loading_more = false;
                        match result {
                            Ok(page) => {
                                if let Err(message) = append_thread_page(detail, page) {
                                    *error = Some(message);
                                } else {
                                    *error = None;
                                }
                            }
                            Err(message) => *error = Some(message),
                        }
                    }
                }
                UiEvent::TurnStatus { generation, event } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if !accepts_turn_event_where(
                        generation,
                        self.generation,
                        |thread_id| self.lists.contains_thread(thread_id),
                        self.turn_states.get(&event.thread_id),
                        &event,
                    ) {
                        continue;
                    }
                    apply_turn_status(&mut self.turn_states, event);
                }
                UiEvent::StreamDelta { generation, delta } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if generation != self.generation {
                        continue;
                    }
                    if self.selected_thread.as_deref() != Some(delta.thread_id.as_str()) {
                        continue;
                    }
                    let streams = self
                        .stream_drafts
                        .entry(delta.thread_id.clone())
                        .or_default();
                    if delta.completed {
                        streams.remove(&delta.item_id);
                    } else {
                        streams.insert(
                            delta.item_id.clone(),
                            StreamDraft {
                                text: delta.text,
                                truncated: delta.truncated,
                            },
                        );
                    }
                }
                UiEvent::StreamReconcile {
                    generation,
                    thread_id,
                } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if generation != self.generation {
                        continue;
                    }
                    if self.selected_thread.as_deref() != Some(thread_id.as_str()) {
                        continue;
                    }
                    self.stream_drafts.remove(&thread_id);
                    self.request_id = self.request_id.wrapping_add(1);
                    let request_id = self.request_id;
                    self.detail = match self.commands.try_send(WorkerCommand::ReadThread {
                        thread_id: thread_id.clone(),
                        request_id,
                    }) {
                        Ok(()) => DetailState::Loading,
                        Err(mpsc::TrySendError::Full(_)) => {
                            DetailState::Failed("会话读取繁忙，请稍后重试".into())
                        }
                        Err(mpsc::TrySendError::Disconnected(_)) => {
                            DetailState::Failed("Harness 宿主已关闭，请重新连接".into())
                        }
                    };
                }
                UiEvent::TurnStarted {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if !accepts_event(generation, self.generation, request_id, self.request_id) {
                        continue;
                    }
                    if self.selected_thread.as_deref() != Some(thread_id.as_str()) {
                        continue;
                    }
                    self.composer.sending = false;
                    let pending_compaction = self.composer.pending_auto_compaction.take();
                    match result {
                        Ok((turn_id, deduplicated)) => {
                            self.composer.auto_compaction.discard_consumed();
                            self.composer.error = None;
                            self.composer.input.clear();
                            self.composer.pending_send = None;
                            self.composer.client_user_message_id = None;
                            if let Some(submitted) = self.composer.pending_skill_ids.take() {
                                retain_unsubmitted(&mut self.composer.skill_ids, &submitted);
                            }
                            self.composer.turn_id = Some(turn_id);
                            if deduplicated {
                                self.composer.error = Some("已并入现有回合".into());
                            }
                            self.request_id = self.request_id.wrapping_add(1);
                            let request_id = self.request_id;
                            self.detail = match self.commands.try_send(WorkerCommand::ReadThread {
                                thread_id: thread_id.clone(),
                                request_id,
                            }) {
                                Ok(()) => DetailState::Loading,
                                Err(mpsc::TrySendError::Full(_)) => {
                                    DetailState::Failed("会话读取繁忙，请稍后重试".into())
                                }
                                Err(mpsc::TrySendError::Disconnected(_)) => {
                                    DetailState::Failed("Harness 宿主已关闭，请重新连接".into())
                                }
                            };
                        }
                        Err(message) => {
                            self.composer.pending_skill_ids = None;
                            let kind = classify_turn_start_error(&message);
                            match (kind, pending_compaction) {
                                (TurnStartErrorKind::Rejected, Some((policy, stamp))) => {
                                    self.composer.auto_compaction.restore(policy, stamp)
                                }
                                _ => self.composer.auto_compaction.discard_consumed(),
                            }
                            self.composer.error = Some(turn_start_error_text(kind).to_owned());
                        }
                    }
                }
                UiEvent::TurnInterrupted {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if !accepts_event(generation, self.generation, request_id, self.request_id) {
                        continue;
                    }
                    if self.selected_thread.as_deref() != Some(thread_id.as_str()) {
                        continue;
                    }
                    self.composer.interrupting = false;
                    match result {
                        Ok(interrupted) => {
                            self.composer.error =
                                Some(interrupt_outcome_text(interrupted).to_owned());
                        }
                        Err(message) => {
                            let kind = classify_turn_interrupt_error(&message);
                            self.composer.error = Some(turn_interrupt_error_text(kind).to_owned());
                        }
                    }
                }
                UiEvent::QueueAdded {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_add(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_add_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                        )
                    {
                        continue;
                    }
                    self.queue_add_request_id = self.queue_add_request_id.wrapping_add(1);
                    self.composer.sending = false;
                    let pending_compaction = self.composer.pending_auto_compaction.take();
                    match result {
                        Ok(addition) => {
                            self.composer.auto_compaction.discard_consumed();
                            self.composer.error = if addition.deduplicated {
                                Some("已复用现有排队消息".into())
                            } else {
                                None
                            };
                            self.composer.input.clear();
                            self.composer.pending_send = None;
                            self.composer.client_user_message_id = None;
                            if let Some(submitted) = self.composer.pending_skill_ids.take() {
                                retain_unsubmitted(&mut self.composer.skill_ids, &submitted);
                            }
                        }
                        Err(error) => {
                            self.composer.pending_skill_ids = None;
                            let rejected =
                                matches!(error.code, Some(-32602 | -32003 | -32004 | -32005));
                            match (rejected, pending_compaction) {
                                (true, Some((policy, stamp))) => {
                                    self.composer.auto_compaction.restore(policy, stamp)
                                }
                                _ => self.composer.auto_compaction.discard_consumed(),
                            }
                            self.composer.error = Some(queue_add_error_text(&error).to_owned());
                            if matches!(
                                error.code,
                                Some(-32601 | -32602 | -32003 | -32004 | -32005)
                            ) {
                                self.composer.client_user_message_id = None;
                            }
                        }
                    }
                }
                UiEvent::QueueList {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_queue_event(
                        generation,
                        self.generation,
                        request_id,
                        self.queue_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.queue_state = match result {
                        Ok(snapshot) => {
                            let closed_get_id = self
                                .queue_get_target
                                .as_ref()
                                .filter(|target| {
                                    !snapshot.items.iter().any(|item| item.id == target.id)
                                })
                                .map(|target| target.id.clone());
                            if let Some(closed_id) = closed_get_id {
                                let _ = self.close_queue_get();
                                self.queue_get_focus_pending = Some(closed_id);
                            }
                            let stale_update_target =
                                self.queue_update_target.as_ref().is_some_and(|target| {
                                    !snapshot.items.iter().any(|item| {
                                        item.id == target.id
                                            && item.kind == queue::QueueKind::FollowUp
                                            && item.status == QueueStatus::Queued
                                    })
                                });
                            if stale_update_target
                                && !self.queue_update_busy
                                && !self.queue_update_loading
                            {
                                self.reset_queue_update();
                            }
                            let stale_steer_target =
                                self.queue_steer_target.as_ref().is_some_and(|target| {
                                    !snapshot.items.iter().any(|item| {
                                        item.id == target.id
                                            && item.kind == queue::QueueKind::FollowUp
                                            && item.status == QueueStatus::Queued
                                    })
                                });
                            if stale_steer_target
                                && !self.queue_steer_busy
                                && !self.queue_steer_loading
                            {
                                self.reset_queue_steer();
                            }
                            let stale_retry_target =
                                self.queue_retry_target.as_ref().is_some_and(|target| {
                                    !snapshot.items.iter().any(|item| {
                                        item.id == target.id
                                            && item.kind == queue::QueueKind::FollowUp
                                            && item.status == QueueStatus::Paused
                                    })
                                });
                            if stale_retry_target
                                && !self.queue_retry_busy
                                && !self.queue_retry_loading
                            {
                                self.reset_queue_retry();
                            }
                            QueueState::Loaded {
                                snapshot,
                                refreshing: false,
                                error: None,
                            }
                        }
                        Err(error) => {
                            match std::mem::replace(&mut self.queue_state, QueueState::Idle) {
                                QueueState::Loaded { snapshot, .. } => QueueState::Loaded {
                                    snapshot,
                                    refreshing: false,
                                    error: Some(error),
                                },
                                _ => QueueState::Failed,
                            }
                        }
                    };
                }
                UiEvent::QueueItemRead {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    let current_queue_id = self
                        .queue_get_target
                        .as_ref()
                        .map(|target| target.id.as_str());
                    if !accepts_queue_get(
                        generation,
                        self.generation,
                        request_id,
                        self.queue_get_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &queue_id,
                        current_queue_id,
                    ) {
                        continue;
                    }
                    self.queue_get_request_id = self.queue_get_request_id.wrapping_add(1);
                    self.queue_get_busy = false;
                    match result {
                        Ok(detail) => {
                            self.queue_get_detail = Some(detail);
                            self.queue_get_error = None;
                        }
                        Err(error) => {
                            self.queue_get_error = Some(queue_get_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::QueueUpdateBodyLoaded {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_update(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_update_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_update_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_update_loading = false;
                    match result {
                        Ok(detail)
                            if detail.kind == queue::QueueKind::FollowUp
                                && detail.status == QueueStatus::Queued
                                && !detail.input_truncated =>
                        {
                            self.queue_update_input = detail.input;
                            self.queue_update_message = None;
                        }
                        Ok(_) => {
                            self.queue_update_input.clear();
                            self.queue_update_message =
                                Some("队列消息已变化或正文不完整，请刷新队列后再编辑".into());
                            self.queue_update_uncertain = true;
                        }
                        Err(error) => {
                            self.queue_update_input.clear();
                            self.queue_update_message =
                                Some(queue_get_error_text(&error).to_owned());
                            self.queue_update_uncertain = true;
                        }
                    }
                }
                UiEvent::QueueUpdated {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_update(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_update_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_update_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_update_busy = false;
                    match result {
                        Ok(receipt) => {
                            self.queue_update_message = None;
                            self.queue_update_target = None;
                            self.queue_update_input.clear();
                            self.queue_update_loading = false;
                            self.queue_update_uncertain = false;
                            self.queue_update_request_id =
                                self.queue_update_request_id.wrapping_add(1);
                            let _ = receipt;
                        }
                        Err(error) => {
                            self.queue_update_message =
                                Some(queue_update_error_text(&error).to_owned());
                            if !matches!(error.code, Some(-32602 | -32003 | -32005)) {
                                self.queue_update_input.clear();
                                self.queue_update_uncertain = true;
                            }
                        }
                    }
                }
                UiEvent::QueueSteerBodyLoaded {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_steer(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_steer_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_steer_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_steer_loading = false;
                    self.queue_steer_source = None;
                    match result {
                        Ok(source) if queue_steer_source_eligible(&source) => {
                            self.queue_steer_source = Some(source);
                            self.queue_steer_message = None;
                        }
                        Ok(_) => {
                            self.queue_steer_message =
                                Some(QUEUE_STEER_SOURCE_INELIGIBLE.to_owned());
                        }
                        Err(error) => {
                            self.queue_steer_message =
                                Some(queue_steer_source_error_text(&error).to_owned());
                            self.queue_steer_uncertain = true;
                        }
                    }
                }
                UiEvent::QueueSteered {
                    generation,
                    thread_id,
                    queue_id,
                    expected_turn_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_steer(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_steer_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_steer_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_steer_busy = false;
                    self.queue_steer_source = None;
                    match result {
                        Ok(receipt) => {
                            if receipt.id == queue_id
                                && receipt.expected_turn_id == expected_turn_id
                            {
                                self.queue_steer_target = None;
                                self.queue_steer_loading = false;
                                self.queue_steer_uncertain = false;
                                self.queue_steer_message = None;
                                self.queue_steer_request_id =
                                    self.queue_steer_request_id.wrapping_add(1);
                            } else {
                                self.queue_steer_uncertain = true;
                                self.queue_steer_message = Some(
                                    "转为当前回合结果未确认，请刷新队列后再试，不会自动重试".into(),
                                );
                            }
                        }
                        Err(error) => {
                            self.queue_steer_message =
                                Some(queue_steer_error_text(&error).to_owned());
                            if matches!(error.code, Some(-32602 | -32003 | -32004 | -32005)) {
                                self.queue_steer_uncertain = false;
                            } else {
                                self.queue_steer_uncertain = true;
                            }
                        }
                    }
                }
                UiEvent::QueueRetryBodyLoaded {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_retry(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_retry_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_retry_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_retry_loading = false;
                    self.queue_retry_source = None;
                    self.queue_retry_client_id = None;
                    match result {
                        Ok(source) if queue_retry_source_eligible(&source) => {
                            self.queue_retry_client_id = Some(
                                source
                                    .client_user_message_id
                                    .clone()
                                    .unwrap_or_else(next_client_user_message_id),
                            );
                            self.queue_retry_source = Some(source);
                            self.queue_retry_message = None;
                        }
                        Ok(_) => {
                            self.queue_retry_message =
                                Some(QUEUE_RETRY_SOURCE_INELIGIBLE.to_owned());
                        }
                        Err(error) => {
                            self.queue_retry_message =
                                Some(queue_retry_source_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::QueueRetried {
                    generation,
                    thread_id,
                    queue_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready)
                        || !accepts_queue_retry(
                            generation,
                            self.generation,
                            request_id,
                            self.queue_retry_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &queue_id,
                            self.queue_retry_target
                                .as_ref()
                                .map(|target| target.id.as_str()),
                        )
                    {
                        continue;
                    }
                    self.queue_retry_busy = false;
                    self.queue_retry_source = None;
                    match result {
                        Ok(outcome) => {
                            self.queue_retry_message = match outcome.outcome {
                                QueueRetryOutcome::Retried => None,
                                QueueRetryOutcome::DuplicateId => {
                                    Some(QUEUE_RETRY_ADD_DUPLICATE_ID.to_owned())
                                }
                                QueueRetryOutcome::PartialRejected => {
                                    Some(QUEUE_RETRY_PARTIAL_REJECTED.to_owned())
                                }
                                QueueRetryOutcome::PartialUnconfirmed => {
                                    Some(QUEUE_RETRY_PARTIAL_UNCONFIRMED.to_owned())
                                }
                            };
                            if outcome.outcome == QueueRetryOutcome::Retried {
                                self.queue_retry_target = None;
                                self.queue_retry_loading = false;
                                self.queue_retry_uncertain = false;
                                self.queue_retry_client_id = None;
                                self.queue_retry_request_id =
                                    self.queue_retry_request_id.wrapping_add(1);
                            } else {
                                self.queue_retry_uncertain = true;
                                self.queue_retry_client_id = None;
                            }
                        }
                        Err(error) => {
                            self.queue_retry_message =
                                Some(queue_retry_add_error_text(&error).to_owned());
                            if matches!(error.code, Some(-32602 | -32003 | -32004 | -32005)) {
                                self.queue_retry_uncertain = false;
                                self.queue_retry_client_id = None;
                            } else {
                                self.queue_retry_uncertain = true;
                                self.queue_retry_client_id = None;
                            }
                        }
                    }
                }
                UiEvent::QueueRemoved {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !matches!(self.state, ConnectionState::Ready) {
                        continue;
                    }
                    if !accepts_queue_removal(
                        generation,
                        self.generation,
                        request_id,
                        self.queue_remove_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.queue_remove_busy = false;
                    match result {
                        Ok(removal) => {
                            if self
                                .queue_get_target
                                .as_ref()
                                .is_some_and(|target| target.id == removal.id)
                            {
                                let _ = self.close_queue_get();
                            }
                            let previous_order = std::mem::take(&mut self.queue_remove_order);
                            self.queue_remove_message = None;
                            self.queue_remove_target = None;
                            self.queue_focus_pending = Some(QueueFocusPending {
                                removed_id: removal.id,
                                previous_order,
                            });
                        }
                        Err(error) => {
                            self.queue_remove_message =
                                Some(queue_remove_error_text(&error).to_owned());
                        }
                    }
                }
                UiEvent::Approvals {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_event(
                        generation,
                        self.generation,
                        request_id,
                        self.approval_request_id,
                    ) || self.selected_thread.as_deref() != Some(thread_id.as_str())
                    {
                        continue;
                    }
                    self.approval_state = match result {
                        Ok(list) => ApprovalState::Loaded { list, error: None },
                        Err(message) => ApprovalState::Loaded {
                            list: ApprovalList {
                                approvals: Vec::new(),
                                truncated: false,
                                thread_counts: Vec::new(),
                            },
                            error: Some(message),
                        },
                    };
                }
                UiEvent::ApprovalNotice { generation, event } => {
                    if generation != self.generation
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    match event {
                        ApprovalNotifyEvent::Requested(notice) => {
                            if self
                                .notice_book
                                .should_notify(&notice.approval_id, &notice.thread_id)
                            {
                                if let Some(notifications) = &self.notifications {
                                    let (title, body) = notice_text(&notice);
                                    let _ = notifications.send(
                                        notice.approval_id.clone(),
                                        Notification::new(title).body(body).show_in_front(true),
                                    );
                                }
                            }
                        }
                        ApprovalNotifyEvent::Decided(approval_id) => {
                            self.notice_book.decide(&approval_id);
                            self.approval_desk.decide(&approval_id);
                            if self.approval_respond_in_flight.as_deref()
                                == Some(approval_id.as_str())
                            {
                                self.approval_respond_in_flight = None;
                            }
                            if let Some(notifications) = &self.notifications {
                                notifications.remove(&approval_id);
                            }
                        }
                    }
                }
                UiEvent::ApprovalRequested {
                    generation,
                    request,
                } => {
                    if generation != self.generation
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    if self.approval_desk.insert(request.clone()) {
                        if self
                            .notice_book
                            .should_notify(&request.approval_id, &request.thread_id)
                        {
                            if let Some(notifications) = &self.notifications {
                                let (title, body) = notice_text(&ApprovalNotice {
                                    approval_id: request.approval_id.clone(),
                                    thread_id: request.thread_id.clone(),
                                    tool_name: request.tool_name.clone(),
                                    summary: request.summary.clone(),
                                    deadline: request.deadline,
                                    consequential: request.consequential,
                                });
                                let _ = notifications.send(
                                    request.approval_id.clone(),
                                    Notification::new(title).body(body).show_in_front(true),
                                );
                            }
                        }
                    }
                }
                UiEvent::ApprovalResponded {
                    generation,
                    approval_id,
                    result,
                } => {
                    if generation != self.generation
                        || !matches!(self.state, ConnectionState::Ready)
                        || self.approval_respond_in_flight.as_deref() != Some(approval_id.as_str())
                    {
                        continue;
                    }
                    self.approval_respond_in_flight = None;
                    self.approval_desk_message = Some(match result {
                        Ok(response) => approval_response_text(&response),
                        Err(error) => error.text(),
                    });
                    self.approval_desk.decide(&approval_id);
                    self.notice_book.decide(&approval_id);
                    if let Some(notifications) = &self.notifications {
                        notifications.remove(&approval_id);
                    }
                    self.approval_refresh = true;
                }
                UiEvent::BranchSummaryRead {
                    generation,
                    thread_id,
                    entry_id,
                    request_id,
                    result,
                } => {
                    if !accepts_branch_summary_read(
                        generation,
                        self.generation,
                        request_id,
                        self.branch_summary_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &entry_id,
                        self.branch_summary_entry.as_deref(),
                    ) {
                        continue;
                    }
                    let previous =
                        std::mem::replace(&mut self.branch_summary_state, BranchSummaryState::Idle);
                    self.branch_summary_state = match result {
                        Ok(body) => BranchSummaryState::Loaded {
                            body: Some(body),
                            loading: false,
                            error: None,
                        },
                        Err(message) => match previous {
                            BranchSummaryState::Loaded { body, .. } => BranchSummaryState::Loaded {
                                body,
                                loading: false,
                                error: Some(message),
                            },
                            _ => BranchSummaryState::Failed(message),
                        },
                    };
                }
                UiEvent::InstructionsRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_instructions_read(
                        generation,
                        self.generation,
                        request_id,
                        self.instructions_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    let previous =
                        std::mem::replace(&mut self.instructions_state, InstructionsState::Idle);
                    self.instructions_state = match result {
                        Ok(view) => {
                            if self.instructions_write_uncertain && !self.instructions_write_busy {
                                self.instructions_write_uncertain = false;
                                self.instructions_write_message = None;
                                self.instructions_edit_input = view.content.clone();
                            }
                            InstructionsState::Loaded { view, error: None }
                        }
                        Err(message) => match previous {
                            InstructionsState::Loaded { view, .. } => InstructionsState::Loaded {
                                view,
                                error: Some(message),
                            },
                            _ => InstructionsState::Failed(message),
                        },
                    };
                }
                UiEvent::InstructionsWritten {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_instructions_write(
                        generation,
                        self.generation,
                        request_id,
                        self.instructions_write_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.instructions_write_busy = false;
                    match result {
                        Ok(_receipt) => {
                            self.instructions_edit_open = false;
                            self.instructions_edit_input.clear();
                            self.instructions_write_uncertain = false;
                            self.instructions_write_message = None;
                            self.instructions_refresh_pending = true;
                        }
                        Err(error) => {
                            let message = instructions_write_error_text(&error).to_owned();
                            if instructions_write_should_refresh(&Err(error)) {
                                self.instructions_write_message = Some(message);
                                self.instructions_refresh_pending = true;
                            } else {
                                self.instructions_edit_input.clear();
                                self.instructions_write_uncertain = true;
                                self.instructions_write_message = Some(message);
                            }
                        }
                    }
                }
                UiEvent::Skills {
                    generation,
                    request_id,
                    result,
                } => {
                    self.skills
                        .finish(generation, self.generation, request_id, result);
                    if let Some(catalog) = self.skills.catalog_skills() {
                        prune_missing(&mut self.composer.skill_ids, catalog);
                    }
                    if matches!(self.state, ConnectionState::Ready) {
                        let writable = self.skills.writable_skills();
                        self.skill_editor.on_catalog_changed(&writable);
                    }
                }
                UiEvent::SkillBody {
                    generation,
                    skill_id,
                    request_id,
                    result,
                } => {
                    self.skills.finish_detail(
                        generation,
                        self.generation,
                        request_id,
                        &skill_id,
                        result,
                    );
                }
                UiEvent::SkillEditBody {
                    generation,
                    skill_id,
                    request_id,
                    result,
                } => {
                    self.skill_editor.finish_edit_body(
                        generation,
                        self.generation,
                        request_id,
                        &skill_id,
                        result,
                    );
                }
                UiEvent::SkillMutated {
                    generation,
                    request_id,
                    kind,
                    target_id,
                    result,
                } => {
                    if !skill_write::accepts_skill_mutation(
                        generation,
                        self.generation,
                        request_id,
                        self.skill_mutation_request_id,
                    ) {
                        continue;
                    }
                    let outcome = self.skill_editor.finish_mutation(
                        generation,
                        self.generation,
                        request_id,
                        kind,
                        result,
                    );
                    match outcome {
                        skill_write::MutationOutcome::Ignored => continue,
                        skill_write::MutationOutcome::Rejected => {
                            self.request_skills_refresh();
                        }
                        skill_write::MutationOutcome::Succeeded => {
                            let _ = target_id;
                            self.request_skills_refresh();
                        }
                        skill_write::MutationOutcome::Uncertain => {}
                    }
                }
                UiEvent::Capabilities {
                    generation,
                    request_id,
                    config,
                    tools,
                    session_branch_summary_read,
                    thread_export,
                    session_leaf,
                    session_branch_tree,
                    session_branch_views,
                } => {
                    if !accepts_event(
                        generation,
                        self.generation,
                        request_id,
                        self.capability_request_id,
                    ) {
                        continue;
                    }
                    let previous =
                        std::mem::replace(&mut self.capability_state, CapabilityState::Idle);
                    self.capability_state = apply_capability_read(previous, config, tools);
                    self.session_branch_summary_read = session_branch_summary_read;
                    self.thread_export = thread_export;
                    self.session_leaf = session_leaf;
                    self.session_branch_tree = session_branch_tree;
                    self.session_branch_views = session_branch_views;
                    if let CapabilityState::Loaded { snapshot, .. } = &self.capability_state {
                        let defaults = snapshot.config.as_ref().and_then(compaction_defaults);
                        self.composer.auto_compaction.sync_defaults(defaults);
                    }
                }
                UiEvent::ExportPreviewRead {
                    generation,
                    thread_id,
                    request,
                    request_id,
                    result,
                } => {
                    let current = ExportRequest {
                        view: self.export_view,
                        format: self.export_format,
                        include_tool_results: self.export_include_tools,
                    };
                    if !accepts_export_preview(
                        generation,
                        self.generation,
                        request_id,
                        self.export_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        request,
                        current,
                    ) {
                        continue;
                    }
                    self.export_state = match result {
                        Ok(preview) => ExportState::Loaded {
                            preview,
                            error: None,
                        },
                        Err(error) => ExportState::Failed(export_error_text(&error).to_owned()),
                    };
                }
                UiEvent::CompactionStarted {
                    generation,
                    thread_id,
                    through_turn_id,
                    source_digest,
                    request_id,
                    result,
                } => {
                    let target = self.compaction_start_target.clone();
                    if generation != self.generation
                        || request_id != self.compaction_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                        || self.selected_thread.as_deref() != Some(thread_id.as_str())
                        || target.as_ref().is_none_or(|target| {
                            target.thread_id != thread_id
                                || target.through_turn_id != through_turn_id
                                || target.source_digest != source_digest
                        })
                        || !accepts_compaction_start(
                            generation,
                            self.generation,
                            request_id,
                            self.compaction_request_id,
                            &thread_id,
                            self.selected_thread.as_deref(),
                            &source_digest,
                            target.as_ref().map(|target| target.source_digest.as_str()),
                        )
                    {
                        continue;
                    }
                    self.compaction_start_busy = false;
                    match result {
                        Ok(started) => {
                            self.compaction_start_target = None;
                            self.compaction_start_uncertain = false;
                            self.compaction_start_message = None;
                            self.compact_plan_state = CompactPlanState::Idle;
                            self.compact_plan_request_id =
                                self.compact_plan_request_id.wrapping_add(1);
                            self.compaction_job_request_id =
                                self.compaction_job_request_id.wrapping_add(1);
                            self.compaction_job_id = started.job.job_id.clone();
                            self.compaction_job_state = CompactionJobState::Loaded(started.job);
                            self.instructions_refresh_pending = true;
                        }
                        Err(error) => {
                            let text = compaction_start_error_text(&error);
                            if compaction_start_should_refresh(&Err(error)) {
                                self.compact_plan_state = CompactPlanState::Idle;
                                self.compact_plan_request_id =
                                    self.compact_plan_request_id.wrapping_add(1);
                                self.compaction_start_uncertain = false;
                                self.compaction_start_message = Some(text.to_owned());
                            } else {
                                self.compaction_start_uncertain = true;
                                self.compaction_start_message = Some(text.to_owned());
                            }
                        }
                    }
                }
                UiEvent::CompactionAborted {
                    generation,
                    thread_id,
                    job_id,
                    source_digest,
                    request_id,
                    result,
                } => {
                    let target = self.compaction_abort_target.clone();
                    if generation != self.generation
                        || request_id != self.compaction_request_id
                        || !matches!(self.state, ConnectionState::Ready)
                        || self.selected_thread.as_deref() != Some(thread_id.as_str())
                        || target.as_ref().is_none_or(|target| {
                            target.thread_id != thread_id
                                || target.job_id != job_id
                                || target.source_digest != source_digest
                        })
                        || !accepts_compaction_abort(
                            generation,
                            self.generation,
                            request_id,
                            self.compaction_request_id,
                            &job_id,
                            target.as_ref().map(|target| target.job_id.as_str()),
                            &thread_id,
                            self.selected_thread.as_deref(),
                        )
                    {
                        continue;
                    }
                    self.compaction_abort_busy = false;
                    match result {
                        Ok(aborted) => {
                            self.compaction_abort_target = None;
                            self.compaction_abort_uncertain = false;
                            self.compaction_abort_message = None;
                            self.compaction_job_request_id =
                                self.compaction_job_request_id.wrapping_add(1);
                            self.compaction_job_id = aborted.job.job_id.clone();
                            self.compaction_job_state = CompactionJobState::Loaded(aborted.job);
                            self.instructions_refresh_pending = true;
                        }
                        Err(error) => {
                            let text = compaction_abort_error_text(&error);
                            if compaction_abort_should_refresh(&Err(error)) {
                                self.compaction_abort_uncertain = false;
                                self.compaction_abort_message = Some(text.to_owned());
                                self.compaction_job_request_id =
                                    self.compaction_job_request_id.wrapping_add(1);
                                self.compaction_job_id = job_id.clone();
                                self.compaction_job_state = CompactionJobState::Loading;
                                if self
                                    .commands
                                    .try_send(WorkerCommand::ReadCompactionJob {
                                        generation: self.generation,
                                        thread_id: thread_id.clone(),
                                        job_id: job_id.clone(),
                                        request_id: self.compaction_job_request_id,
                                    })
                                    .is_err()
                                {
                                    self.compaction_job_state = CompactionJobState::Failed(
                                        compaction_job::COMPACTION_JOB_FAILED.to_owned(),
                                    );
                                }
                            } else {
                                self.compaction_abort_uncertain = true;
                                self.compaction_abort_message = Some(text.to_owned());
                            }
                        }
                    }
                }
                UiEvent::CompactionJobRead {
                    generation,
                    thread_id,
                    job_id,
                    request_id,
                    result,
                } => {
                    if !accepts_compaction_job(
                        generation,
                        self.generation,
                        request_id,
                        self.compaction_job_request_id,
                        Some(&thread_id),
                        self.selected_thread.as_deref(),
                    ) || self.compaction_job_id != job_id
                    {
                        continue;
                    }
                    self.compaction_job_state = match result {
                        Ok(job) if job.thread_id == thread_id && job.job_id == job_id => {
                            CompactionJobState::Loaded(job)
                        }
                        Ok(_) => CompactionJobState::Failed(
                            compaction_job::COMPACTION_JOB_INVALID.to_owned(),
                        ),
                        Err(message) => CompactionJobState::Failed(message),
                    };
                }
                UiEvent::TaskCheckRead {
                    generation,
                    thread_id,
                    kind,
                    id,
                    request_id,
                    result,
                } => {
                    if !accepts_task_check(
                        generation,
                        self.generation,
                        request_id,
                        self.task_check_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) || self.task_check_kind != kind
                        || self.task_check_id != id
                    {
                        continue;
                    }
                    self.task_check_state = match result {
                        Ok(task) => TaskCheckState::Loaded(task),
                        Err(message) => TaskCheckState::Failed(message),
                    };
                }
                UiEvent::RecoveryRead {
                    generation,
                    request_id,
                    result,
                } => {
                    if !accepts_recovery_read(
                        generation,
                        self.generation,
                        request_id,
                        self.recovery_request_id,
                    ) {
                        continue;
                    }
                    self.recovery_state = match result {
                        Ok(view) => RecoveryState::Loaded(view),
                        Err(message) => RecoveryState::Failed(message),
                    };
                }
                UiEvent::RuntimeResourcesRead {
                    generation,
                    request_id,
                    result,
                } => {
                    if !accepts_runtime_resources_read(
                        generation,
                        self.generation,
                        request_id,
                        self.resources_request_id,
                    ) {
                        continue;
                    }
                    self.resources_state = match result {
                        Ok(view) => RuntimeResourcesState::Loaded(view),
                        Err(message) => RuntimeResourcesState::Failed(message),
                    };
                }
                UiEvent::ConnectionReportRead {
                    generation,
                    request_id,
                    result,
                } => {
                    if !accepts_connection_read(
                        generation,
                        self.generation,
                        request_id,
                        self.connection_request_id,
                    ) {
                        continue;
                    }
                    self.connection_state = match result {
                        Ok(report) => ConnectionReportState::Loaded(report),
                        Err(message) => ConnectionReportState::Failed(message),
                    };
                }
                UiEvent::LeafStateRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_leaf_read(
                        generation,
                        self.generation,
                        request_id,
                        self.leaf_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.leaf_state = match result {
                        Ok(view) => LeafStateState::Loaded(view),
                        Err(message) => LeafStateState::Failed(message),
                    };
                }
                UiEvent::BranchEndpointsRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_branches_read(
                        generation,
                        self.generation,
                        request_id,
                        self.branch_endpoints_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.branch_endpoints_state = match result {
                        Ok(view) => BranchEndpointsState::Loaded(view),
                        Err(message) => BranchEndpointsState::Failed(message),
                    };
                }
                UiEvent::RequestSnapshotsRead {
                    generation,
                    request_id,
                    result,
                } => {
                    if !accepts_snapshot_read(
                        generation,
                        self.generation,
                        request_id,
                        self.snapshots_request_id,
                    ) {
                        continue;
                    }
                    self.snapshots_state = match result {
                        Ok(view) => RequestSnapshotsState::Loaded(view),
                        Err(message) => RequestSnapshotsState::Failed(message),
                    };
                }
                UiEvent::TurnRead {
                    generation,
                    thread_id,
                    turn_id,
                    request_id,
                    result,
                } => {
                    if !accepts_turn_read(
                        generation,
                        self.generation,
                        request_id,
                        self.turn_read_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &turn_id,
                        &self.turn_read_id,
                    ) {
                        continue;
                    }
                    self.turn_read_state = match result {
                        Ok(view) => TurnReadState::Loaded(view),
                        Err(message) => TurnReadState::Failed(message),
                    };
                }
                UiEvent::ContinuationPrecheck {
                    generation,
                    thread_id,
                    source_turn_id,
                    request_id,
                    result,
                } => {
                    if !accepts_continuation_read(
                        generation,
                        self.generation,
                        request_id,
                        self.continuation_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &source_turn_id,
                        &self.continuation_source_turn_id,
                    ) {
                        continue;
                    }
                    self.continuation_state = match result {
                        Ok(view) => ContinuationPrecheckState::Loaded(view),
                        Err(message) => ContinuationPrecheckState::Failed(message),
                    };
                }
                UiEvent::UsageRead {
                    generation,
                    thread_id,
                    view,
                    request_id,
                    result,
                } => {
                    if !accepts_usage_read(
                        generation,
                        self.generation,
                        request_id,
                        self.usage_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        view,
                        self.usage_view,
                    ) {
                        continue;
                    }
                    let previous = std::mem::replace(&mut self.usage_state, UsageState::Idle);
                    self.usage_state = match result {
                        Ok(snapshot) => UsageState::Loaded {
                            snapshot,
                            refreshing: false,
                            error: None,
                        },
                        Err(message) => match previous {
                            UsageState::Loaded { snapshot, .. } => UsageState::Loaded {
                                snapshot,
                                refreshing: false,
                                error: Some(message),
                            },
                            _ => UsageState::Failed(message),
                        },
                    };
                }
                UiEvent::ReasoningRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_reasoning(
                        generation,
                        self.generation,
                        request_id,
                        self.reasoning_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.reasoning_state = match result {
                        Ok(settings) => ReasoningState::Loaded {
                            settings,
                            busy: false,
                            error: None,
                            uncertain: false,
                        },
                        Err(message) => ReasoningState::Failed(message),
                    };
                }
                UiEvent::ReasoningSet {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_reasoning(
                        generation,
                        self.generation,
                        request_id,
                        self.reasoning_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    let confirmed = result.is_ok();
                    let explicit_rejection = matches!(
                        &result,
                        Err(error) if matches!(error.code, Some(-32602 | -32003 | -32004 | -32012))
                    );
                    let error = match &result {
                        Ok(_) => None,
                        Err(error) => Some(reasoning_error_text(error).to_owned()),
                    };
                    if let ReasoningState::Loaded {
                        busy,
                        error: state_error,
                        uncertain,
                        ..
                    } = &mut self.reasoning_state
                    {
                        *busy = false;
                        *state_error = error;
                        if !confirmed && !explicit_rejection {
                            *uncertain = true;
                        }
                    }
                    if confirmed || explicit_rejection {
                        self.reasoning_request_id = self.reasoning_request_id.wrapping_add(1);
                        self.reasoning_state = ReasoningState::Loading;
                        let _ = self.commands.try_send(WorkerCommand::ReadReasoning {
                            generation: self.generation,
                            thread_id,
                            request_id: self.reasoning_request_id,
                        });
                    }
                }
                UiEvent::ModelListRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_model_catalog(
                        generation,
                        self.generation,
                        request_id,
                        self.model_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.model_state = match result {
                        Ok(catalog) => ModelState::Loaded {
                            models: catalog.models,
                            current: self.model_current.clone(),
                            busy: false,
                            pending: None,
                            error: None,
                            uncertain: false,
                        },
                        Err(error) => {
                            ModelState::Failed(model_list_error_text(error.code).to_owned())
                        }
                    };
                }
                UiEvent::ThreadModelSet {
                    generation,
                    thread_id,
                    provider,
                    model,
                    request_id,
                    result,
                } => {
                    let expected = match &self.model_state {
                        ModelState::Loaded {
                            busy: true,
                            pending: Some((expected_provider, expected_model)),
                            ..
                        } => Some((expected_provider.clone(), expected_model.clone())),
                        _ => None,
                    };
                    let Some((expected_provider, expected_model)) = expected else {
                        continue;
                    };
                    if !accepts_model_set(
                        generation,
                        self.generation,
                        request_id,
                        self.model_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &provider,
                        &model,
                        &expected_provider,
                        &expected_model,
                    ) {
                        continue;
                    }
                    let confirmed = result.is_ok();
                    let definite_failure =
                        matches!(&result, Err(error) if model_result_definite(error));
                    let refresh = model_should_refresh(&result);
                    let error = match &result {
                        Ok(_) => None,
                        Err(error) => Some(model_error_text(error).to_owned()),
                    };
                    if let Ok(receipt) = &result {
                        self.model_current =
                            Some((receipt.provider.clone(), receipt.model.clone()));
                        if let DetailState::Loaded { detail, .. } = &mut self.detail {
                            if detail.id == receipt.thread_id {
                                detail.provider = Some(receipt.provider.clone());
                                detail.model = Some(receipt.model.clone());
                            }
                        }
                    }
                    let updated_current = self.model_current.clone();
                    if let ModelState::Loaded {
                        current,
                        busy,
                        pending,
                        error: state_error,
                        uncertain,
                        ..
                    } = &mut self.model_state
                    {
                        *busy = false;
                        *pending = None;
                        *state_error = error;
                        if let Some(updated) = &updated_current {
                            *current = Some(updated.clone());
                        }
                        if !confirmed && !definite_failure {
                            *uncertain = true;
                        }
                    }
                    if confirmed {
                        self.reasoning_request_id = self.reasoning_request_id.wrapping_add(1);
                        self.reasoning_state = ReasoningState::Loading;
                        let _ = self.commands.try_send(WorkerCommand::ReadReasoning {
                            generation: self.generation,
                            thread_id: thread_id.clone(),
                            request_id: self.reasoning_request_id,
                        });
                    }
                    if refresh {
                        self.model_request_id = self.model_request_id.wrapping_add(1);
                        let request_id = self.model_request_id;
                        if let ModelState::Loaded {
                            busy,
                            pending,
                            error,
                            uncertain,
                            current,
                            ..
                        } = &mut self.model_state
                        {
                            *current = self.model_current.clone();
                            if confirmed || definite_failure {
                                *busy = false;
                                *pending = None;
                                if *uncertain {
                                    *error = None;
                                }
                            }
                        }
                        if self
                            .commands
                            .try_send(WorkerCommand::ReadModelList {
                                generation: self.generation,
                                thread_id,
                                request_id,
                            })
                            .is_err()
                        {
                            self.model_state = ModelState::Failed(MODEL_READ_FAILED.to_owned());
                        }
                    }
                }
                UiEvent::ThreadModelUpdated {
                    generation,
                    thread_id,
                    provider,
                    model,
                } => {
                    if generation != self.generation
                        || !matches!(self.state, ConnectionState::Ready)
                    {
                        continue;
                    }
                    if self.selected_thread.as_deref() == Some(thread_id.as_str()) {
                        self.model_current = Some((provider, model));
                        if let ModelState::Loaded {
                            current,
                            busy: false,
                            ..
                        } = &mut self.model_state
                        {
                            *current = self.model_current.clone();
                        }
                    }
                }
                UiEvent::ContextEditRead {
                    generation,
                    thread_id,
                    item_id,
                    request_id,
                    result,
                } => {
                    let current_item = self.context_edit_item.as_deref();
                    if !accepts_context_edit(
                        generation,
                        self.generation,
                        request_id,
                        self.context_edit_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &item_id,
                        current_item,
                    ) {
                        continue;
                    }
                    self.context_edit_input.clear();
                    self.context_edit_state = match result {
                        Ok(view) => ContextEditState::Loaded {
                            view,
                            busy: false,
                            uncertain: false,
                            error: None,
                            notice: None,
                        },
                        Err(message) => ContextEditState::Failed(message),
                    };
                }
                UiEvent::ContextEdited {
                    generation,
                    thread_id,
                    item_id,
                    request_id,
                    result,
                } => {
                    if !accepts_context_edit(
                        generation,
                        self.generation,
                        request_id,
                        self.context_edit_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &item_id,
                        self.context_edit_item.as_deref(),
                    ) {
                        continue;
                    }
                    let outcome = match result {
                        Ok(view) => Some(view),
                        Err(error) => {
                            if matches!(error.code, Some(-32602 | -32004)) {
                                self.context_edit_state = ContextEditState::Failed(
                                    context_edit_error_text(&error).to_owned(),
                                );
                                // 明确拒绝后自动重新读取当前真值；未知结果不刷新、不重试。
                                None
                            } else {
                                if let ContextEditState::Loaded { view, .. } =
                                    &mut self.context_edit_state
                                {
                                    let mut previous = view.clone();
                                    previous.source_digest.clear();
                                    self.context_edit_state = ContextEditState::Loaded {
                                        view: previous,
                                        busy: false,
                                        uncertain: true,
                                        error: Some(context_edit_error_text(&error).to_owned()),
                                        notice: None,
                                    };
                                }
                                continue;
                            }
                        }
                    };
                    if let Some(view) = outcome {
                        self.context_edit_input.clear();
                        self.context_edit_state = ContextEditState::Loaded {
                            view,
                            busy: false,
                            uncertain: false,
                            error: None,
                            notice: Some("已保存，当前上下文已更新。".to_owned()),
                        };
                        self.instructions_refresh_pending = true;
                    } else if let Some(item) = self.context_edit_item.clone() {
                        self.context_edit_request_id = self.context_edit_request_id.wrapping_add(1);
                        self.context_edit_state = ContextEditState::Loading;
                        let _ = self.commands.try_send(WorkerCommand::ReadContextEdit {
                            generation: self.generation,
                            thread_id,
                            item_id: item,
                            request_id: self.context_edit_request_id,
                        });
                    }
                }
                UiEvent::ToolResultRead {
                    generation,
                    thread_id,
                    item_id,
                    sha256,
                    cursor,
                    request_id,
                    result,
                } => {
                    let target = self.tool_result_target.as_ref();
                    if !accepts_tool_result(
                        generation,
                        self.generation,
                        request_id,
                        self.tool_result_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &item_id,
                        target.map(|target| target.item_id.as_str()),
                        &sha256,
                        target.map(|target| target.reference.sha256.as_str()),
                        cursor.as_deref(),
                        self.tool_result_pending_cursor
                            .as_ref()
                            .map(|pending| pending.as_deref()),
                    ) {
                        continue;
                    }
                    let whole = self.tool_result_pending_whole;
                    self.tool_result_pending_cursor = None;
                    self.tool_result_pending_whole = false;
                    match result {
                        Ok(chunk) => {
                            if whole {
                                let reference = match &self.tool_result_state {
                                    ToolResultState::Loaded { reference, .. } => reference.clone(),
                                    _ => continue,
                                };
                                let accepted = match &self.tool_result_state {
                                    ToolResultState::Loaded {
                                        whole,
                                        whole_chunks,
                                        ..
                                    } => {
                                        let expected = whole
                                            .as_ref()
                                            .map(|text| text.chars().count() as u64)
                                            .unwrap_or(0);
                                        whole_result_accepts(
                                            &reference,
                                            expected,
                                            &chunk,
                                            *whole_chunks,
                                        )
                                    }
                                    _ => continue,
                                };
                                let mut next_request: Option<Option<String>> = None;
                                let mut failure: Option<&'static str> = None;
                                let mut finished = false;
                                if let ToolResultState::Loaded {
                                    whole,
                                    whole_busy,
                                    whole_copied,
                                    whole_chunks,
                                    ..
                                } = &mut self.tool_result_state
                                {
                                    match accepted {
                                        Ok(()) => {
                                            whole
                                                .get_or_insert_with(String::new)
                                                .push_str(&chunk.text);
                                            *whole_chunks += 1;
                                            if let Some(next) = chunk.next_cursor.clone() {
                                                next_request = Some(Some(next));
                                            } else {
                                                *whole_busy = false;
                                                *whole_copied = false;
                                                finished = true;
                                            }
                                        }
                                        Err(message) => {
                                            *whole_busy = false;
                                            *whole = None;
                                            *whole_chunks = 0;
                                            failure = Some(message);
                                        }
                                    }
                                }
                                if let Some(message) = failure {
                                    if let ToolResultState::Loaded { error, .. } =
                                        &mut self.tool_result_state
                                    {
                                        *error = Some(message.to_owned());
                                    }
                                } else if let Some(next_cursor) = next_request {
                                    let target = target.cloned();
                                    if let Some(target) = target {
                                        self.request_tool_result(&target, next_cursor, true);
                                    }
                                } else if finished {
                                    if let ToolResultState::Loaded { error, .. } =
                                        &mut self.tool_result_state
                                    {
                                        *error = None;
                                    }
                                }
                            } else if let ToolResultState::Loaded {
                                chunk: previous,
                                cursor: previous_cursor,
                                history,
                                busy,
                                error,
                                notice,
                                whole,
                                whole_chunks,
                                ..
                            } = &mut self.tool_result_state
                            {
                                *busy = false;
                                *error = None;
                                *notice = None;
                                if cursor.is_none() {
                                    history.clear();
                                    *whole = None;
                                    *whole_chunks = 0;
                                } else {
                                    history.push(previous_cursor.clone());
                                }
                                *previous = chunk;
                                *previous_cursor = cursor;
                            }
                        }
                        Err(error) => {
                            let message = tool_result_chunk_error_text(&error);
                            let hides = tool_result_error_hides_chunk(message);
                            let reference = match &self.tool_result_state {
                                ToolResultState::Loaded { reference, .. }
                                | ToolResultState::Failed { reference, .. } => {
                                    Some(reference.clone())
                                }
                                _ => None,
                            };
                            if let ToolResultState::Loaded {
                                busy,
                                whole_busy,
                                error,
                                whole,
                                whole_chunks,
                                ..
                            } = &mut self.tool_result_state
                            {
                                *busy = false;
                                *whole_busy = false;
                                *error = Some(message.to_owned());
                                if hides || whole.is_some() {
                                    *whole = None;
                                    *whole_chunks = 0;
                                }
                            }
                            if hides {
                                if let Some(reference) = reference {
                                    self.tool_result_state = ToolResultState::Failed {
                                        reference,
                                        error: message.to_owned(),
                                        uncertain: true,
                                    };
                                }
                            }
                        }
                    }
                }
                UiEvent::ItemContentRead {
                    generation,
                    thread_id,
                    item_id,
                    part,
                    sha256,
                    cursor,
                    request_id,
                    result,
                } => {
                    let target = self.item_content_target.as_ref();
                    if !accepts_item_content(
                        generation,
                        self.generation,
                        request_id,
                        self.item_content_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                        &item_id,
                        target.map(|target| target.item_id.as_str()),
                        &part,
                        target.map(|target| target.part.as_str()),
                        &sha256,
                        target.map(|target| target.reference.sha256.as_str()),
                        cursor.as_deref(),
                        self.item_content_pending_cursor
                            .as_ref()
                            .map(|pending| pending.as_deref()),
                    ) {
                        continue;
                    }
                    let whole = self.item_content_pending_whole;
                    self.item_content_pending_cursor = None;
                    self.item_content_pending_whole = false;
                    match result {
                        Ok(chunk) => {
                            if whole {
                                let reference = match &self.item_content_state {
                                    ItemContentState::Loaded { reference, .. } => reference.clone(),
                                    _ => continue,
                                };
                                let accepted = match &self.item_content_state {
                                    ItemContentState::Loaded {
                                        whole,
                                        whole_bytes,
                                        whole_chunks,
                                        ..
                                    } => {
                                        let expected_offset = whole
                                            .as_ref()
                                            .map(|text| text.chars().count() as u64)
                                            .unwrap_or(0);
                                        whole_content_accepts(
                                            &reference,
                                            expected_offset,
                                            *whole_bytes,
                                            &chunk,
                                            *whole_chunks,
                                        )
                                    }
                                    _ => continue,
                                };
                                let mut next_request: Option<Option<String>> = None;
                                let mut failure: Option<&'static str> = None;
                                let mut finished = false;
                                let mut completion_error: Option<&'static str> = None;
                                if let ItemContentState::Loaded {
                                    whole,
                                    whole_characters,
                                    whole_bytes,
                                    whole_busy,
                                    whole_copied,
                                    whole_chunks,
                                    ..
                                } = &mut self.item_content_state
                                {
                                    match accepted {
                                        Ok(()) => {
                                            whole
                                                .get_or_insert_with(String::new)
                                                .push_str(&chunk.text);
                                            *whole_characters += chunk.text.chars().count() as u64;
                                            *whole_bytes += chunk.text.len() as u64;
                                            *whole_chunks += 1;
                                            if let Some(next) = chunk.next_cursor.clone() {
                                                next_request = Some(Some(next));
                                            } else {
                                                *whole_busy = false;
                                                *whole_copied = false;
                                                finished = true;
                                                if let Err(message) = whole_content_complete(
                                                    &reference,
                                                    *whole_characters,
                                                    *whole_bytes,
                                                ) {
                                                    completion_error = Some(message);
                                                }
                                            }
                                        }
                                        Err(message) => {
                                            *whole_busy = false;
                                            *whole = None;
                                            *whole_characters = 0;
                                            *whole_bytes = 0;
                                            *whole_chunks = 0;
                                            failure = Some(message);
                                        }
                                    }
                                }
                                if let Some(message) = completion_error {
                                    if let ItemContentState::Loaded {
                                        error,
                                        whole,
                                        whole_characters,
                                        whole_bytes,
                                        whole_chunks,
                                        ..
                                    } = &mut self.item_content_state
                                    {
                                        *error = Some(message.to_owned());
                                        *whole = None;
                                        *whole_characters = 0;
                                        *whole_bytes = 0;
                                        *whole_chunks = 0;
                                    }
                                } else if let Some(message) = failure {
                                    if let ItemContentState::Loaded { error, .. } =
                                        &mut self.item_content_state
                                    {
                                        *error = Some(message.to_owned());
                                    }
                                } else if let Some(next_cursor) = next_request {
                                    if let Some(target) = target.cloned() {
                                        self.request_item_content(&target, next_cursor, true);
                                    }
                                } else if finished {
                                    if let ItemContentState::Loaded { error, .. } =
                                        &mut self.item_content_state
                                    {
                                        *error = None;
                                    }
                                }
                            } else if let ItemContentState::Loading = &self.item_content_state {
                                if let Some(target) = target.cloned() {
                                    let reference = target.reference.clone();
                                    self.item_content_state = ItemContentState::Loaded {
                                        reference,
                                        chunk,
                                        cursor,
                                        history: Vec::new(),
                                        busy: false,
                                        error: None,
                                        notice: None,
                                        whole: None,
                                        whole_characters: 0,
                                        whole_bytes: 0,
                                        whole_busy: false,
                                        whole_copied: false,
                                        whole_chunks: 0,
                                    };
                                }
                            } else if let ItemContentState::Loaded {
                                chunk: previous,
                                cursor: previous_cursor,
                                history,
                                busy,
                                error,
                                notice,
                                whole,
                                whole_characters,
                                whole_bytes,
                                whole_chunks,
                                ..
                            } = &mut self.item_content_state
                            {
                                *busy = false;
                                *error = None;
                                *notice = None;
                                if cursor.is_none() {
                                    history.clear();
                                    *whole = None;
                                    *whole_characters = 0;
                                    *whole_bytes = 0;
                                    *whole_chunks = 0;
                                } else {
                                    history.push(previous_cursor.clone());
                                }
                                *previous = chunk;
                                *previous_cursor = cursor;
                            }
                        }
                        Err(error) => {
                            let message = item_content_chunk_error_text(&error);
                            let hides = item_content_error_hides_chunk(message);
                            let reference = match &self.item_content_state {
                                ItemContentState::Loaded { reference, .. }
                                | ItemContentState::Failed { reference, .. } => {
                                    Some(reference.clone())
                                }
                                _ => None,
                            };
                            if let ItemContentState::Loaded {
                                busy,
                                whole_busy,
                                error,
                                whole,
                                whole_characters,
                                whole_bytes,
                                whole_chunks,
                                ..
                            } = &mut self.item_content_state
                            {
                                *busy = false;
                                *whole_busy = false;
                                *error = Some(message.to_owned());
                                if hides || whole.is_some() {
                                    *whole = None;
                                    *whole_characters = 0;
                                    *whole_bytes = 0;
                                    *whole_chunks = 0;
                                }
                            }
                            if hides {
                                let reference = reference
                                    .or_else(|| target.map(|target| target.reference.clone()));
                                if let Some(reference) = reference {
                                    self.item_content_state = ItemContentState::Failed {
                                        reference,
                                        error: message.to_owned(),
                                        uncertain: true,
                                    };
                                }
                            } else if matches!(self.item_content_state, ItemContentState::Loading) {
                                if let Some(target) = target {
                                    self.item_content_state = ItemContentState::Failed {
                                        reference: target.reference.clone(),
                                        error: message.to_owned(),
                                        uncertain: false,
                                    };
                                }
                            }
                        }
                    }
                }
                UiEvent::CompactPlanRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_compact_plan(
                        generation,
                        self.generation,
                        request_id,
                        self.compact_plan_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    self.compact_plan_state = match result {
                        Ok(plan) => CompactPlanState::Loaded(plan),
                        Err(error) => {
                            CompactPlanState::Failed(compact_plan_error_text(&error).to_owned())
                        }
                    };
                }
                UiEvent::ContextRead {
                    generation,
                    thread_id,
                    request_id,
                    result,
                } => {
                    if !accepts_context_read(
                        generation,
                        self.generation,
                        request_id,
                        self.context_request_id,
                        &thread_id,
                        self.selected_thread.as_deref(),
                    ) {
                        continue;
                    }
                    let previous = std::mem::replace(&mut self.context_state, ContextState::Idle);
                    self.context_state = match result {
                        Ok(snapshot) => ContextState::Loaded {
                            snapshot,
                            refreshing: false,
                            error: None,
                        },
                        Err(message) => match previous {
                            ContextState::Loaded { snapshot, .. } => ContextState::Loaded {
                                snapshot,
                                refreshing: false,
                                error: Some(message),
                            },
                            _ => ContextState::Failed(message),
                        },
                    };
                }
            }
        }
        if self
            .turn_states
            .values()
            .any(|state| state.status == TurnStatus::Running)
        {
            app.waker().wake();
        }
        if let Some(input) = self.composer.pending_send.take() {
            if let Some(thread_id) = self.selected_thread.clone() {
                let running = self
                    .turn_states
                    .get(&thread_id)
                    .is_some_and(|state| state.status == TurnStatus::Running);
                let skills_ok =
                    skill_ids_valid(&self.composer.skill_ids, self.skills.catalog_skills());
                if !input.trim().is_empty() && !self.composer.sending && !skills_ok {
                    self.composer.pending_send = Some(input);
                    self.composer.error = Some(
                        "所选技能尚未确认可用，请刷新技能目录或清除不可用技能后再发送。".into(),
                    );
                } else if !input.trim().is_empty() && !self.composer.sending {
                    let submitted_skills = self.composer.skill_ids.clone();
                    self.composer.pending_skill_ids = Some(submitted_skills.clone());
                    let submitted_compaction = self.composer.auto_compaction.take();
                    self.composer.pending_auto_compaction = submitted_compaction;
                    let auto_compaction = submitted_compaction.map(|(policy, _)| policy);
                    self.queue_add_request_id = self.queue_add_request_id.wrapping_add(1);
                    let request_id = self.queue_add_request_id;
                    self.composer.sending = true;
                    self.composer.error = None;
                    let client_user_message_id = self
                        .composer
                        .client_user_message_id
                        .get_or_insert_with(next_client_user_message_id)
                        .clone();
                    let command = if running {
                        WorkerCommand::AddQueue {
                            thread_id: thread_id.clone(),
                            input: input.clone(),
                            client_user_message_id,
                            skill_ids: submitted_skills.clone(),
                            auto_compaction,
                            request_id,
                        }
                    } else {
                        self.request_id = self.request_id.wrapping_add(1);
                        WorkerCommand::StartTurn {
                            thread_id: thread_id.clone(),
                            input: input.clone(),
                            client_user_message_id,
                            skill_ids: submitted_skills.clone(),
                            auto_compaction,
                            request_id: self.request_id,
                        }
                    };
                    if self.commands.try_send(command).is_err() {
                        self.composer.sending = false;
                        self.composer.pending_skill_ids = None;
                        if let Some((policy, stamp)) = self.composer.pending_auto_compaction.take()
                        {
                            self.composer.auto_compaction.restore(policy, stamp);
                        }
                        self.composer.pending_send = Some(input);
                        self.composer.error =
                            Some("发送失败：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
        }
        if self.composer.pending_interrupt {
            self.composer.pending_interrupt = false;
            if let Some(thread_id) = self.selected_thread.clone() {
                let running = self
                    .turn_states
                    .get(&thread_id)
                    .is_some_and(|state| state.status == TurnStatus::Running);
                if running && !self.composer.interrupting {
                    self.request_id = self.request_id.wrapping_add(1);
                    let request_id = self.request_id;
                    self.composer.interrupting = true;
                    self.composer.error = None;
                    let turn_id = self
                        .composer
                        .turn_id
                        .as_ref()
                        .filter(|value| !value.is_empty())
                        .cloned();
                    let command = WorkerCommand::InterruptTurn {
                        thread_id: thread_id.clone(),
                        turn_id,
                        request_id,
                    };
                    if self.commands.try_send(command).is_err() {
                        self.composer.interrupting = false;
                        self.composer.error =
                            Some("停止失败：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
        }
    }

    fn ui(&mut self, ui: &mut Ui<'_>) {
        if let Some(notifications) = &self.notifications {
            for approval_id in notifications.clicked() {
                if let Some(thread_id) =
                    self.notice_book.thread_for(&approval_id).map(str::to_owned)
                {
                    if self.lists.contains_thread(&thread_id) {
                        self.pending_notice_thread = Some(thread_id);
                    }
                }
            }
        }
        let mut selected = self.pending_notice_thread.take();
        if selected.is_some() {
            ui.focus_window();
        }
        let mut load_more_detail = None;
        let mut load_more_threads = None;
        let mut switch_filter = None;
        let mut refresh_threads = false;
        let mut create_thread = false;
        let mut archive_action: Option<String> = None;
        let mut rename_save: Option<String> = None;
        let mut pending_rename: Option<String> = None;
        let mut reconnect = false;
        let mut retry_queue = false;
        let mut refresh_queue = false;
        let mut start_queue_remove: Option<QueueRemoveTarget> = None;
        let mut start_queue_get: Option<QueueGetTarget> = None;
        let mut start_queue_update: Option<QueueUpdateTarget> = None;
        let mut start_queue_steer: Option<QueueSteerTarget> = None;
        let mut start_queue_retry: Option<QueueRetryTarget> = None;
        let mut refresh_approvals = false;
        let mut reasoning_request = false;
        let mut model_request = false;
        let mut respond_approval: Option<(String, bool)> = None;
        let mut refresh_capabilities = false;
        let mut refresh_context = false;
        let mut compact_plan_request = false;
        let mut compaction_start_open = false;
        let mut compaction_abort_open = false;
        let mut context_edit_open = false;
        let mut open_tool_result: Option<ToolResultTarget> = None;
        let mut open_item_content: Option<ItemContentTarget> = None;
        let mut refresh_usage = false;
        let mut refresh_export = false;
        let mut task_check_submit = false;
        let mut refresh_recovery = false;
        let mut open_recovery_thread: Option<String> = None;
        let mut refresh_resources = false;
        let mut refresh_connection = false;
        let mut refresh_leaf = false;
        let mut refresh_branch_endpoints = false;
        let mut refresh_snapshots = false;
        let mut turn_read_submit = false;
        let mut continuation_submit = false;
        let mut compaction_job_submit = false;
        let mut refresh_instructions = false;
        let mut instructions_open = self.instructions_open;
        let mut branch_summary_open = self.branch_summary_entry.is_some();
        let mut branch_summary_reload = false;
        let mut branch_summary_request: Option<String> = None;
        let mut instructions_edit_open = self.instructions_edit_open;
        let mut instructions_edit_requested = false;
        let mut instructions_reload = false;
        let mut skills_action = skills::PanelAction::None;
        let mut open_search_thread: Option<String> = None;
        let wide = layout_mode(ui.available_width()) == LayoutMode::Wide;
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("reasoning")
        {
            ui.close_dialog("reasoning");
        }
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("model")
        {
            ui.close_dialog("model");
        }
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("auto-compaction")
        {
            ui.close_dialog("auto-compaction");
        }
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("tool-result")
        {
            ui.close_dialog("tool-result");
        }
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("item-content")
        {
            ui.close_dialog("item-content");
        }
        if self.queue_remove_target.is_none() && ui.is_dialog_open("queue-remove") {
            ui.close_dialog("queue-remove");
        }
        if self.queue_get_target.is_none() && ui.is_dialog_open("queue-get") {
            ui.close_dialog("queue-get");
        }
        if self.queue_update_target.is_none() && ui.is_dialog_open("queue-update") {
            ui.close_dialog("queue-update");
        }
        if self.queue_steer_target.is_none() && ui.is_dialog_open("queue-steer") {
            ui.close_dialog("queue-steer");
        }
        if self.queue_retry_target.is_none() && ui.is_dialog_open("queue-retry") {
            ui.close_dialog("queue-retry");
        }
        if !branch_summary_open && ui.is_dialog_open("branch-summary") {
            ui.close_dialog("branch-summary");
        }
        if !instructions_open && ui.is_dialog_open("instructions-read") {
            ui.close_dialog("instructions-read");
        }
        if (self.selected_thread.is_none() || !matches!(self.state, ConnectionState::Ready))
            && ui.is_dialog_open("instructions-edit")
        {
            ui.close_dialog("instructions-edit");
            instructions_edit_open = false;
        }
        ui.column().w_fill().h_fill().p(16).gap(10).children(|ui| {
            ui.heading("BOSS Harness");
            ui.text("CPUI 原生桌面工作台");
            ui.separator();
            match &self.state {
                ConnectionState::Starting => {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在连接 Python Harness…");
                    });
                }
                ConnectionState::Ready => {
                    let list = self.lists.active();
                    ui.text(format!("Harness 已连接 · {} 个会话", list.rows.len()));
                    if let Some(message) = &self.create_error {
                        ui.alert(message).title("新建会话");
                    }
                    if let Some(message) = &self.archive_error {
                        ui.alert(message).title("会话归档");
                    }
                    if let Some(notifications) = &self.notifications {
                        match notifications.permission() {
                            Permission::Undetermined => {
                                if ui
                                    .button("审批提醒我")
                                    .aria_label("请求系统通知权限")
                                    .clicked()
                                {
                                    notifications.request_permission();
                                }
                            }
                            Permission::Denied => {
                                ui.text("系统通知已关闭，审批提醒不可用");
                            }
                            Permission::Granted => {}
                            _ => {}
                        }
                    } else if !self.notice_book.is_empty() {
                        ui.text("系统通知不可用，请在审批面板查看");
                    }
                    ui.row().gap(6).children(|ui| {
                        if ui
                            .button("新建会话")
                            .aria_label("新建会话")
                            .loading(self.creating_thread)
                            .disabled(self.creating_thread || self.lists.show_archived)
                            .clicked()
                        {
                            create_thread = true;
                        }
                        if ui
                            .button("刷新会话")
                            .aria_label("刷新会话列表")
                            .loading(list.refreshing)
                            .clicked()
                        {
                            refresh_threads = true;
                        }
                        let normal = ui.button("会话");
                        let normal = if self.lists.show_archived {
                            normal
                        } else {
                            normal.primary()
                        };
                        if normal.aria_label("查看未归档会话").clicked() {
                            switch_filter = Some(false);
                        }
                        let archived = ui.button("已归档");
                        let archived = if self.lists.show_archived {
                            archived.primary()
                        } else {
                            archived
                        };
                        if archived.aria_label("查看已归档会话").clicked() {
                            switch_filter = Some(true);
                        }
                    });
                    let mut workbench_load_more_threads = None;
                    let skill_choices = self.skills.catalog_choices();
                    let skill_selection_valid =
                        skill_ids_valid(&self.composer.skill_ids, self.skills.catalog_skills());
                    let mut render_workbench = |ui: &mut Ui<'_>, selection: &mut Option<String>| {
                        let tabs = [
                            (WorkbenchView::History, "会话历史"),
                            (WorkbenchView::Queue, "待处理队列"),
                            (WorkbenchView::Capabilities, "运行能力"),
                            (WorkbenchView::Context, "上下文预算"),
                            (WorkbenchView::Usage, "用量"),
                            (WorkbenchView::Export, "导出预览"),
                            (WorkbenchView::TaskCheck, "任务核对"),
                            (WorkbenchView::CompactionJob, "摘要任务"),
                            (WorkbenchView::Skills, "技能目录"),
                            (WorkbenchView::Search, "会话搜索"),
                            (WorkbenchView::Recovery, "恢复清单"),
                            (WorkbenchView::RuntimeResources, "运行资源"),
                            (WorkbenchView::ConnectionReport, "连接报告"),
                            (WorkbenchView::LeafState, "分支位置"),
                            (WorkbenchView::BranchEndpoints, "分支端点"),
                            (WorkbenchView::RequestSnapshots, "请求快照"),
                            (WorkbenchView::TurnRead, "回合读取"),
                            (WorkbenchView::ContinuationPrecheck, "续接预检"),
                        ];
                        ui.tabs(&mut self.view, &tabs).line();
                        if !wide
                            && matches!(self.view, WorkbenchView::History | WorkbenchView::Queue)
                        {
                            ui.container(Style::column().w_fill().h(190))
                                .children(|ui| {
                                    render_thread_list(
                                        ui,
                                        list,
                                        self.selected_thread.as_deref(),
                                        &self.turn_states,
                                        selection,
                                        &mut workbench_load_more_threads,
                                        true,
                                    );
                                });
                        }
                        match self.view {
                            WorkbenchView::History => render_detail(
                                ui,
                                &self.detail,
                                self.selected_thread
                                    .as_ref()
                                    .and_then(|id| self.turn_states.get(id)),
                                &mut load_more_detail,
                                self.selected_thread
                                    .as_ref()
                                    .and_then(|id| self.stream_drafts.get(id)),
                                match self.detail {
                                    DetailState::Loaded { .. }
                                        if self.selected_thread.is_some() =>
                                    {
                                        Some(&self.approval_state)
                                    }
                                    _ => None,
                                },
                                &mut refresh_approvals,
                                now_unix_seconds(),
                                match self.detail {
                                    DetailState::Loaded { .. }
                                        if self.selected_thread.is_some() =>
                                    {
                                        Some((
                                            &mut self.approval_desk,
                                            &self.approval_desk_message,
                                            &self.approval_respond_in_flight,
                                        ))
                                    }
                                    _ => None,
                                },
                                &mut respond_approval,
                                match self.detail {
                                    DetailState::Loaded { .. }
                                        if self.selected_thread.is_some() =>
                                    {
                                        Some(&mut self.composer)
                                    }
                                    _ => None,
                                },
                                &mut reasoning_request,
                                &mut model_request,
                                &mut open_tool_result,
                                &mut open_item_content,
                                skill_choices.as_deref(),
                                skill_selection_valid,
                                match self.detail {
                                    DetailState::Loaded { .. }
                                        if self.selected_thread.is_some() =>
                                    {
                                        Some((&mut archive_action, self.lists.show_archived))
                                    }
                                    _ => None,
                                },
                                match self.detail {
                                    DetailState::Loaded { .. }
                                        if self.selected_thread.is_some() =>
                                    {
                                        Some((
                                            &mut pending_rename,
                                            &mut self.rename_editing,
                                            &mut self.rename_input,
                                            &mut self.rename_error,
                                        ))
                                    }
                                    _ => None,
                                },
                            ),
                            WorkbenchView::Queue => {
                                let panel_message = if self.queue_remove_target.is_none() {
                                    self.queue_remove_message.as_deref()
                                } else {
                                    None
                                };
                                let queue_get_target_id = self
                                    .queue_get_target
                                    .as_ref()
                                    .map(|target| target.id.as_str());
                                let steer_available =
                                    self.selected_thread.as_deref().is_some_and(|thread_id| {
                                        running_turn_id(&self.turn_states, thread_id).is_some()
                                    });
                                render_queue_panel(
                                    ui,
                                    &self.queue_state,
                                    self.queue_remove_busy,
                                    panel_message,
                                    &mut self.queue_focus_pending,
                                    self.queue_get_busy,
                                    queue_get_target_id,
                                    &mut self.queue_get_focus_pending,
                                    &mut retry_queue,
                                    &mut refresh_queue,
                                    &mut start_queue_remove,
                                    &mut start_queue_get,
                                    &mut start_queue_update,
                                    self.queue_update_busy,
                                    &mut start_queue_steer,
                                    self.queue_steer_busy,
                                    steer_available,
                                    &mut start_queue_retry,
                                    self.queue_retry_busy,
                                );
                            }
                            WorkbenchView::Capabilities => render_capabilities_panel(
                                ui,
                                &self.capability_state,
                                &mut refresh_capabilities,
                            ),
                            WorkbenchView::Context => render_context_panel(
                                ui,
                                self.selected_thread.as_deref(),
                                &self.context_state,
                                &mut refresh_context,
                                &mut instructions_open,
                                &mut refresh_instructions,
                                self.session_branch_summary_read,
                                &mut branch_summary_request,
                                &self.compact_plan_state,
                                &mut compact_plan_request,
                                &mut compaction_start_open,
                                &mut context_edit_open,
                            ),
                            WorkbenchView::Usage => render_usage_panel(
                                ui,
                                self.selected_thread.as_deref(),
                                self.usage_view,
                                &self.usage_state,
                                &mut self.usage_view,
                                &mut refresh_usage,
                            ),
                            WorkbenchView::Export => {
                                render_export_panel(
                                    ui,
                                    self.selected_thread.as_deref(),
                                    self.thread_export,
                                    &mut self.export_state,
                                    &mut self.export_view,
                                    &mut self.export_format,
                                    &mut self.export_include_tools,
                                    &mut self.export_confirmed_tools,
                                    &mut refresh_export,
                                );
                            }
                            WorkbenchView::CompactionJob => {
                                compaction_job_submit = render_compaction_job_panel(
                                    ui,
                                    self.selected_thread.as_deref(),
                                    &mut self.compaction_job_id,
                                    &self.compaction_job_state,
                                    &mut compaction_abort_open,
                                );
                            }
                            WorkbenchView::TaskCheck => {
                                task_check_submit = render_task_check_panel(
                                    ui,
                                    self.selected_thread.as_deref(),
                                    &mut self.task_check_kind,
                                    &mut self.task_check_id,
                                    &self.task_check_state,
                                );
                            }
                            WorkbenchView::Skills => skills_action = self.skills.render(ui),
                            WorkbenchView::Search => {
                                open_search_thread =
                                    render_search_panel(ui, &mut self.search, &|thread_id| {
                                        self.lists.contains_thread(thread_id)
                                    });
                            }
                            WorkbenchView::Recovery => {
                                render_recovery_panel(
                                    ui,
                                    &self.recovery_state,
                                    self.recovery_message.as_deref(),
                                    &mut refresh_recovery,
                                    &mut open_recovery_thread,
                                );
                            }
                            WorkbenchView::RuntimeResources => {
                                render_runtime_resources_panel(
                                    ui,
                                    &self.resources_state,
                                    &mut refresh_resources,
                                );
                            }
                            WorkbenchView::ConnectionReport => {
                                render_connection_panel(
                                    ui,
                                    &self.connection_state,
                                    &mut refresh_connection,
                                );
                            }
                            WorkbenchView::LeafState => render_leaf_state_panel(
                                ui,
                                self.selected_thread.as_deref(),
                                self.session_leaf,
                                &self.leaf_state,
                                &mut refresh_leaf,
                            ),
                            WorkbenchView::BranchEndpoints => render_branch_endpoints_panel(
                                ui,
                                self.selected_thread.as_deref(),
                                self.session_leaf
                                    && self.session_branch_tree
                                    && self.session_branch_views,
                                &self.branch_endpoints_state,
                                &mut refresh_branch_endpoints,
                            ),
                            WorkbenchView::RequestSnapshots => render_request_snapshots_panel(
                                ui,
                                &self.snapshots_state,
                                &mut refresh_snapshots,
                            ),
                            WorkbenchView::TurnRead => {
                                turn_read_submit = render_turn_read_panel(
                                    ui,
                                    self.selected_thread.as_deref(),
                                    &mut self.turn_read_id,
                                    &self.turn_read_state,
                                );
                            }
                            WorkbenchView::ContinuationPrecheck => {
                                continuation_submit = render_continuation_precheck_panel(
                                    ui,
                                    self.selected_thread.as_deref(),
                                    &mut self.continuation_source_turn_id,
                                    &self.continuation_state,
                                );
                            }
                        }
                    };
                    if wide {
                        ui.row().w_fill().h_fill().gap(12).children(|ui| {
                            ui.column().w(260).h_fill().gap(6).children(|ui| {
                                render_thread_list(
                                    ui,
                                    list,
                                    self.selected_thread.as_deref(),
                                    &self.turn_states,
                                    &mut selected,
                                    &mut load_more_threads,
                                    false,
                                );
                            });
                            ui.column()
                                .w_fill()
                                .h_fill()
                                .gap(8)
                                .children(|ui| render_workbench(ui, &mut selected));
                        });
                    } else {
                        ui.column()
                            .w_fill()
                            .h_fill()
                            .gap(8)
                            .children(|ui| render_workbench(ui, &mut selected));
                    }
                    if workbench_load_more_threads.is_some() {
                        load_more_threads = workbench_load_more_threads;
                    }
                }
                ConnectionState::Failed(message) => {
                    ui.alert(message).danger().title("Harness 连接失败");
                }
                ConnectionState::Stopped => {
                    ui.text("Harness 已停止");
                }
            }
            if !matches!(self.state, ConnectionState::Ready) {
                if ui
                    .button("重新连接")
                    .aria_label("重新连接 Harness")
                    .clicked()
                {
                    reconnect = true;
                }
            }
        });
        if let Some(target) = start_queue_remove.take() {
            self.queue_remove_message = None;
            self.queue_focus_pending = None;
            self.queue_remove_target = Some(target);
            ui.open_dialog("queue-remove");
        }
        if let Some(target) = start_queue_update.take()
            && let Some(thread_id) = self.selected_thread.clone()
        {
            self.queue_update_request_id = self.queue_update_request_id.wrapping_add(1);
            let request_id = self.queue_update_request_id;
            self.queue_update_target = Some(target.clone());
            self.queue_update_input.clear();
            self.queue_update_message = None;
            self.queue_update_busy = false;
            self.queue_update_uncertain = false;
            self.queue_update_loading = true;
            ui.open_dialog("queue-update");
            if self
                .commands
                .try_send(WorkerCommand::GetQueueForUpdate {
                    thread_id,
                    queue_id: target.id,
                    request_id,
                })
                .is_err()
            {
                self.queue_update_loading = false;
                self.queue_update_uncertain = true;
                self.queue_update_message =
                    Some("读取请求未发出：Harness 宿主已关闭，请重新连接".into());
            }
        }
        if let Some(target) = start_queue_retry.take()
            && let Some(thread_id) = self.selected_thread.clone()
        {
            self.queue_retry_request_id = self.queue_retry_request_id.wrapping_add(1);
            let request_id = self.queue_retry_request_id;
            self.queue_retry_target = Some(target.clone());
            self.queue_retry_source = None;
            self.queue_retry_client_id = None;
            self.queue_retry_message = None;
            self.queue_retry_busy = false;
            self.queue_retry_uncertain = false;
            self.queue_retry_loading = true;
            ui.open_dialog("queue-retry");
            if self
                .commands
                .try_send(WorkerCommand::GetQueueForRetry {
                    thread_id,
                    queue_id: target.id,
                    request_id,
                })
                .is_err()
            {
                self.queue_retry_loading = false;
                self.queue_retry_uncertain = true;
                self.queue_retry_message =
                    Some("读取请求未发出：Harness 宿主已关闭，请重新连接".into());
            }
        }
        if let Some(mut target) = start_queue_steer.take()
            && let Some(thread_id) = self.selected_thread.clone()
        {
            if let Some(expected_turn_id) = running_turn_id(&self.turn_states, &thread_id) {
                target.expected_turn_id = Some(expected_turn_id.to_owned());
                self.queue_steer_request_id = self.queue_steer_request_id.wrapping_add(1);
                let request_id = self.queue_steer_request_id;
                self.queue_steer_target = Some(target.clone());
                self.queue_steer_source = None;
                self.queue_steer_message = None;
                self.queue_steer_busy = false;
                self.queue_steer_uncertain = false;
                self.queue_steer_loading = true;
                ui.open_dialog("queue-steer");
                if self
                    .commands
                    .try_send(WorkerCommand::GetQueueForSteer {
                        thread_id,
                        queue_id: target.id,
                        request_id,
                    })
                    .is_err()
                {
                    self.queue_steer_loading = false;
                    self.queue_steer_uncertain = true;
                    self.queue_steer_message =
                        Some("读取请求未发出：Harness 宿主已关闭，请重新连接".into());
                }
            }
        }
        if let Some(target) = start_queue_get.take()
            && let Some(thread_id) = self.selected_thread.clone()
        {
            self.queue_get_request_id = self.queue_get_request_id.wrapping_add(1);
            let request_id = self.queue_get_request_id;
            self.queue_get_focus_pending = None;
            self.queue_get_detail = None;
            self.queue_get_error = None;
            self.queue_get_busy = true;
            self.queue_get_target = Some(target.clone());
            ui.open_dialog("queue-get");
            if self
                .commands
                .try_send(WorkerCommand::GetQueue {
                    thread_id,
                    queue_id: target.id,
                    request_id,
                })
                .is_err()
            {
                self.queue_get_busy = false;
                self.queue_get_error = Some(QUEUE_GET_UNCONFIRMED.to_owned());
            }
        }
        let dialog_action = if let Some(target) = self.queue_remove_target.clone() {
            let live_status = live_queue_status(&self.queue_state, &target.id);
            render_queue_remove_dialog(
                ui,
                &target,
                live_status,
                self.queue_remove_busy,
                self.queue_remove_message.as_deref(),
            )
        } else {
            None
        };
        match dialog_action {
            Some(false) => {
                self.queue_remove_target = None;
                if !self.queue_remove_busy {
                    self.queue_remove_message = None;
                }
            }
            Some(true) => {
                if !self.queue_remove_busy
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_remove_target.clone(),
                    )
                    && live_queue_status(&self.queue_state, &target.id)
                        .is_some_and(queue_item_removable)
                {
                    self.queue_remove_request_id = self.queue_remove_request_id.wrapping_add(1);
                    let request_id = self.queue_remove_request_id;
                    if let QueueState::Loaded { snapshot, .. } = &self.queue_state {
                        self.queue_remove_order = removable_queue_order(snapshot);
                    } else {
                        self.queue_remove_order.clear();
                    }
                    self.queue_remove_busy = true;
                    self.queue_remove_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::RemoveQueue {
                            thread_id,
                            queue_id: target.id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_remove_busy = false;
                        self.queue_remove_message =
                            Some("撤回请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            None => {}
        }
        let update_action = if let Some(target) = self.queue_update_target.as_ref() {
            render_queue_update_dialog(
                ui,
                target,
                &mut self.queue_update_input,
                self.queue_update_busy,
                self.queue_update_loading,
                self.queue_update_uncertain,
                self.queue_update_message.as_deref(),
                live_queue_status(&self.queue_state, &target.id),
            )
        } else {
            None
        };
        match update_action {
            Some(QueueUpdateAction::Cancel) => {
                if !self.queue_update_busy && !self.queue_update_loading {
                    self.reset_queue_update();
                }
            }
            Some(QueueUpdateAction::Reload) => {
                if !self.queue_update_busy
                    && !self.queue_update_loading
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_update_target.clone(),
                    )
                {
                    self.queue_update_request_id = self.queue_update_request_id.wrapping_add(1);
                    let request_id = self.queue_update_request_id;
                    self.queue_update_loading = true;
                    self.queue_update_uncertain = false;
                    self.queue_update_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::GetQueueForUpdate {
                            thread_id,
                            queue_id: target.id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_update_loading = false;
                        self.queue_update_uncertain = true;
                        self.queue_update_message =
                            Some("刷新请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            Some(QueueUpdateAction::Save) => {
                if !self.queue_update_busy
                    && !self.queue_update_loading
                    && !self.queue_update_uncertain
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_update_target.clone(),
                    )
                    && live_queue_status(&self.queue_state, &target.id) == Some(QueueStatus::Queued)
                    && !self.queue_update_input.trim().is_empty()
                    && self.queue_update_input.chars().count() <= MAX_QUEUE_INPUT_CHARS
                {
                    self.queue_update_request_id = self.queue_update_request_id.wrapping_add(1);
                    let request_id = self.queue_update_request_id;
                    self.queue_update_busy = true;
                    self.queue_update_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::UpdateQueue {
                            thread_id,
                            queue_id: target.id,
                            input: self.queue_update_input.clone(),
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_update_busy = false;
                        self.queue_update_message =
                            Some("编辑请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            None => {}
        }
        let steer_action = if let Some(target) = self.queue_steer_target.as_ref() {
            let running_turn = self
                .selected_thread
                .as_deref()
                .and_then(|thread_id| running_turn_id(&self.turn_states, thread_id));
            render_queue_steer_dialog(
                ui,
                target,
                self.queue_steer_source.as_ref(),
                running_turn,
                live_queue_followup(&self.queue_state, &target.id),
                self.queue_steer_busy,
                self.queue_steer_loading,
                self.queue_steer_uncertain,
                self.queue_steer_message.as_deref(),
            )
        } else {
            None
        };
        match steer_action {
            Some(QueueSteerAction::Cancel) => {
                if !self.queue_steer_busy && !self.queue_steer_loading {
                    self.reset_queue_steer();
                }
            }
            Some(QueueSteerAction::Reload) => {
                if !self.queue_steer_busy
                    && !self.queue_steer_loading
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_steer_target.clone(),
                    )
                {
                    self.queue_steer_request_id = self.queue_steer_request_id.wrapping_add(1);
                    let request_id = self.queue_steer_request_id;
                    self.queue_steer_source = None;
                    self.queue_steer_loading = true;
                    self.queue_steer_uncertain = false;
                    self.queue_steer_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::GetQueueForSteer {
                            thread_id,
                            queue_id: target.id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_steer_loading = false;
                        self.queue_steer_uncertain = true;
                        self.queue_steer_message =
                            Some("刷新请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            Some(QueueSteerAction::Send) => {
                if !self.queue_steer_busy
                    && !self.queue_steer_loading
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_steer_target.clone(),
                    )
                {
                    let running_turn = running_turn_id(&self.turn_states, &thread_id);
                    let live = live_queue_followup(&self.queue_state, &target.id);
                    let expected = target.expected_turn_id.as_deref();
                    if queue_steer_can_send(
                        self.queue_steer_source.as_ref(),
                        expected,
                        running_turn,
                        live,
                    ) && let (Some(expected_turn_id), Some(source)) = (
                        target.expected_turn_id.clone(),
                        self.queue_steer_source.as_ref(),
                    ) {
                        let input = source.input.clone();
                        self.queue_steer_request_id = self.queue_steer_request_id.wrapping_add(1);
                        let request_id = self.queue_steer_request_id;
                        self.queue_steer_busy = true;
                        self.queue_steer_message = None;
                        if self
                            .commands
                            .try_send(WorkerCommand::SteerQueue {
                                thread_id,
                                queue_id: target.id,
                                expected_turn_id,
                                input,
                                request_id,
                            })
                            .is_err()
                        {
                            self.queue_steer_busy = false;
                            self.queue_steer_source = None;
                            self.queue_steer_uncertain = true;
                            self.queue_steer_message = Some(
                                "转为当前回合请求未发出：Harness 宿主已关闭，请重新连接".into(),
                            );
                        }
                    }
                }
            }
            None => {}
        }
        let retry_action = if let Some(target) = self.queue_retry_target.as_ref() {
            render_queue_retry_dialog(
                ui,
                target,
                self.queue_retry_source.as_ref(),
                live_queue_paused_followup(&self.queue_state, &target.id),
                self.queue_retry_client_id.is_some(),
                self.queue_retry_busy,
                self.queue_retry_loading,
                self.queue_retry_uncertain,
                self.queue_retry_message.as_deref(),
            )
        } else {
            None
        };
        match retry_action {
            Some(QueueRetryAction::Cancel) => {
                if !self.queue_retry_busy && !self.queue_retry_loading {
                    self.reset_queue_retry();
                }
            }
            Some(QueueRetryAction::Reload) => {
                if !self.queue_retry_busy
                    && !self.queue_retry_loading
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_retry_target.clone(),
                    )
                {
                    self.queue_retry_request_id = self.queue_retry_request_id.wrapping_add(1);
                    let request_id = self.queue_retry_request_id;
                    self.queue_retry_source = None;
                    self.queue_retry_client_id = None;
                    self.queue_retry_loading = true;
                    self.queue_retry_uncertain = false;
                    self.queue_retry_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::GetQueueForRetry {
                            thread_id,
                            queue_id: target.id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_retry_loading = false;
                        self.queue_retry_uncertain = true;
                        self.queue_retry_message =
                            Some("刷新请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            Some(QueueRetryAction::Retry) => {
                if !self.queue_retry_busy
                    && !self.queue_retry_loading
                    && !self.queue_retry_uncertain
                    && let (Some(thread_id), Some(target)) = (
                        self.selected_thread.clone(),
                        self.queue_retry_target.clone(),
                    )
                    && live_queue_paused_followup(&self.queue_state, &target.id)
                    && let (Some(source), Some(client_id)) = (
                        self.queue_retry_source.as_ref(),
                        self.queue_retry_client_id.clone(),
                    )
                    && queue_retry_source_eligible(source)
                {
                    self.queue_retry_request_id = self.queue_retry_request_id.wrapping_add(1);
                    let request_id = self.queue_retry_request_id;
                    self.queue_retry_busy = true;
                    self.queue_retry_message = None;
                    if self
                        .commands
                        .try_send(WorkerCommand::RetryQueue {
                            thread_id,
                            queue_id: target.id,
                            input: source.input.clone(),
                            client_user_message_id: client_id,
                            skill_ids: source.skill_ids.clone(),
                            auto_compaction: source.auto_compaction.clone(),
                            request_id,
                        })
                        .is_err()
                    {
                        self.queue_retry_busy = false;
                        self.queue_retry_source = None;
                        self.queue_retry_client_id = None;
                        self.queue_retry_uncertain = true;
                        self.queue_retry_message =
                            Some("重试请求未发出：Harness 宿主已关闭，请重新连接".into());
                    }
                }
            }
            None => {}
        }
        let queue_get_closed = if let Some(target) = self.queue_get_target.as_ref() {
            render_queue_get_dialog(
                ui,
                target,
                self.queue_get_detail.as_ref(),
                self.queue_get_busy,
                self.queue_get_error.as_deref(),
            )
        } else {
            false
        };
        if queue_get_closed {
            let closed_id = self.close_queue_get();
            if let Some(closed_id) = closed_id {
                self.queue_get_focus_pending = Some(closed_id);
            }
        }
        render_instructions_dialog(
            ui,
            &self.instructions_state,
            &mut instructions_open,
            &mut refresh_instructions,
            &mut instructions_edit_requested,
        );
        render_branch_summary_dialog(
            ui,
            &self.branch_summary_state,
            &mut branch_summary_open,
            &mut branch_summary_reload,
        );
        if !branch_summary_open {
            self.reset_branch_summary();
        }
        self.instructions_open = instructions_open;
        if !self.instructions_open && !matches!(self.instructions_state, InstructionsState::Idle) {
            self.reset_instructions();
        }
        if instructions_edit_requested && !self.instructions_write_busy {
            if let InstructionsState::Loaded { view, .. } = &self.instructions_state {
                if instructions_editable(view) {
                    self.instructions_edit_input = view.content.clone();
                    self.instructions_edit_open = true;
                    self.instructions_write_uncertain = false;
                    self.instructions_write_message = None;
                    instructions_edit_open = true;
                }
            }
        }
        let loaded_view = match &self.instructions_state {
            InstructionsState::Loaded { view, .. } => Some(view),
            _ => None,
        };
        let edit_action = render_instructions_edit_dialog(
            ui,
            &mut instructions_edit_open,
            loaded_view,
            &mut self.instructions_edit_input,
            self.instructions_write_busy,
            self.instructions_write_uncertain,
            self.instructions_write_message.as_deref(),
            &mut instructions_reload,
        );
        self.instructions_edit_open = instructions_edit_open;
        match edit_action {
            InstructionsEditAction::None => {}
            InstructionsEditAction::Close => {
                if !self.instructions_write_busy {
                    self.instructions_edit_open = false;
                    self.instructions_edit_input.clear();
                    self.instructions_write_uncertain = false;
                    self.instructions_write_message = None;
                    self.instructions_write_request_id =
                        self.instructions_write_request_id.wrapping_add(1);
                }
            }
            InstructionsEditAction::Reload => {
                if self.selected_thread.is_some() {
                    refresh_instructions = true;
                    self.instructions_write_message = None;
                }
            }
            InstructionsEditAction::Save => {
                if let (Some(view), Some(thread_id)) =
                    (loaded_view.cloned(), self.selected_thread.clone())
                {
                    if !self.instructions_write_busy
                        && !self.instructions_write_uncertain
                        && instructions_can_save(&view, &self.instructions_edit_input)
                    {
                        self.instructions_write_request_id =
                            self.instructions_write_request_id.wrapping_add(1);
                        let request_id = self.instructions_write_request_id;
                        self.instructions_write_busy = true;
                        self.instructions_write_message = None;
                        let content = self.instructions_edit_input.clone();
                        let expected_digest = view.digest.clone();
                        if self
                            .commands
                            .try_send(WorkerCommand::WriteInstructions {
                                generation: self.generation,
                                thread_id,
                                content,
                                expected_digest,
                                request_id,
                            })
                            .is_err()
                        {
                            self.instructions_write_busy = false;
                            self.instructions_write_message =
                                Some("保存请求未发送，请稍后重试".to_owned());
                        }
                    }
                }
            }
        }
        if let Some(archived) = switch_filter {
            if archived != self.lists.show_archived {
                self.lists.show_archived = archived;
                if !self.lists.active().loaded {
                    self.list_request_id = self.list_request_id.wrapping_add(1);
                    self.lists.cancel_page_loads();
                    let request_id = self.list_request_id;
                    let sent = self
                        .commands
                        .try_send(WorkerCommand::RefreshThreads {
                            archived,
                            request_id,
                        })
                        .is_ok();
                    let list = self.lists.active_mut();
                    list.loading_first = true;
                    list.refreshing = sent;
                    list.error = None;
                    if !sent {
                        fail_threads_page(list, "读取队列繁忙，请稍后重试".into());
                    }
                } else {
                    let _ = self
                        .commands
                        .try_send(WorkerCommand::SetThreadsFilter { archived });
                }
                if !selection_in_list(self.selected_thread.as_deref(), self.lists.active()) {
                    self.clear_selection();
                }
            }
        }
        if refresh_threads && !self.lists.active().refreshing {
            self.list_request_id = self.list_request_id.wrapping_add(1);
            self.lists.cancel_page_loads();
            let request_id = self.list_request_id;
            let archived = self.lists.show_archived;
            let sent = self
                .commands
                .try_send(WorkerCommand::RefreshThreads {
                    archived,
                    request_id,
                })
                .is_ok();
            let list = self.lists.active_mut();
            if sent {
                list.refreshing = true;
                if list.rows.is_empty() {
                    list.loading_first = true;
                }
                list.error = None;
            } else {
                list.error = Some("刷新队列繁忙，请稍后重试".into());
            }
        }
        if create_thread && !self.creating_thread && matches!(self.state, ConnectionState::Ready) {
            self.create_request_id = self.create_request_id.wrapping_add(1);
            let request_id = self.create_request_id;
            self.creating_thread = true;
            self.create_error = None;
            if self
                .commands
                .try_send(WorkerCommand::CreateThread { request_id })
                .is_err()
            {
                self.creating_thread = false;
                self.create_error = Some("新建失败：Harness 宿主已关闭，请重新连接".into());
            }
        }
        if let Some(action) = archive_action {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.archive_request_id = self.archive_request_id.wrapping_add(1);
                let request_id = self.archive_request_id;
                self.archiving = Some(action.clone());
                self.archive_error = None;
                let command = if action == "恢复会话" {
                    WorkerCommand::UnarchiveThread {
                        thread_id,
                        request_id,
                    }
                } else {
                    WorkerCommand::ArchiveThread {
                        thread_id,
                        request_id,
                    }
                };
                if self.commands.try_send(command).is_err() {
                    self.archiving = None;
                    self.archive_error = Some("操作失败：Harness 宿主已关闭，请重新连接".into());
                }
            } else {
                self.archiving = None;
            }
        }
        if pending_rename.is_some() {
            rename_save = pending_rename.take();
            self.renaming = rename_save.clone();
        }
        if let Some(name) = rename_save {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.rename_request_id = self.rename_request_id.wrapping_add(1);
                let request_id = self.rename_request_id;
                self.renaming = Some(name.clone());
                self.rename_error = None;
                let command = WorkerCommand::RenameThread {
                    thread_id,
                    name,
                    request_id,
                };
                if self.commands.try_send(command).is_err() {
                    self.renaming = None;
                    self.rename_error = Some("重命名失败：Harness 宿主已关闭，请重新连接".into());
                }
            } else {
                self.renaming = None;
            }
        }
        if let Some((archived, cursor)) = load_more_threads {
            let request_id = self.list_request_id;
            let list = self.lists.active_mut();
            if begin_load_more(list, archived, &cursor)
                && self
                    .commands
                    .try_send(WorkerCommand::LoadThreadsPage {
                        archived,
                        cursor,
                        request_id,
                    })
                    .is_err()
            {
                fail_threads_page(list, "分页队列繁忙，请稍后重试".into());
            }
        }
        if reconnect {
            self.list_request_id = self.list_request_id.wrapping_add(1);
            self.lists.cancel_page_loads();
            let request_id = self.list_request_id;
            let archived = self.lists.show_archived;
            let _ = self.commands.try_send(WorkerCommand::Reconnect {
                archived,
                request_id,
            });
        }
        let selection_changed = selected.is_some();
        if let Some(query) = self.search.pending_query.take() {
            if !self.search.searching && matches!(self.state, ConnectionState::Ready) {
                self.search_request_id = self.search_request_id.wrapping_add(1);
                let request_id = self.search_request_id;
                self.search.searching = true;
                self.search.error = None;
                self.search.click_miss = false;
                let include_archived = false;
                let command = WorkerCommand::SearchThreads {
                    query: query.clone(),
                    include_archived,
                    request_id,
                };
                if self.commands.try_send(command).is_err() {
                    self.search.searching = false;
                    self.search.error = Some("搜索失败：Harness 宿主已关闭，请重新连接".into());
                }
            }
        }
        if let Some(thread_id) = open_search_thread {
            self.view = WorkbenchView::History;
            self.select_thread(thread_id);
        }
        if matches!(self.view, WorkbenchView::Recovery)
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.recovery_state, RecoveryState::Idle)
        {
            refresh_recovery = true;
        }
        if refresh_recovery && !selection_changed {
            self.recovery_message = None;
            self.recovery_request_id = self.recovery_request_id.wrapping_add(1);
            let request_id = self.recovery_request_id;
            self.recovery_state = RecoveryState::Loading;
            if self
                .commands
                .try_send(WorkerCommand::ReadRecovery {
                    generation: self.generation,
                    request_id,
                })
                .is_err()
            {
                self.recovery_state = RecoveryState::Failed(RECOVERY_BUSY.to_owned());
            }
        }
        if let Some(thread_id) = open_recovery_thread {
            if self.lists.contains_thread(&thread_id) {
                self.view = WorkbenchView::History;
                self.select_thread(thread_id);
            } else {
                self.recovery_message =
                    Some("该会话不在当前列表中，请刷新会话列表或重新连接后再试。".to_owned());
            }
        }
        if matches!(self.view, WorkbenchView::RuntimeResources)
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.resources_state, RuntimeResourcesState::Idle)
        {
            refresh_resources = true;
        }
        if refresh_resources && !selection_changed {
            self.resources_request_id = self.resources_request_id.wrapping_add(1);
            let request_id = self.resources_request_id;
            self.resources_state = RuntimeResourcesState::Loading;
            if self
                .commands
                .try_send(WorkerCommand::ReadRuntimeResources {
                    generation: self.generation,
                    request_id,
                })
                .is_err()
            {
                self.resources_state = RuntimeResourcesState::Failed(RESOURCES_BUSY.to_owned());
            }
        }
        if matches!(self.view, WorkbenchView::ConnectionReport)
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.connection_state, ConnectionReportState::Idle)
        {
            refresh_connection = true;
        }
        if refresh_connection && !selection_changed {
            self.connection_request_id = self.connection_request_id.wrapping_add(1);
            let request_id = self.connection_request_id;
            self.connection_state = ConnectionReportState::Loading;
            if self
                .commands
                .try_send(WorkerCommand::ReadConnectionReport {
                    generation: self.generation,
                    request_id,
                })
                .is_err()
            {
                self.connection_state = ConnectionReportState::Failed(CONNECTION_BUSY.to_owned());
            }
        }
        if matches!(self.view, WorkbenchView::LeafState)
            && matches!(self.state, ConnectionState::Ready)
            && self.selected_thread.is_some()
            && self.session_leaf
            && matches!(self.leaf_state, LeafStateState::Idle)
        {
            refresh_leaf = true;
        }
        if refresh_leaf && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if self.session_leaf {
                    self.leaf_request_id = self.leaf_request_id.wrapping_add(1);
                    let request_id = self.leaf_request_id;
                    self.leaf_state = LeafStateState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadLeafState {
                            generation: self.generation,
                            thread_id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.leaf_state = LeafStateState::Failed(LEAF_BUSY.to_owned());
                    }
                }
            }
        }
        if matches!(self.view, WorkbenchView::BranchEndpoints)
            && matches!(self.state, ConnectionState::Ready)
            && self.selected_thread.is_some()
            && self.session_leaf
            && self.session_branch_tree
            && self.session_branch_views
            && matches!(self.branch_endpoints_state, BranchEndpointsState::Idle)
        {
            refresh_branch_endpoints = true;
        }
        if refresh_branch_endpoints && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if self.session_leaf && self.session_branch_tree && self.session_branch_views {
                    self.branch_endpoints_request_id =
                        self.branch_endpoints_request_id.wrapping_add(1);
                    let request_id = self.branch_endpoints_request_id;
                    self.branch_endpoints_state = BranchEndpointsState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadBranchEndpoints {
                            generation: self.generation,
                            thread_id,
                            request_id,
                        })
                        .is_err()
                    {
                        self.branch_endpoints_state =
                            BranchEndpointsState::Failed(BRANCHES_BUSY.to_owned());
                    }
                }
            }
        }
        if matches!(self.view, WorkbenchView::RequestSnapshots)
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.snapshots_state, RequestSnapshotsState::Idle)
        {
            refresh_snapshots = true;
        }
        if turn_read_submit && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if !valid_turn_id(&self.turn_read_id) {
                    self.turn_read_state =
                        TurnReadState::Failed(turn_read::TURN_READ_INVALID_ID.to_owned());
                } else {
                    self.turn_read_request_id = self.turn_read_request_id.wrapping_add(1);
                    self.turn_read_state = TurnReadState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadTurn {
                            generation: self.generation,
                            thread_id,
                            turn_id: self.turn_read_id.clone(),
                            request_id: self.turn_read_request_id,
                        })
                        .is_err()
                    {
                        self.turn_read_state = TurnReadState::Failed(TURN_READ_BUSY.to_owned());
                    }
                }
            }
        }
        if continuation_submit && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if !valid_source_turn_id(&self.continuation_source_turn_id) {
                    self.continuation_state = ContinuationPrecheckState::Failed(
                        continuation_precheck::CONTINUATION_INVALID_ID.to_owned(),
                    );
                } else {
                    self.continuation_request_id = self.continuation_request_id.wrapping_add(1);
                    self.continuation_state = ContinuationPrecheckState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadContinuationPrecheck {
                            generation: self.generation,
                            thread_id,
                            source_turn_id: self.continuation_source_turn_id.clone(),
                            request_id: self.continuation_request_id,
                        })
                        .is_err()
                    {
                        self.continuation_state =
                            ContinuationPrecheckState::Failed(CONTINUATION_BUSY.to_owned());
                    }
                }
            }
        }
        if refresh_snapshots && !selection_changed {
            self.snapshots_request_id = self.snapshots_request_id.wrapping_add(1);
            let request_id = self.snapshots_request_id;
            self.snapshots_state = RequestSnapshotsState::Loading;
            if self
                .commands
                .try_send(WorkerCommand::ReadRequestSnapshots {
                    generation: self.generation,
                    request_id,
                })
                .is_err()
            {
                self.snapshots_state = RequestSnapshotsState::Failed(SNAPSHOT_BUSY.to_owned());
            }
        }
        match skills_action {
            skills::PanelAction::None => {}
            skills::PanelAction::RefreshCatalog => {
                let request_id = self.skills.begin();
                let generation = self.generation;
                if self
                    .commands
                    .try_send(WorkerCommand::ReadSkills {
                        generation,
                        request_id,
                    })
                    .is_err()
                {
                    self.skills.finish(
                        generation,
                        generation,
                        request_id,
                        Err(skills::ReadError::Busy),
                    );
                }
            }
            skills::PanelAction::ReadBody(skill_id) => {
                self.start_skill_body(skill_id);
            }
            skills::PanelAction::Create => {
                self.skill_editor.open_create();
                ui.open_dialog("skill-editor");
            }
            skills::PanelAction::Edit { id, digest } => {
                self.open_skill_edit(id, digest);
                ui.open_dialog("skill-editor");
            }
            skills::PanelAction::Delete { id, digest } => {
                self.skill_editor.open_delete(id, digest);
                ui.open_dialog("skill-delete");
            }
        }
        let editor_action = self.skill_editor.render(ui);
        self.handle_skill_editor_action(editor_action);
        match self.skills.render_detail(ui) {
            skills::DetailAction::None => {}
            skills::DetailAction::Close => self.skills.close_detail(),
            skills::DetailAction::Retry(skill_id) => self.start_skill_body(skill_id),
        }
        if matches!(self.view, WorkbenchView::Capabilities)
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.capability_state, CapabilityState::Idle)
        {
            refresh_capabilities = true;
        }
        if self.selected_thread.is_some()
            && matches!(self.state, ConnectionState::Ready)
            && matches!(self.capability_state, CapabilityState::Idle)
        {
            refresh_capabilities = true;
        }
        if context_edit_open {
            self.context_edit_open = true;
        }
        if self.context_edit_open && self.selected_thread.is_some() {
            if !ui.is_dialog_open("context-edit") {
                ui.open_dialog("context-edit");
            }
        }
        if self.context_edit_open && self.selected_thread.is_some() {
            let mut item_id = self.context_edit_item.clone().unwrap_or_default();
            let action = render_context_edit_dialog(
                ui,
                true,
                &mut item_id,
                &mut self.context_edit_input,
                &self.context_edit_state,
            );
            match action {
                ContextEditAction::None => {}
                ContextEditAction::Close => {
                    self.context_edit_state = ContextEditState::Idle;
                    self.context_edit_item = None;
                    self.context_edit_input.clear();
                    self.context_edit_request_id = self.context_edit_request_id.wrapping_add(1);
                    self.context_edit_open = false;
                    ui.close_dialog("context-edit");
                }
                ContextEditAction::Reload => {
                    if let Some(thread_id) = self.selected_thread.clone() {
                        let candidate = item_id.trim().to_owned();
                        if valid_item_id(&candidate) {
                            self.context_edit_request_id =
                                self.context_edit_request_id.wrapping_add(1);
                            self.context_edit_item = Some(candidate.clone());
                            self.context_edit_state = ContextEditState::Loading;
                            if self
                                .commands
                                .try_send(WorkerCommand::ReadContextEdit {
                                    generation: self.generation,
                                    thread_id,
                                    item_id: candidate,
                                    request_id: self.context_edit_request_id,
                                })
                                .is_err()
                            {
                                self.context_edit_state =
                                    ContextEditState::Failed(CONTEXT_EDIT_BUSY.to_owned());
                            }
                        }
                    }
                }
                ContextEditAction::Submit(replacement_text) => {
                    if let (
                        Some(thread_id),
                        Some(item_id),
                        ContextEditState::Loaded {
                            view,
                            busy: false,
                            uncertain: false,
                            ..
                        },
                    ) = (
                        self.selected_thread.clone(),
                        self.context_edit_item.clone(),
                        &self.context_edit_state,
                    ) {
                        if view.can_edit
                            && replacement_text.as_deref().is_none_or(replacement_text_ok)
                        {
                            let source_digest = view.source_digest.clone();
                            self.context_edit_request_id =
                                self.context_edit_request_id.wrapping_add(1);
                            if let ContextEditState::Loaded { busy, error, .. } =
                                &mut self.context_edit_state
                            {
                                *busy = true;
                                *error = None;
                            }
                            if self
                                .commands
                                .try_send(WorkerCommand::SubmitContextEdit {
                                    generation: self.generation,
                                    thread_id,
                                    item_id,
                                    source_digest,
                                    replacement_text,
                                    request_id: self.context_edit_request_id,
                                })
                                .is_err()
                            {
                                if let ContextEditState::Loaded { busy, error, .. } =
                                    &mut self.context_edit_state
                                {
                                    *busy = false;
                                    *error = Some(CONTEXT_EDIT_BUSY.to_owned());
                                }
                            }
                        }
                    }
                }
            }
        }
        if let Some(target) = open_tool_result {
            if self.selected_thread.as_deref() == Some(target.thread_id.as_str()) {
                self.tool_result_target = Some(target.clone());
                self.tool_result_state = ToolResultState::Loading;
                self.tool_result_open = true;
                if !ui.is_dialog_open("tool-result") {
                    ui.open_dialog("tool-result");
                }
                self.request_tool_result(&target, None, false);
            }
        }
        if self.tool_result_open && self.selected_thread.is_some() {
            if !ui.is_dialog_open("tool-result") {
                ui.open_dialog("tool-result");
            }
            let action = render_tool_result_dialog(ui, true, &self.tool_result_state);
            match action {
                ToolResultAction::None => {}
                ToolResultAction::Close => {
                    self.reset_tool_result();
                    ui.close_dialog("tool-result");
                }
                ToolResultAction::First => {
                    if let Some(target) = self.tool_result_target.clone() {
                        self.request_tool_result(&target, None, false);
                    }
                }
                ToolResultAction::Retry => {
                    let target = self.tool_result_target.clone();
                    let cursor = match &self.tool_result_state {
                        ToolResultState::Loaded { cursor, .. } => cursor.clone(),
                        _ => None,
                    };
                    if matches!(self.tool_result_state, ToolResultState::Failed { .. }) {
                        self.tool_result_state = ToolResultState::Loading;
                    }
                    if let Some(target) = target {
                        self.request_tool_result(&target, cursor, false);
                    }
                }
                ToolResultAction::Prev => {
                    let target = self.tool_result_target.clone();
                    let previous = match &mut self.tool_result_state {
                        ToolResultState::Loaded { history, .. } => history.pop(),
                        _ => None,
                    };
                    if let (Some(target), Some(previous)) = (target, previous) {
                        self.request_tool_result(&target, previous, false);
                    }
                }
                ToolResultAction::Next => {
                    let target = self.tool_result_target.clone();
                    let next = match &self.tool_result_state {
                        ToolResultState::Loaded { chunk, .. } => chunk.next_cursor.clone(),
                        _ => None,
                    };
                    if let (Some(target), Some(next)) = (target, next) {
                        self.request_tool_result(&target, Some(next), false);
                    }
                }
                ToolResultAction::CopyWhole => {
                    if let (
                        Some(target),
                        ToolResultState::Loaded {
                            whole: None,
                            whole_busy: false,
                            ..
                        },
                    ) = (self.tool_result_target.clone(), &self.tool_result_state)
                    {
                        match whole_result_precheck(&target.reference) {
                            Ok(()) => {
                                if let ToolResultState::Loaded {
                                    whole,
                                    whole_copied,
                                    whole_chunks,
                                    error,
                                    notice,
                                    ..
                                } = &mut self.tool_result_state
                                {
                                    *whole = Some(String::new());
                                    *whole_copied = false;
                                    *whole_chunks = 0;
                                    *error = None;
                                    *notice = None;
                                }
                                self.request_tool_result(&target, None, true);
                            }
                            Err(message) => {
                                if let ToolResultState::Loaded { error, .. } =
                                    &mut self.tool_result_state
                                {
                                    *error = Some(message.to_owned());
                                }
                            }
                        }
                    }
                }
                ToolResultAction::CopyChunk => {
                    if let ToolResultState::Loaded { chunk, .. } = &self.tool_result_state {
                        ui.copy_text(chunk.text.clone());
                    }
                }
            }
        }
        let whole_to_copy = match &self.tool_result_state {
            ToolResultState::Loaded {
                whole: Some(text),
                whole_copied: false,
                whole_busy: false,
                ..
            } => Some(text.clone()),
            _ => None,
        };
        if let Some(text) = whole_to_copy {
            ui.copy_text(text);
            if let ToolResultState::Loaded {
                whole_copied,
                notice,
                ..
            } = &mut self.tool_result_state
            {
                *whole_copied = true;
                *notice = Some("已读取完整结果并复制到剪贴板。".to_owned());
            }
        }
        if let Some(target) = open_item_content {
            if self.selected_thread.as_deref() == Some(target.thread_id.as_str()) {
                self.item_content_target = Some(target.clone());
                self.item_content_state = ItemContentState::Loading;
                self.item_content_open = true;
                if !ui.is_dialog_open("item-content") {
                    ui.open_dialog("item-content");
                }
                self.request_item_content(&target, None, false);
            }
        }
        if self.item_content_open && self.selected_thread.is_some() {
            if !ui.is_dialog_open("item-content") {
                ui.open_dialog("item-content");
            }
            let action = render_item_content_dialog(
                ui,
                true,
                self.item_content_target.as_ref(),
                &self.item_content_state,
            );
            match action {
                ItemContentAction::None => {}
                ItemContentAction::Close => {
                    self.reset_item_content();
                    ui.close_dialog("item-content");
                }
                ItemContentAction::First => {
                    if let Some(target) = self.item_content_target.clone() {
                        self.request_item_content(&target, None, false);
                    }
                }
                ItemContentAction::Retry => {
                    let target = self.item_content_target.clone();
                    let cursor = match &self.item_content_state {
                        ItemContentState::Loaded { cursor, .. } => cursor.clone(),
                        _ => None,
                    };
                    if matches!(self.item_content_state, ItemContentState::Failed { .. }) {
                        self.item_content_state = ItemContentState::Loading;
                    }
                    if let Some(target) = target {
                        self.request_item_content(&target, cursor, false);
                    }
                }
                ItemContentAction::Prev => {
                    let target = self.item_content_target.clone();
                    let previous = match &mut self.item_content_state {
                        ItemContentState::Loaded { history, .. } => history.pop(),
                        _ => None,
                    };
                    if let (Some(target), Some(previous)) = (target, previous) {
                        self.request_item_content(&target, previous, false);
                    }
                }
                ItemContentAction::Next => {
                    let target = self.item_content_target.clone();
                    let next = match &self.item_content_state {
                        ItemContentState::Loaded { chunk, .. } => chunk.next_cursor.clone(),
                        _ => None,
                    };
                    if let (Some(target), Some(next)) = (target, next) {
                        self.request_item_content(&target, Some(next), false);
                    }
                }
                ItemContentAction::CopyWhole => {
                    if let (
                        Some(target),
                        ItemContentState::Loaded {
                            whole: None,
                            whole_busy: false,
                            ..
                        },
                    ) = (self.item_content_target.clone(), &self.item_content_state)
                    {
                        match whole_content_precheck(&target.reference) {
                            Ok(()) => {
                                if let ItemContentState::Loaded {
                                    whole,
                                    whole_copied,
                                    whole_characters,
                                    whole_bytes,
                                    whole_chunks,
                                    error,
                                    notice,
                                    ..
                                } = &mut self.item_content_state
                                {
                                    *whole = Some(String::new());
                                    *whole_copied = false;
                                    *whole_characters = 0;
                                    *whole_bytes = 0;
                                    *whole_chunks = 0;
                                    *error = None;
                                    *notice = None;
                                }
                                self.request_item_content(&target, None, true);
                            }
                            Err(message) => {
                                if let ItemContentState::Loaded { error, .. } =
                                    &mut self.item_content_state
                                {
                                    *error = Some(message.to_owned());
                                }
                            }
                        }
                    }
                }
                ItemContentAction::CopyChunk => {
                    if let ItemContentState::Loaded { chunk, .. } = &self.item_content_state {
                        ui.copy_text(chunk.text.clone());
                    }
                }
            }
        }
        let item_whole_to_copy = match &self.item_content_state {
            ItemContentState::Loaded {
                whole: Some(text),
                whole_copied: false,
                whole_busy: false,
                ..
            } => Some(text.clone()),
            _ => None,
        };
        if let Some(text) = item_whole_to_copy {
            ui.copy_text(text);
            if let ItemContentState::Loaded {
                whole_copied,
                notice,
                ..
            } = &mut self.item_content_state
            {
                *whole_copied = true;
                *notice = Some("已读取完整内容并复制到剪贴板。".to_owned());
            }
        }
        if ui.is_dialog_open("reasoning") {
            match render_reasoning_dialog(ui, &self.reasoning_state) {
                ReasoningAction::None => {}
                ReasoningAction::Close => {
                    self.reasoning_dialog_open = false;
                    ui.close_dialog("reasoning");
                }
                ReasoningAction::Reload => reasoning_request = true,
                ReasoningAction::Save(effort) => {
                    if let (
                        Some(thread_id),
                        ReasoningState::Loaded {
                            busy: false,
                            uncertain: false,
                            ..
                        },
                    ) = (self.selected_thread.clone(), &self.reasoning_state)
                    {
                        self.reasoning_request_id = self.reasoning_request_id.wrapping_add(1);
                        if let ReasoningState::Loaded { busy, error, .. } =
                            &mut self.reasoning_state
                        {
                            *busy = true;
                            *error = None;
                        }
                        if self
                            .commands
                            .try_send(WorkerCommand::SetReasoning {
                                generation: self.generation,
                                thread_id,
                                effort,
                                request_id: self.reasoning_request_id,
                            })
                            .is_err()
                        {
                            if let ReasoningState::Loaded { busy, error, .. } =
                                &mut self.reasoning_state
                            {
                                *busy = false;
                                *error = Some(REASONING_BUSY.to_owned());
                            }
                        }
                    }
                }
            }
        }
        if ui.is_dialog_open("model") {
            match render_model_dialog(ui, &self.model_state) {
                ModelAction::None => {}
                ModelAction::Close => {
                    ui.close_dialog("model");
                }
                ModelAction::Reload => model_request = true,
                ModelAction::Select(provider, model) => {
                    if let (
                        Some(thread_id),
                        ModelState::Loaded {
                            busy: false,
                            uncertain: false,
                            pending: None,
                            ..
                        },
                    ) = (self.selected_thread.clone(), &self.model_state)
                    {
                        if thread_model_set_params_valid(&thread_id, &provider, &model) {
                            self.model_request_id = self.model_request_id.wrapping_add(1);
                            if let ModelState::Loaded {
                                busy,
                                pending,
                                error,
                                ..
                            } = &mut self.model_state
                            {
                                *busy = true;
                                *pending = Some((provider.clone(), model.clone()));
                                *error = None;
                            }
                            if self
                                .commands
                                .try_send(WorkerCommand::SetThreadModel {
                                    generation: self.generation,
                                    thread_id,
                                    provider,
                                    model,
                                    request_id: self.model_request_id,
                                })
                                .is_err()
                            {
                                if let ModelState::Loaded {
                                    busy,
                                    pending,
                                    error,
                                    ..
                                } = &mut self.model_state
                                {
                                    *busy = false;
                                    *pending = None;
                                    *error = Some(MODEL_BUSY.to_owned());
                                }
                            }
                        }
                    }
                }
            }
        }
        if ui.is_dialog_open("auto-compaction") {
            render_auto_compaction_dialog(ui, &mut self.composer.auto_compaction);
        }
        if matches!(self.view, WorkbenchView::Context)
            && matches!(self.state, ConnectionState::Ready)
            && self.selected_thread.is_some()
            && matches!(self.context_state, ContextState::Idle)
        {
            refresh_context = true;
        }
        if matches!(self.view, WorkbenchView::Usage)
            && matches!(self.state, ConnectionState::Ready)
            && self.selected_thread.is_some()
            && matches!(self.usage_state, UsageState::Idle)
        {
            refresh_usage = true;
        }
        if refresh_export && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                let request = ExportRequest {
                    view: self.export_view,
                    format: self.export_format,
                    include_tool_results: self.export_include_tools,
                };
                if export_can_submit(self.export_confirmed_tools, request, false) {
                    self.export_request_id = self.export_request_id.wrapping_add(1);
                    self.export_state = ExportState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadExportPreview {
                            generation: self.generation,
                            thread_id,
                            request,
                            request_id: self.export_request_id,
                        })
                        .is_err()
                    {
                        self.export_state = ExportState::Failed(EXPORT_UNSUPPORTED.to_owned());
                    }
                }
            }
        }
        if compaction_job_submit && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if !valid_job_id(&self.compaction_job_id) {
                    self.compaction_job_state =
                        CompactionJobState::Failed(COMPACTION_JOB_INVALID_ID.to_owned());
                } else {
                    self.compaction_job_request_id = self.compaction_job_request_id.wrapping_add(1);
                    self.compaction_job_state = CompactionJobState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadCompactionJob {
                            generation: self.generation,
                            thread_id,
                            job_id: self.compaction_job_id.clone(),
                            request_id: self.compaction_job_request_id,
                        })
                        .is_err()
                    {
                        self.compaction_job_state =
                            CompactionJobState::Failed(COMPACTION_JOB_BUSY.to_owned());
                    }
                }
            }
        }
        if task_check_submit && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                if !valid_task_id(&self.task_check_id) {
                    self.task_check_state =
                        TaskCheckState::Failed(TASK_CHECK_INVALID_ID.to_owned());
                } else {
                    self.task_check_request_id = self.task_check_request_id.wrapping_add(1);
                    self.task_check_state = TaskCheckState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadTaskCheck {
                            generation: self.generation,
                            thread_id,
                            kind: self.task_check_kind,
                            id: self.task_check_id.clone(),
                            request_id: self.task_check_request_id,
                        })
                        .is_err()
                    {
                        self.task_check_state = TaskCheckState::Failed(TASK_CHECK_BUSY.to_owned());
                    }
                }
            }
        }
        if reasoning_request && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.reasoning_request_id = self.reasoning_request_id.wrapping_add(1);
                self.reasoning_state = ReasoningState::Loading;
                if self
                    .commands
                    .try_send(WorkerCommand::ReadReasoning {
                        generation: self.generation,
                        thread_id,
                        request_id: self.reasoning_request_id,
                    })
                    .is_err()
                {
                    self.reasoning_state = ReasoningState::Failed(REASONING_READ_FAILED.to_owned());
                }
            }
        }
        if model_request && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                let reload = match &self.model_state {
                    ModelState::Loading => false,
                    ModelState::Loaded {
                        busy: true,
                        uncertain: false,
                        ..
                    } => false,
                    _ => true,
                };
                if reload {
                    self.model_request_id = self.model_request_id.wrapping_add(1);
                    if let ModelState::Loaded {
                        error, uncertain, ..
                    } = &mut self.model_state
                    {
                        *error = None;
                        *uncertain = false;
                    }
                    self.model_state = ModelState::Loading;
                    if self
                        .commands
                        .try_send(WorkerCommand::ReadModelList {
                            generation: self.generation,
                            thread_id,
                            request_id: self.model_request_id,
                        })
                        .is_err()
                    {
                        self.model_state = ModelState::Failed(MODEL_READ_FAILED.to_owned());
                    }
                }
            }
        }
        if compact_plan_request && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.compact_plan_request_id = self.compact_plan_request_id.wrapping_add(1);
                self.compact_plan_state = CompactPlanState::Loading;
                if self
                    .commands
                    .try_send(WorkerCommand::ReadCompactPlan {
                        generation: self.generation,
                        thread_id,
                        request_id: self.compact_plan_request_id,
                    })
                    .is_err()
                {
                    self.compact_plan_state =
                        CompactPlanState::Failed(COMPACT_PLAN_BUSY.to_owned());
                }
            }
        }
        if refresh_usage && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.usage_request_id = self.usage_request_id.wrapping_add(1);
                let request_id = self.usage_request_id;
                let view = self.usage_view;
                let previous = std::mem::replace(&mut self.usage_state, UsageState::Loading);
                self.usage_state = match previous {
                    UsageState::Loaded {
                        snapshot, error, ..
                    } => UsageState::Loaded {
                        snapshot,
                        refreshing: true,
                        error,
                    },
                    _ => UsageState::Loading,
                };
                if self
                    .commands
                    .try_send(WorkerCommand::ReadUsage {
                        generation: self.generation,
                        thread_id,
                        view,
                        request_id,
                    })
                    .is_err()
                {
                    self.usage_state =
                        match std::mem::replace(&mut self.usage_state, UsageState::Idle) {
                            UsageState::Loaded { snapshot, .. } => UsageState::Loaded {
                                snapshot,
                                refreshing: false,
                                error: Some(USAGE_BUSY.to_owned()),
                            },
                            _ => UsageState::Failed(USAGE_BUSY.to_owned()),
                        };
                }
            }
        }
        if let Some(thread_id) = selected {
            self.select_thread(thread_id);
        }
        if matches!(self.state, ConnectionState::Ready)
            && self.selected_thread.is_some()
            && self.skills.needs_catalog_load()
        {
            self.request_skills_refresh();
        }
        if (retry_queue || refresh_queue) && !selection_changed {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.queue_request_id = self.queue_request_id.wrapping_add(1);
                if refresh_queue
                    && let QueueState::Loaded {
                        refreshing, error, ..
                    } = &mut self.queue_state
                {
                    *refreshing = true;
                    *error = None;
                } else {
                    self.queue_state = QueueState::Loading;
                }
                if self
                    .commands
                    .try_send(WorkerCommand::ReadQueue {
                        thread_id,
                        request_id: self.queue_request_id,
                    })
                    .is_err()
                {
                    if let QueueState::Loaded {
                        refreshing, error, ..
                    } = &mut self.queue_state
                    {
                        *refreshing = false;
                        *error = Some("刷新队列失败：Harness 宿主已关闭，请重新连接".into());
                    } else {
                        self.queue_state = QueueState::Failed;
                    }
                }
            }
        }
        if (refresh_approvals || self.approval_refresh) && !selection_changed {
            self.approval_refresh = false;
            if let Some(thread_id) = self.selected_thread.clone() {
                self.approval_request_id = self.approval_request_id.wrapping_add(1);
                let request_id = self.approval_request_id;
                if self
                    .commands
                    .try_send(WorkerCommand::ReadApprovals {
                        thread_id,
                        request_id,
                    })
                    .is_err()
                {
                    self.approval_state = ApprovalState::Loaded {
                        list: ApprovalList {
                            approvals: Vec::new(),
                            truncated: false,
                            thread_counts: Vec::new(),
                        },
                        error: Some("审批读取繁忙，请稍后重试".into()),
                    };
                }
            }
        }
        if let Some((approval_id, approved)) = respond_approval {
            if self.approval_respond_in_flight.is_none()
                && self.approval_desk.begin_respond(&approval_id)
            {
                self.approval_respond_in_flight = Some(approval_id.clone());
                self.approval_desk_message = None;
                if self
                    .commands
                    .try_send(WorkerCommand::RespondApproval {
                        approval_id: approval_id.clone(),
                        approved,
                    })
                    .is_err()
                {
                    self.approval_respond_in_flight = None;
                    self.approval_desk.finish_respond(&approval_id);
                    self.approval_desk_message =
                        Some("审批裁决失败：Harness 宿主已关闭，请重新连接".into());
                }
            }
        }
        let ready_thread = self
            .selected_thread
            .clone()
            .filter(|_| matches!(self.state, ConnectionState::Ready));
        if compaction_start_open && !selection_changed {
            if let (Some(thread_id), CompactPlanState::Loaded(plan)) =
                (ready_thread.as_deref(), &self.compact_plan_state)
                && plan.thread_id == thread_id
            {
                self.compaction_start_target = Some(CompactionStartTarget {
                    thread_id: plan.thread_id.clone(),
                    through_turn_id: plan.through_turn_id.clone(),
                    source_digest: plan.source_digest.clone(),
                    source_item_count: plan.source_item_count,
                    retained_item_count: plan.retained_item_count,
                    estimated_retained_tokens: plan.estimated_retained_tokens,
                });
                self.compaction_start_busy = false;
                self.compaction_start_uncertain = false;
                self.compaction_start_message = None;
                self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                ui.open_dialog("compaction-start");
            }
        }
        if compaction_abort_open && !selection_changed {
            if let (Some(thread_id), CompactionJobState::Loaded(job)) =
                (ready_thread.as_deref(), &self.compaction_job_state)
                && job.thread_id == thread_id
                && job.status == "running"
                && job.reason.is_none()
            {
                self.compaction_abort_target = Some(CompactionAbortTarget {
                    job_id: job.job_id.clone(),
                    thread_id: job.thread_id.clone(),
                    source_digest: job.source_digest.clone(),
                });
                self.compaction_abort_busy = false;
                self.compaction_abort_uncertain = false;
                self.compaction_abort_message = None;
                self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                ui.open_dialog("compaction-abort");
            }
        }
        if (self.compaction_start_target.is_none() || ready_thread.is_none())
            && ui.is_dialog_open("compaction-start")
        {
            ui.close_dialog("compaction-start");
        }
        if (self.compaction_abort_target.is_none() || ready_thread.is_none())
            && ui.is_dialog_open("compaction-abort")
        {
            ui.close_dialog("compaction-abort");
        }
        if self.compaction_start_target.is_some() && ready_thread.is_some() {
            let target = self.compaction_start_target.clone();
            if let Some(target) = target {
                if !ui.is_dialog_open("compaction-start") {
                    ui.open_dialog("compaction-start");
                }
                let action = render_compaction_start_dialog(
                    ui,
                    &target,
                    self.compaction_start_busy,
                    self.compaction_start_uncertain,
                    self.compaction_start_message.as_deref(),
                );
                match action {
                    CompactionDialogAction::None => {}
                    CompactionDialogAction::Close => {
                        if !self.compaction_start_busy {
                            self.compaction_start_target = None;
                            self.compaction_start_message = None;
                            self.compaction_start_uncertain = false;
                            self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                        }
                    }
                    CompactionDialogAction::Reload => {
                        if !self.compaction_start_busy {
                            self.compact_plan_request_id =
                                self.compact_plan_request_id.wrapping_add(1);
                            self.compact_plan_state = CompactPlanState::Loading;
                            if self
                                .commands
                                .try_send(WorkerCommand::ReadCompactPlan {
                                    generation: self.generation,
                                    thread_id: target.thread_id.clone(),
                                    request_id: self.compact_plan_request_id,
                                })
                                .is_err()
                            {
                                self.compact_plan_state =
                                    CompactPlanState::Failed(COMPACT_PLAN_BUSY.to_owned());
                                self.compaction_start_message = Some(COMPACT_START_BUSY.to_owned());
                            }
                        }
                    }
                    CompactionDialogAction::Confirm => {
                        if !self.compaction_start_busy {
                            self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                            self.compaction_start_busy = true;
                            self.compaction_start_message = None;
                            if self
                                .commands
                                .try_send(WorkerCommand::StartCompaction {
                                    generation: self.generation,
                                    thread_id: target.thread_id.clone(),
                                    through_turn_id: target.through_turn_id.clone(),
                                    source_digest: target.source_digest.clone(),
                                    request_id: self.compaction_request_id,
                                })
                                .is_err()
                            {
                                self.compaction_start_busy = false;
                                self.compaction_start_message =
                                    Some("开始整理未发出，请重新预览压缩计划后再试".to_owned());
                            }
                        }
                    }
                }
            }
        }
        if self.compaction_abort_target.is_some() && ready_thread.is_some() {
            let target = self.compaction_abort_target.clone();
            if let Some(target) = target {
                if !ui.is_dialog_open("compaction-abort") {
                    ui.open_dialog("compaction-abort");
                }
                let action = render_compaction_abort_dialog(
                    ui,
                    &target,
                    self.compaction_abort_busy,
                    self.compaction_abort_uncertain,
                    self.compaction_abort_message.as_deref(),
                );
                match action {
                    CompactionDialogAction::None => {}
                    CompactionDialogAction::Close => {
                        if !self.compaction_abort_busy {
                            self.compaction_abort_target = None;
                            self.compaction_abort_message = None;
                            self.compaction_abort_uncertain = false;
                            self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                        }
                    }
                    CompactionDialogAction::Reload => {
                        if !self.compaction_abort_busy {
                            self.compaction_job_id = target.job_id.clone();
                            self.compaction_job_request_id =
                                self.compaction_job_request_id.wrapping_add(1);
                            self.compaction_job_state = CompactionJobState::Loading;
                            if self
                                .commands
                                .try_send(WorkerCommand::ReadCompactionJob {
                                    generation: self.generation,
                                    thread_id: target.thread_id.clone(),
                                    job_id: target.job_id.clone(),
                                    request_id: self.compaction_job_request_id,
                                })
                                .is_err()
                            {
                                self.compaction_job_state = CompactionJobState::Failed(
                                    "读取摘要任务失败：Harness 宿主不可用".to_owned(),
                                );
                                self.compaction_abort_message = Some(COMPACT_ABORT_BUSY.to_owned());
                            }
                        }
                    }
                    CompactionDialogAction::Confirm => {
                        if !self.compaction_abort_busy {
                            self.compaction_request_id = self.compaction_request_id.wrapping_add(1);
                            self.compaction_abort_busy = true;
                            self.compaction_abort_message = None;
                            if self
                                .commands
                                .try_send(WorkerCommand::AbortCompaction {
                                    generation: self.generation,
                                    thread_id: target.thread_id.clone(),
                                    job_id: target.job_id.clone(),
                                    source_digest: target.source_digest.clone(),
                                    request_id: self.compaction_request_id,
                                })
                                .is_err()
                            {
                                self.compaction_abort_busy = false;
                                self.compaction_abort_message =
                                    Some("取消摘要未发出，请重新读取摘要任务后再试".to_owned());
                            }
                        }
                    }
                }
            }
        }
        if refresh_context {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.context_request_id = self.context_request_id.wrapping_add(1);
                let request_id = self.context_request_id;
                let previous = std::mem::replace(&mut self.context_state, ContextState::Loading);
                self.context_state = match previous {
                    ContextState::Loaded {
                        snapshot, error, ..
                    } => ContextState::Loaded {
                        snapshot,
                        refreshing: true,
                        error,
                    },
                    _ => ContextState::Loading,
                };
                if self
                    .commands
                    .try_send(WorkerCommand::ReadContext {
                        generation: self.generation,
                        thread_id,
                        request_id,
                    })
                    .is_err()
                {
                    self.context_state =
                        match std::mem::replace(&mut self.context_state, ContextState::Idle) {
                            ContextState::Loaded { snapshot, .. } => ContextState::Loaded {
                                snapshot,
                                refreshing: false,
                                error: Some(CONTEXT_BUSY.to_owned()),
                            },
                            _ => ContextState::Failed(CONTEXT_BUSY.to_owned()),
                        };
                }
            }
        }
        if self.instructions_refresh_pending && self.selected_thread.is_some() {
            self.instructions_refresh_pending = false;
            refresh_instructions = true;
            refresh_context = true;
        }
        if let Some(entry_id) = branch_summary_request.or_else(|| {
            if branch_summary_reload {
                self.branch_summary_entry.clone()
            } else {
                None
            }
        }) {
            if self.selected_thread.is_some() && self.session_branch_summary_read {
                self.branch_summary_entry = Some(entry_id.clone());
                self.branch_summary_request_id = self.branch_summary_request_id.wrapping_add(1);
                let request_id = self.branch_summary_request_id;
                let previous =
                    std::mem::replace(&mut self.branch_summary_state, BranchSummaryState::Loading);
                self.branch_summary_state = match previous {
                    BranchSummaryState::Loaded { body, .. } => BranchSummaryState::Loaded {
                        body,
                        loading: true,
                        error: None,
                    },
                    _ => BranchSummaryState::Loading,
                };
                if self
                    .commands
                    .try_send(WorkerCommand::ReadBranchSummary {
                        generation: self.generation,
                        thread_id: self.selected_thread.clone().unwrap_or_default(),
                        entry_id,
                        request_id,
                    })
                    .is_err()
                {
                    self.branch_summary_state = match std::mem::replace(
                        &mut self.branch_summary_state,
                        BranchSummaryState::Idle,
                    ) {
                        BranchSummaryState::Loaded { body, .. } => BranchSummaryState::Loaded {
                            body,
                            loading: false,
                            error: Some(BRANCH_SUMMARY_FAILED.to_owned()),
                        },
                        _ => BranchSummaryState::Failed(BRANCH_SUMMARY_FAILED.to_owned()),
                    };
                }
            }
        }
        if refresh_instructions && self.selected_thread.is_some() {
            if let Some(thread_id) = self.selected_thread.clone() {
                self.instructions_request_id = self.instructions_request_id.wrapping_add(1);
                let request_id = self.instructions_request_id;
                let previous =
                    std::mem::replace(&mut self.instructions_state, InstructionsState::Loading);
                self.instructions_state = match previous {
                    InstructionsState::Loaded { view, .. } => {
                        InstructionsState::Loaded { view, error: None }
                    }
                    _ => InstructionsState::Loading,
                };
                if self
                    .commands
                    .try_send(WorkerCommand::ReadInstructions {
                        generation: self.generation,
                        thread_id,
                        request_id,
                    })
                    .is_err()
                {
                    self.instructions_state = match std::mem::replace(
                        &mut self.instructions_state,
                        InstructionsState::Idle,
                    ) {
                        InstructionsState::Loaded { view, .. } => InstructionsState::Loaded {
                            view,
                            error: Some(INSTRUCTIONS_BUSY.to_owned()),
                        },
                        _ => InstructionsState::Failed(INSTRUCTIONS_BUSY.to_owned()),
                    };
                }
            }
        }
        if refresh_capabilities {
            self.capability_request_id = self.capability_request_id.wrapping_add(1);
            let request_id = self.capability_request_id;
            let previous = std::mem::replace(&mut self.capability_state, CapabilityState::Loading);
            self.capability_state = match previous {
                CapabilityState::Loaded {
                    snapshot, error, ..
                } => CapabilityState::Loaded {
                    snapshot,
                    refreshing: true,
                    error,
                },
                _ => CapabilityState::Loading,
            };
            if self
                .commands
                .try_send(WorkerCommand::ReadCapabilities { request_id })
                .is_err()
            {
                self.capability_state =
                    match std::mem::replace(&mut self.capability_state, CapabilityState::Idle) {
                        CapabilityState::Loaded { snapshot, .. } => CapabilityState::Loaded {
                            snapshot,
                            refreshing: false,
                            error: Some("能力读取繁忙，请稍后重试".into()),
                        },
                        _ => CapabilityState::Failed("能力读取繁忙，请稍后重试".into()),
                    };
            }
        }
        if let Some((thread_id, snapshot_id, cursor)) = load_more_detail {
            let request_id = self.request_id;
            if let DetailState::Loaded { loading_more, .. } = &mut self.detail {
                *loading_more = match self.commands.try_send(WorkerCommand::LoadThreadPage {
                    thread_id,
                    snapshot_id,
                    cursor,
                    request_id,
                }) {
                    Ok(()) => true,
                    Err(_) => false,
                };
            }
        }
    }

    fn close_requested(&mut self, _window: Window) -> bool {
        let _ = self.commands.try_send(WorkerCommand::Shutdown);
        true
    }
}

impl Drop for NativeApp {
    fn drop(&mut self) {
        if let Some(notifications) = &self.notifications {
            notifications.clear();
        }
        let _ = self.commands.try_send(WorkerCommand::Shutdown);
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

fn main() -> Result<(), cpui::Error> {
    cpui::run(
        Options::new("BOSS Harness")
            .size(920.0, 640.0)
            .min_size(560.0, 420.0),
        NativeApp::new(),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn test_config_summary() -> ConfigSummary {
        ConfigSummary {
            provider: None,
            model: None,
            model_calls_disabled: None,
            parallel_threads: None,
            max_retained_turns: None,
            max_model_requests: None,
            max_output_tokens: None,
            context_window: None,
            capacity_is_estimate: None,
            reasoning_efforts: Vec::new(),
            compaction_enabled: None,
            compaction_trigger_percent: None,
            compaction_keep_recent_tokens: None,
            compaction_source: None,
            approval_policy: None,
            approval_timeout_seconds: None,
        }
    }

    fn test_config(provider: &str) -> ConfigSummary {
        let mut config = test_config_summary();
        config.provider = Some(provider.into());
        config
    }

    fn test_tool(name: &str) -> ToolSummary {
        ToolSummary {
            name: name.into(),
            description: String::new(),
            read_only: true,
            requires_approval: false,
            execution_mode: None,
        }
    }

    fn loaded_snapshot(state: &CapabilityState) -> (&CapabilitySnapshot, bool, &Option<String>) {
        match state {
            CapabilityState::Loaded {
                snapshot,
                refreshing,
                error,
            } => (snapshot, *refreshing, error),
            other => panic!("expected loaded capability state, got {other:?}"),
        }
    }

    #[test]
    fn first_capability_read_accepts_supported_and_unsupported_reads() {
        let state = apply_capability_read(
            CapabilityState::Loading,
            Err(CapabilityRpcError::Unsupported),
            Ok(Vec::new()),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert!(snapshot.config.is_none());
        assert!(snapshot.config_unsupported);
        assert_eq!(snapshot.tools, Some(Vec::new()));
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        assert!(error.is_none());

        let state = apply_capability_read(
            CapabilityState::Idle,
            Ok(test_config_summary()),
            Err(CapabilityRpcError::Unsupported),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert!(snapshot.config.is_some());
        assert!(!snapshot.config_unsupported);
        assert!(snapshot.tools.is_none());
        assert!(snapshot.tools_unsupported);
        assert!(!refreshing);
        assert!(error.is_none());

        let state = apply_capability_read(
            CapabilityState::Loading,
            Ok(test_config_summary()),
            Ok(Vec::new()),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert!(snapshot.config.is_some());
        assert_eq!(snapshot.tools, Some(Vec::new()));
        assert!(!refreshing);
        assert!(error.is_none());
    }

    #[test]
    fn first_capability_read_keeps_successful_item_on_partial_failure() {
        let secret = "rpc error payload with a private path";

        let state = apply_capability_read(
            CapabilityState::Loading,
            Err(CapabilityRpcError::Failed(secret.into())),
            Ok(vec![test_tool("tools-new")]),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert!(snapshot.config.is_none());
        assert!(!snapshot.config_unsupported);
        assert_eq!(snapshot.tools, Some(vec![test_tool("tools-new")]));
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        let error = error
            .as_deref()
            .expect("partial failure has top-level error");
        assert_eq!(error, "配置读取失败");
        assert!(!error.contains(secret));

        let state = apply_capability_read(
            CapabilityState::Loading,
            Ok(test_config("config-new")),
            Err(CapabilityRpcError::Failed(secret.into())),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert_eq!(snapshot.config, Some(test_config("config-new")));
        assert!(snapshot.tools.is_none());
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        let error = error
            .as_deref()
            .expect("partial failure has top-level error");
        assert_eq!(error, "工具清单读取失败");
        assert!(!error.contains(secret));

        let state = apply_capability_read(
            CapabilityState::Loading,
            Err(CapabilityRpcError::Unsupported),
            Err(CapabilityRpcError::Failed(secret.into())),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert!(snapshot.config.is_none());
        assert!(snapshot.config_unsupported);
        assert!(snapshot.tools.is_none());
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        assert_eq!(error.as_deref(), Some("工具清单读取失败"));
    }

    #[test]
    fn first_capability_read_fails_only_when_both_reads_fail() {
        let secret = "rpc error payload with a private path";
        let state = apply_capability_read(
            CapabilityState::Loading,
            Err(CapabilityRpcError::Failed(secret.into())),
            Err(CapabilityRpcError::Failed(secret.into())),
        );
        match state {
            CapabilityState::Failed(error) => {
                assert_eq!(error, "配置与工具读取失败");
                assert!(!error.contains(secret));
            }
            other => panic!("expected failed capability state, got {other:?}"),
        }
    }

    #[test]
    fn capability_refresh_merges_success_and_keeps_failed_item_snapshot() {
        let secret = "rpc error payload with a private path";
        let previous = CapabilityState::Loaded {
            snapshot: CapabilitySnapshot {
                config: Some(test_config("config-old")),
                config_unsupported: false,
                tools: Some(vec![test_tool("tools-old")]),
                tools_unsupported: false,
            },
            refreshing: true,
            error: Some("old error".into()),
        };

        let state = apply_capability_read(
            previous,
            Err(CapabilityRpcError::Failed(secret.into())),
            Ok(vec![test_tool("tools-new")]),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert_eq!(snapshot.config, Some(test_config("config-old")));
        assert!(!snapshot.config_unsupported);
        assert_eq!(snapshot.tools, Some(vec![test_tool("tools-new")]));
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        let error = error
            .as_deref()
            .expect("partial failure has top-level error");
        assert_eq!(error, "配置读取失败");
        assert!(!error.contains(secret));

        let previous = CapabilityState::Loaded {
            snapshot: CapabilitySnapshot {
                config: Some(test_config("config-old")),
                config_unsupported: false,
                tools: Some(vec![test_tool("tools-old")]),
                tools_unsupported: false,
            },
            refreshing: true,
            error: None,
        };
        let state = apply_capability_read(
            previous,
            Ok(test_config("config-new")),
            Err(CapabilityRpcError::Failed(secret.into())),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert_eq!(snapshot.config, Some(test_config("config-new")));
        assert_eq!(snapshot.tools, Some(vec![test_tool("tools-old")]));
        assert!(!snapshot.tools_unsupported);
        assert!(!refreshing);
        let error = error
            .as_deref()
            .expect("partial failure has top-level error");
        assert_eq!(error, "工具清单读取失败");
        assert!(!error.contains(secret));
    }

    #[test]
    fn capability_refresh_keeps_snapshot_when_both_reads_fail() {
        let secret = "rpc error payload with a private path";
        let snapshot = CapabilitySnapshot {
            config: Some(test_config("config-old")),
            config_unsupported: false,
            tools: Some(vec![test_tool("tools-old")]),
            tools_unsupported: false,
        };
        let state = apply_capability_read(
            CapabilityState::Loaded {
                snapshot: snapshot.clone(),
                refreshing: true,
                error: Some("old error".into()),
            },
            Err(CapabilityRpcError::Failed(secret.into())),
            Err(CapabilityRpcError::Failed(secret.into())),
        );
        let (current, refreshing, error) = loaded_snapshot(&state);
        assert_eq!(current, &snapshot);
        assert!(!refreshing);
        let error = error
            .as_deref()
            .expect("double failure has top-level error");
        assert_eq!(error, "配置与工具读取失败");
        assert!(!error.contains(secret));
    }

    #[test]
    fn capability_refresh_clears_error_after_full_success() {
        let state = apply_capability_read(
            CapabilityState::Loaded {
                snapshot: CapabilitySnapshot {
                    config: Some(test_config("config-old")),
                    config_unsupported: false,
                    tools: Some(vec![test_tool("tools-old")]),
                    tools_unsupported: false,
                },
                refreshing: true,
                error: Some("old error".into()),
            },
            Ok(test_config("config-new")),
            Err(CapabilityRpcError::Unsupported),
        );
        let (snapshot, refreshing, error) = loaded_snapshot(&state);
        assert_eq!(snapshot.config, Some(test_config("config-new")));
        assert!(snapshot.tools.is_none());
        assert!(snapshot.tools_unsupported);
        assert!(!refreshing);
        assert!(error.is_none());
    }

    fn launch_env(entries: &[(&str, &str)]) -> HashMap<OsString, OsString> {
        entries
            .iter()
            .map(|(key, value)| ((*key).into(), (*value).into()))
            .collect()
    }

    #[test]
    fn harness_launch_keeps_only_allowlisted_environment() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        let host_path = std::env::var("PATH").expect("host PATH");
        let source_path = if cfg!(windows) {
            let system_root = std::env::var("SystemRoot").expect("Windows system root");
            std::env::join_paths([
                PathBuf::from(&system_root).join("System32"),
                PathBuf::from(&system_root),
            ])
            .expect("Windows PATH")
            .to_string_lossy()
            .into_owned()
        } else {
            host_path
        };
        let mut source = launch_env(&[
            ("PATH", source_path.as_str()),
            ("HOME", "/home/test"),
            ("TMPDIR", "/tmp"),
            ("LANG", "en_US.UTF-8"),
            ("LC_CTYPE", "en_US.UTF-8"),
            ("BOSS_HARNESS_WORKSPACE", "harness"),
            ("BOSS_HARNESS_PYTHONPATH", "harness/src"),
            ("BOSS_HARNESS_DIR", "state/harness"),
            ("BOSS_CLI_HARNESS_DIR", "state/legacy"),
            ("BOSS_CLI_BIN", "tools/boss"),
            ("BOSS_CLI_DATA_DIR", "state/boss-data"),
            ("SSL_CERT_FILE", "native/desktop/Cargo.toml"),
            ("SSL_CERT_DIR", "."),
            ("REQUESTS_CA_BUNDLE", "native/desktop/Cargo.toml"),
            ("CURL_CA_BUNDLE", "native/desktop/Cargo.toml"),
            ("OPENAI_API_KEY", "fake-openai-secret"),
            ("ANTHROPIC_API_KEY", "fake-anthropic-secret"),
            ("BOSS_CLI_TOKEN", "fake-boss-token"),
            ("HTTPS_PROXY", "https://user:password@example.invalid"),
            ("ALL_PROXY", "socks5://user:password@example.invalid"),
            ("PYTHONHOME", "/private/python"),
            ("PYTHONSTARTUP", "/private/startup.py"),
            ("CODEX_HOME", "/private/codex"),
            ("BOSS_HARNESS_PROVIDER", "openai"),
        ]);
        let interpreter = std::env::current_exe().expect("test executable");
        source.insert(
            "BOSS_HARNESS_PYTHON".into(),
            interpreter.clone().into_os_string(),
        );
        #[cfg(windows)]
        {
            let system_root = std::env::var_os("SystemRoot").expect("Windows system root");
            source.insert("SYSTEMROOT".into(), system_root.clone());
            source.insert(
                "USERPROFILE".into(),
                std::env::var_os("USERPROFILE").unwrap_or_else(|| {
                    PathBuf::from(&system_root)
                        .join("..\\Users\\Default")
                        .into_os_string()
                }),
            );
            let temporary_directory = PathBuf::from(&system_root).join("Temp").into_os_string();
            source.insert(
                "TEMP".into(),
                std::env::var_os("TEMP").unwrap_or_else(|| temporary_directory.clone()),
            );
            source.insert(
                "TMP".into(),
                std::env::var_os("TMP").unwrap_or(temporary_directory),
            );
        }
        let launch = build_harness_launch(&source, project_root.clone(), project_root.clone())
            .expect("valid launch configuration");
        assert_eq!(
            launch.python,
            interpreter
                .canonicalize()
                .expect("canonical test executable")
                .into_os_string()
        );
        assert_eq!(launch.workspace, project_root.join("harness"));
        assert_eq!(
            launch.env.get(OsStr::new("BOSS_HARNESS_DIR")),
            Some(&project_root.join("state/harness").into_os_string())
        );
        assert_eq!(
            launch.env.get(OsStr::new("BOSS_CLI_HARNESS_DIR")),
            Some(&project_root.join("state/legacy").into_os_string())
        );
        assert_eq!(
            launch.env.get(OsStr::new("PYTHONUNBUFFERED")),
            Some(&OsString::from("1"))
        );
        assert_eq!(
            launch.env.get(OsStr::new("PYTHONIOENCODING")),
            Some(&OsString::from("utf-8"))
        );
        assert_eq!(
            launch.env.get(OsStr::new("BOSS_CLI_BIN")),
            Some(&project_root.join("tools/boss").into_os_string())
        );
        assert_eq!(
            launch.env.get(OsStr::new("BOSS_CLI_DATA_DIR")),
            Some(&project_root.join("state/boss-data").into_os_string())
        );
        for key in [
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
            "REQUESTS_CA_BUNDLE",
            "CURL_CA_BUNDLE",
        ] {
            let source_value = source.get(OsStr::new(key)).expect("CA override");
            let expected = resolved_certificate_path(source_value, key, &project_root)
                .expect("existing CA path");
            assert_eq!(launch.env.get(OsStr::new(key)), Some(&expected));
        }
        for key in [
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "BOSS_CLI_TOKEN",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "PYTHONHOME",
            "PYTHONSTARTUP",
            "CODEX_HOME",
            "BOSS_HARNESS_PROVIDER",
        ] {
            assert!(
                !launch.env.contains_key(OsStr::new(key)),
                "unexpected child env key: {key}"
            );
        }
        #[cfg(unix)]
        for key in ["PATH", "HOME", "TMPDIR", "LANG", "LC_CTYPE"] {
            assert!(
                launch.env.contains_key(OsStr::new(key)),
                "missing child env key: {key}"
            );
        }
        #[cfg(windows)]
        for key in ["PATH", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP"] {
            assert!(
                launch.env.contains_key(OsStr::new(key)),
                "missing child env key: {key}"
            );
        }
    }

    #[test]
    fn harness_launch_rejects_empty_or_unavailable_overrides_without_echoing_values() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        let working_directory = project_root.clone();
        let host_path = OsString::from(std::env::var("PATH").expect("host PATH"));
        let host_path_text = host_path.to_string_lossy();
        let empty_python = launch_env(&[
            ("PATH", host_path_text.as_ref()),
            ("BOSS_HARNESS_PYTHON", " "),
        ]);
        let error = build_harness_launch(
            &empty_python,
            project_root.clone(),
            working_directory.clone(),
        )
        .expect_err("empty interpreter override");
        assert_eq!(error, "Harness Python 解释器配置无效");
        assert!(!error.contains("BOSS_HARNESS_PYTHON"));

        let invalid_path = launch_env(&[
            ("PATH", host_path_text.as_ref()),
            ("BOSS_HARNESS_PYTHONPATH", "/path/that/does/not/exist"),
        ]);
        assert_eq!(
            build_harness_launch(
                &invalid_path,
                project_root.clone(),
                working_directory.clone()
            )
            .expect_err("missing module directory"),
            "Harness 模块目录不可用"
        );

        let invalid_interpreter = project_root.join("missing-python-interpreter");
        assert_eq!(
            resolved_interpreter(
                Some(invalid_interpreter.as_os_str()),
                &working_directory,
                &host_path
            )
            .expect_err("missing interpreter is rejected"),
            "Harness Python 解释器不可用"
        );
        #[cfg(unix)]
        assert_eq!(
            resolved_interpreter(
                Some(project_root.join("Cargo.toml").as_os_str()),
                &working_directory,
                &OsString::new()
            )
            .expect_err("non-executable interpreter is rejected"),
            "Harness Python 解释器不可用"
        );

        let missing_path = launch_env(&[]);
        assert_eq!(
            build_harness_launch(&missing_path, project_root, working_directory)
                .expect_err("missing PATH"),
            "Harness 启动环境不可用"
        );
    }

    #[test]
    fn harness_launch_resolves_relative_overrides_from_working_directory() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        let host_path = std::env::var("PATH").expect("host PATH");
        let source = launch_env(&[
            ("PATH", host_path.as_str()),
            ("BOSS_HARNESS_WORKSPACE", "harness"),
            ("BOSS_HARNESS_PYTHONPATH", "harness/src"),
        ]);
        let launch = build_harness_launch(&source, project_root.clone(), project_root.clone())
            .expect("relative overrides resolve");
        assert_eq!(launch.workspace, project_root.join("harness"));
        assert_eq!(
            launch.env.get(OsStr::new("PYTHONPATH")),
            Some(&OsString::from(project_root.join("harness/src")))
        );
    }

    #[test]
    fn bare_cli_binary_remains_a_path_command() {
        let working_directory = PathBuf::from("workspace");
        assert_eq!(
            resolve_configured_path(OsStr::new("boss"), &working_directory, true),
            OsString::from("boss")
        );
        assert_eq!(
            resolve_configured_path(OsStr::new("tools/boss"), &working_directory, true),
            working_directory.join("tools/boss").into_os_string()
        );
    }

    #[test]
    fn python_path_supports_multiple_existing_entries_and_rejects_missing_entries() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        let second_path = project_root.join("packages/protocol/src");
        let raw = std::env::join_paths([project_root.join("harness/src"), second_path.clone()])
            .expect("valid path list");
        let resolved = resolved_python_path(Some(&raw), &project_root, &project_root)
            .expect("all entries exist");
        let entries = std::env::split_paths(&resolved).collect::<Vec<_>>();
        assert_eq!(entries, vec![project_root.join("harness/src"), second_path]);

        let missing = std::env::join_paths([
            project_root.join("harness/src"),
            project_root.join("missing"),
        ])
        .expect("valid path list");
        assert_eq!(
            resolved_python_path(Some(&missing), &project_root, &project_root)
                .expect_err("missing entry is rejected"),
            "Harness 模块目录不可用"
        );
    }

    #[test]
    fn search_path_drops_empty_relative_and_working_directory_entries() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        #[cfg(unix)]
        let safe_path = PathBuf::from("/usr/bin");
        #[cfg(windows)]
        let safe_path = PathBuf::from(std::env::var_os("SystemRoot").expect("Windows system root"))
            .join("System32");
        let source = std::env::join_paths([
            PathBuf::new(),
            PathBuf::from("relative-bin"),
            project_root.clone(),
            safe_path,
        ])
        .expect("search path fixture");
        let resolved = resolved_search_path(&source, &project_root, &[&project_root])
            .expect("valid absolute path");
        let entries = std::env::split_paths(&resolved).collect::<Vec<_>>();
        assert!(entries.iter().all(|entry| entry.is_absolute()));
        assert!(entries.iter().all(|entry| entry != &project_root));
        assert!(
            !entries
                .iter()
                .any(|entry| entry == Path::new("relative-bin"))
        );
        assert!(!entries.iter().any(|entry| entry.as_os_str().is_empty()));
    }

    #[test]
    fn search_path_drops_project_workspace_and_descendants() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        let workspace = project_root.join("harness");
        #[cfg(unix)]
        let safe_path = PathBuf::from("/usr/bin");
        #[cfg(windows)]
        let safe_path = PathBuf::from(std::env::var_os("SystemRoot").expect("Windows system root"))
            .join("System32");
        let source = std::env::join_paths([
            project_root.clone(),
            workspace.clone(),
            workspace.join("bin"),
            safe_path.clone(),
        ])
        .expect("search path fixture");
        let resolved = resolved_search_path(&source, &project_root, &[&project_root, &workspace])
            .expect("safe path remains");
        assert_eq!(
            std::env::split_paths(&resolved).collect::<Vec<_>>(),
            vec![safe_path.canonicalize().expect("canonical safe path")]
        );
    }

    #[test]
    fn bare_interpreter_is_resolved_inside_sanitized_search_path() {
        let root =
            std::env::temp_dir().join(format!("boss-harness-path-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("temporary bin directory");
        let name = if cfg!(windows) {
            "python3.exe"
        } else {
            "python3"
        };
        let interpreter = root.join(name);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::write(&interpreter, "#!/bin/sh\nexit 0\n").expect("interpreter fixture");
            std::fs::set_permissions(&interpreter, std::fs::Permissions::from_mode(0o700))
                .expect("executable fixture");
        }
        #[cfg(windows)]
        std::fs::write(&interpreter, b"MZ").expect("interpreter fixture");
        let found = resolved_interpreter(Some(OsStr::new("python3")), &root, root.as_os_str())
            .expect("bare interpreter resolves in sanitized PATH");
        assert_eq!(
            found,
            interpreter
                .canonicalize()
                .expect("canonical interpreter")
                .into_os_string()
        );
        std::fs::remove_dir_all(root).expect("remove temporary bin directory");
    }

    #[cfg(windows)]
    #[test]
    fn bare_interpreter_supports_python_exe_and_python3_exe() {
        let root =
            std::env::temp_dir().join(format!("boss-harness-path-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("temporary bin directory");
        for executable_name in ["python.exe", "python3.exe"] {
            let interpreter = root.join(executable_name);
            std::fs::write(&interpreter, b"MZ").expect("interpreter fixture");
            let found = resolved_interpreter(Some(OsStr::new("python3")), &root, root.as_os_str())
                .expect("Windows interpreter resolves");
            assert_eq!(
                found,
                interpreter
                    .canonicalize()
                    .expect("canonical interpreter")
                    .into_os_string()
            );
            std::fs::remove_file(interpreter).expect("remove interpreter fixture");
        }
        std::fs::remove_dir_all(root).expect("remove temporary bin directory");
    }

    #[test]
    fn certificate_overrides_require_an_existing_file_or_directory() {
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("project root")
            .to_path_buf();
        for key in ["SSL_CERT_FILE", "CURL_CA_BUNDLE"] {
            assert!(
                resolved_certificate_path(OsStr::new("missing-ca-bundle.pem"), key, &project_root)
                    .is_none()
            );
            assert!(resolved_certificate_path(OsStr::new("."), key, &project_root).is_none());
        }
        assert!(
            resolved_certificate_path(
                OsStr::new("missing-ca-directory"),
                "SSL_CERT_DIR",
                &project_root
            )
            .is_none()
        );
        assert!(
            resolved_certificate_path(OsStr::new("Cargo.toml"), "SSL_CERT_DIR", &project_root)
                .is_none()
        );
        assert!(
            resolved_certificate_path(
                OsStr::new("native/desktop"),
                "REQUESTS_CA_BUNDLE",
                &project_root
            )
            .is_some()
        );
        let dirs = std::env::join_paths([
            project_root.join("native/desktop"),
            project_root.join("harness"),
        ])
        .expect("multiple CA directories");
        let resolved = resolved_certificate_path(&dirs, "SSL_CERT_DIR", &project_root)
            .expect("multiple CA directories resolve");
        assert_eq!(
            std::env::split_paths(&resolved).collect::<Vec<_>>(),
            vec![
                project_root.join("native/desktop"),
                project_root.join("harness")
            ]
        );
    }

    #[test]
    fn frame_reader_accepts_fragmented_json_lines() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let input = b"{\"jsonrpc\":\"2.0\",\"id\":1}\n";
        let fragments = input.chunks(4).collect::<Vec<_>>().concat();
        let (notification_sender, _notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        let reader =
            thread::spawn(move || read_frames(&fragments[..], sender, notification_sender));
        let frame = receiver.recv().expect("frame").expect("valid JSON");
        assert_eq!(frame["id"], 1);
        assert!(receiver.recv().expect("EOF event").is_err());
        reader.join().expect("reader thread");
    }

    #[test]
    fn frame_reader_rejects_oversized_input() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let input = vec![b'x'; MAX_FRAME_BYTES + 1];
        let (notification_sender, _notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        read_frames(&input[..], sender, notification_sender);
        let failure = receiver
            .recv()
            .expect("bounded-frame error")
            .expect_err("oversized frame");
        assert!(failure.contains("8 MiB"));
    }

    #[test]
    fn frame_reader_rejects_invalid_json() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, _notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        read_frames(&b"not-json\n"[..], sender, notification_sender);
        let failure = receiver
            .recv()
            .expect("JSON error")
            .expect_err("invalid frame");
        assert!(failure.contains("无效 JSON-RPC"));
    }

    #[test]
    fn frame_reader_rejects_truncated_final_frame() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, _notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        read_frames(
            &b"{\"jsonrpc\":\"2.0\",\"id\":1}"[..],
            sender,
            notification_sender,
        );
        let failure = receiver
            .recv()
            .expect("truncation error")
            .expect_err("partial frame");
        assert!(failure.contains("帧结束前关闭"));
    }

    #[test]
    fn frame_reader_routes_server_requests_without_killing_connection() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        let input = concat!(
            "{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"item/tool/requestApproval\",\"params\":{\"approvalId\":\"a1\"}}\n",
            "{\"jsonrpc\":\"2.0\",\"method\":\"thread/renamed\",\"params\":{\"threadId\":\"t1\"}}\n",
            "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"ok\":true}}\n"
        );
        let reader =
            thread::spawn(move || read_frames(input.as_bytes(), sender, notification_sender));
        let server_request = notifications.recv().expect("server request");
        assert!(is_server_request(&server_request));
        assert_eq!(server_request["method"], "item/tool/requestApproval");
        assert_eq!(
            notifications.recv().expect("notification")["method"],
            "thread/renamed"
        );
        let response = receiver.recv().expect("response").expect("valid response");
        assert_eq!(
            response_result(response, 1).expect("matched response")["ok"],
            true
        );
        assert!(receiver.recv().expect("EOF").is_err());
        reader.join().expect("reader thread");
    }

    #[test]
    fn frame_reader_still_kills_connection_on_malformed_server_request() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, _notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        read_frames(
            &b"{\"jsonrpc\":\"1.0\",\"id\":7,\"method\":\"item/tool/requestApproval\"}\n"[..],
            sender,
            notification_sender,
        );
        let failure = receiver
            .recv()
            .expect("error")
            .expect_err("malformed server request");
        assert!(failure.contains("无效 JSON-RPC"));
    }

    #[test]
    fn server_request_reply_is_bounded_and_echoes_id() {
        let frame = json!({"jsonrpc":"2.0","id":42,"method":"item/tool/requestApproval","params":{"approvalId":"a1"}});
        assert!(is_server_request(&frame));
        let reply = server_request_not_found_reply(&frame).expect("reply");
        assert_eq!(reply["jsonrpc"], "2.0");
        assert_eq!(reply["id"], 42);
        assert_eq!(reply["error"]["code"], -32601);
        assert_eq!(reply["error"]["message"], "Method not found");
        assert!(!is_server_request(
            &json!({"jsonrpc":"2.0","id":1,"result":{}})
        ));
        assert!(!is_server_request(
            &json!({"jsonrpc":"2.0","method":"thread/updated","params":{}})
        ));
        assert!(server_request_not_found_reply(&json!({"jsonrpc":"2.0","method":"x"})).is_none());
    }

    #[test]
    fn thread_list_projection_keeps_only_bounded_display_fields() {
        let response = json!({
            "threads":[{"id":"thread-1","title":"Backend role","cwd":"/private/path"}],
            "nextCursor":"cursor-1"
        });
        let page = parse_thread_list_page(&response).expect("valid thread list");
        assert_eq!(
            page.rows,
            vec![ThreadRow {
                id: "thread-1".into(),
                title: "Backend role".into()
            }]
        );
        assert_eq!(page.raw_count, 1);
        assert_eq!(page.next_cursor.as_deref(), Some("cursor-1"));
    }

    #[test]
    fn thread_list_projection_rejects_missing_or_oversized_fields() {
        assert!(parse_thread_list_page(&json!({})).is_err());
        assert!(parse_thread_list_page(&json!({"threads":[{"id":"","title":"title"}]})).is_err());
        assert!(
            parse_thread_list_page(&json!({
                "threads":[{"id":"thread-1","title":"x".repeat(501)}]
            }))
            .is_err()
        );
        assert!(
            parse_thread_list_page(
                &json!({"threads":vec![json!({"id":"thread-1","title":"title"}); 31]})
            )
            .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({"threads":[
                {"id":"thread-1","title":"one"}, {"id":"thread-1","title":"duplicate"}
            ]}))
            .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({"threads":[{"id":"thread\n1","title":"title"}]}))
                .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({
                "threads":[{"id":"thread-1","title":"bad\u{202e}title"}]
            }))
            .is_err()
        );
    }

    #[test]
    fn thread_list_rejects_invalid_cursor_and_empty_page_with_cursor() {
        assert!(
            parse_thread_list_page(&json!({
                "threads":[{"id":"thread-1","title":"title"}],
                "nextCursor":""
            }))
            .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({
                "threads":[{"id":"thread-1","title":"title"}],
                "nextCursor":7
            }))
            .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({
                "threads":[{"id":"thread-1","title":"title"}],
                "nextCursor":"x".repeat(MAX_CURSOR_CHARS + 1)
            }))
            .is_err()
        );
        assert!(
            parse_thread_list_page(&json!({
                "threads":[],
                "nextCursor":"cursor-1"
            }))
            .is_err()
        );
        let empty = parse_thread_list_page(&json!({"threads":[],"nextCursor":null}))
            .expect("empty final page");
        assert!(empty.rows.is_empty());
        assert_eq!(empty.next_cursor, None);
    }

    fn thread_list_with_first_page() -> ThreadList {
        let mut list = ThreadList::new(false);
        let page = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-1","title":"one"}],
            "nextCursor":"cursor-1"
        }))
        .expect("first page");
        replace_thread_rows(&mut list, page).expect("replace first page");
        list
    }

    #[test]
    fn thread_list_load_more_rejects_rapid_repeat_and_stale_cursor() {
        let mut list = thread_list_with_first_page();
        assert!(begin_load_more(&mut list, false, "cursor-1"));
        assert!(!begin_load_more(&mut list, false, "cursor-1"));
        assert!(list.loading_more);
        assert_eq!(list.pending_cursor.as_deref(), Some("cursor-1"));
        let mut other = thread_list_with_first_page();
        assert!(!begin_load_more(&mut other, true, "cursor-1"));
        assert!(!begin_load_more(&mut other, false, "cursor-2"));
        assert!(!other.loading_more);
        assert_eq!(other.pending_cursor, None);
    }

    #[test]
    fn thread_list_refresh_in_flight_rejects_load_more() {
        let mut list = thread_list_with_first_page();
        list.refreshing = true;
        assert!(!begin_load_more(&mut list, false, "cursor-1"));
        assert!(!list.loading_more);
        assert_eq!(list.pending_cursor, None);
        list.refreshing = false;
        assert!(begin_load_more(&mut list, false, "cursor-1"));
    }

    #[test]
    fn thread_list_append_rejects_duplicate_ids_cursor_loop_and_bad_empty_page() {
        let mut list = thread_list_with_first_page();
        assert!(begin_load_more(&mut list, false, "cursor-1"));
        let page = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-2","title":"two"}],
            "nextCursor":"cursor-2"
        }))
        .expect("second page");
        append_thread_rows(&mut list, false, "cursor-1", page).expect("append second page");
        assert_eq!(list.rows.len(), 2);
        assert_eq!(list.next_cursor.as_deref(), Some("cursor-2"));
        assert!(!list.loading_more);
        assert!(list.loaded_more);
        assert_eq!(list.pending_cursor, None);
        assert!(list.seen_cursors.contains("cursor-1"));
        assert!(list.seen_cursors.contains("cursor-2"));

        assert!(begin_load_more(&mut list, false, "cursor-2"));
        let duplicate = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-1","title":"duplicate"}],
            "nextCursor":"cursor-3"
        }))
        .expect("duplicate page");
        assert!(append_thread_rows(&mut list, false, "cursor-2", duplicate).is_err());
        assert_eq!(list.rows.len(), 2);
        assert_eq!(list.next_cursor.as_deref(), Some("cursor-2"));
        fail_threads_page(&mut list, "duplicate".into());

        assert!(begin_load_more(&mut list, false, "cursor-2"));
        let looped = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-3","title":"three"}],
            "nextCursor":"cursor-1"
        }))
        .expect("looped page");
        assert!(append_thread_rows(&mut list, false, "cursor-2", looped).is_err());
        assert_eq!(list.rows.len(), 2);
        fail_threads_page(&mut list, "loop".into());

        assert!(begin_load_more(&mut list, false, "cursor-2"));
        let bad_empty = ThreadPageRows {
            rows: Vec::new(),
            next_cursor: Some("cursor-3".into()),
            raw_count: 0,
        };
        assert!(append_thread_rows(&mut list, false, "cursor-2", bad_empty).is_err());
        assert_eq!(list.rows.len(), 2);
        fail_threads_page(&mut list, "empty".into());

        assert!(begin_load_more(&mut list, false, "cursor-2"));
        let final_page = ThreadPageRows {
            rows: Vec::new(),
            next_cursor: None,
            raw_count: 0,
        };
        append_thread_rows(&mut list, false, "cursor-2", final_page).expect("empty final page");
        assert_eq!(list.next_cursor, None);
        assert_eq!(list.rows.len(), 2);
    }

    #[test]
    fn thread_list_page_identity_mismatch_and_loaded_cap_are_rejected() {
        let mut list = thread_list_with_first_page();
        assert!(begin_load_more(&mut list, false, "cursor-1"));
        let page = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-2","title":"two"}],
            "nextCursor":null
        }))
        .expect("next page");
        assert!(append_thread_rows(&mut list, true, "cursor-1", page.clone()).is_err());
        assert!(append_thread_rows(&mut list, false, "cursor-other", page).is_err());
        assert_eq!(list.rows.len(), 1);
        assert_eq!(list.next_cursor.as_deref(), Some("cursor-1"));
        fail_threads_page(&mut list, "mismatch".into());

        let mut capped = ThreadList::new(false);
        capped.rows = (0..MAX_LOADED_THREADS)
            .map(|index| ThreadRow {
                id: format!("thread-{index}"),
                title: "title".into(),
            })
            .collect();
        capped.next_cursor = Some("cursor-1".into());
        assert!(!begin_load_more(&mut capped, false, "cursor-1"));
        capped.loading_more = true;
        capped.pending_cursor = Some("cursor-1".into());
        let overflow = ThreadPageRows {
            rows: vec![ThreadRow {
                id: "thread-overflow".into(),
                title: "overflow".into(),
            }],
            next_cursor: None,
            raw_count: 1,
        };
        assert!(append_thread_rows(&mut capped, false, "cursor-1", overflow).is_err());
        assert_eq!(capped.rows.len(), MAX_LOADED_THREADS);
    }

    #[test]
    fn thread_list_first_page_replace_resets_pagination_and_preserves_selection_by_id() {
        let mut list = thread_list_with_first_page();
        assert!(selection_in_list(Some("thread-1"), &list));
        assert!(!selection_in_list(Some("missing"), &list));
        assert!(selection_in_list(None, &list));
        let page = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-9","title":"nine"}],
            "nextCursor":null
        }))
        .expect("refresh page");
        apply_threads_first_page(&mut list, page).expect("replace page");
        assert_eq!(list.rows.len(), 1);
        assert_eq!(list.rows[0].id, "thread-9");
        assert_eq!(list.next_cursor, None);
        assert!(list.seen_cursors.is_empty());
        assert!(!list.loaded_more);
        assert!(selection_in_list(Some("thread-9"), &list));
        assert!(!selection_in_list(Some("thread-1"), &list));
    }

    #[test]
    fn thread_list_first_page_refresh_preserves_loaded_pages_and_selection() {
        let mut list = thread_list_with_first_page();
        assert!(begin_load_more(&mut list, false, "cursor-1"));
        let second = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-2","title":"two"}],
            "nextCursor":"cursor-2"
        }))
        .expect("second page");
        append_thread_rows(&mut list, false, "cursor-1", second).expect("append second page");
        assert!(selection_in_list(Some("thread-2"), &list));
        list.refreshing = true;
        let refresh = parse_thread_list_page(&json!({
            "threads":[{"id":"thread-1","title":"one refreshed"}],
            "nextCursor":"cursor-fresh"
        }))
        .expect("refresh page");
        apply_threads_first_page(&mut list, refresh).expect("refresh preserves loaded pages");
        assert_eq!(list.rows.len(), 2);
        assert_eq!(list.rows[1].id, "thread-2");
        assert_eq!(list.next_cursor.as_deref(), Some("cursor-2"));
        assert!(list.seen_cursors.contains("cursor-1"));
        assert!(list.loaded_more);
        assert!(!list.refreshing);
        assert!(selection_in_list(Some("thread-2"), &list));
        assert!(list.error.is_none());
    }

    #[test]
    fn thread_lists_keep_normal_and_archived_separate_and_cancel_stale_loads() {
        let mut lists = ThreadLists::new();
        let normal = parse_thread_list_page(&json!({
            "threads":[{"id":"normal-1","title":"normal"}],
            "nextCursor":"cursor-n"
        }))
        .expect("normal page");
        replace_thread_rows(lists.active_mut(), normal).expect("normal replace");
        lists.show_archived = true;
        assert!(lists.active().rows.is_empty());
        let archived = parse_thread_list_page(&json!({
            "threads":[{"id":"archived-1","title":"archived"}],
            "nextCursor":"cursor-a"
        }))
        .expect("archived page");
        replace_thread_rows(lists.active_mut(), archived).expect("archived replace");
        assert_eq!(lists.normal.rows[0].id, "normal-1");
        assert_eq!(lists.archived.rows[0].id, "archived-1");
        assert!(begin_load_more(lists.active_mut(), true, "cursor-a"));
        lists.active_mut().refreshing = true;
        lists.cancel_page_loads();
        assert!(!lists.archived.loading_more);
        assert!(!lists.archived.refreshing);
        assert_eq!(lists.archived.pending_cursor, None);
        assert_eq!(lists.archived.next_cursor.as_deref(), Some("cursor-a"));
        assert!(lists.contains_thread("normal-1"));
        assert!(lists.contains_thread("archived-1"));
        assert!(!lists.contains_thread("missing"));
    }

    #[test]
    fn layout_mode_switches_at_wide_breakpoint() {
        assert_eq!(layout_mode(560.0), LayoutMode::Narrow);
        assert_eq!(layout_mode(699.9), LayoutMode::Narrow);
        assert_eq!(layout_mode(700.0), LayoutMode::Wide);
        assert_eq!(layout_mode(920.0), LayoutMode::Wide);
    }

    #[test]
    fn display_text_rejects_controls_and_direction_overrides() {
        assert!(valid_display_text("Backend", 200, false));
        assert!(!valid_display_text("Backend\nRole", 200, false));
        for control in [
            '\u{061c}', '\u{200e}', '\u{200f}', '\u{202a}', '\u{202e}', '\u{2066}', '\u{2069}',
            '\u{206a}', '\u{206f}',
        ] {
            assert!(!valid_display_text(
                &format!("Backend{control}Role"),
                200,
                false
            ));
        }
        assert!(!valid_display_text("", 200, false));
        assert!(valid_display_text("", 200, true));
    }

    #[test]
    fn turn_start_events_are_bound_to_generation_and_request() {
        assert!(accepts_event(3, 3, 7, 7));
        assert!(!accepts_event(2, 3, 7, 7));
        assert!(!accepts_event(3, 3, 6, 7));
    }

    #[test]
    fn turn_interrupt_events_are_bound_to_generation_and_request() {
        assert!(accepts_event(4, 4, 9, 9));
        assert!(!accepts_event(3, 4, 9, 9));
        assert!(!accepts_event(4, 4, 8, 9));
    }

    #[test]
    fn running_turn_blocks_composer_send() {
        let mut turn_states = HashMap::new();
        let running_event = parse_turn_status_notification(&json!({
            "jsonrpc":"2.0",
            "method":"turn/started",
            "params":{"threadId":"t1","turnId":"r1"}
        }))
        .expect("valid turn/started notification");
        apply_turn_status(&mut turn_states, running_event);
        let running = turn_states
            .get("t1")
            .is_some_and(|state| state.status == TurnStatus::Running);
        assert!(running);
        let completed_event = parse_turn_status_notification(&json!({
            "jsonrpc":"2.0",
            "method":"turn/completed",
            "params":{"threadId":"t1","turnId":"r1","status":"completed"}
        }))
        .expect("valid turn/completed notification");
        apply_turn_status(&mut turn_states, completed_event);
        assert!(
            !turn_states
                .get("t1")
                .is_some_and(|state| state.status == TurnStatus::Running)
        );
    }

    #[test]
    fn stale_connection_or_request_events_are_rejected() {
        assert!(accepts_event(4, 4, 9, 9));
        assert!(!accepts_event(3, 4, 9, 9));
        assert!(!accepts_event(4, 4, 8, 9));
    }

    #[test]
    fn response_router_rejects_notifications_and_other_request_ids() {
        assert!(response_result(json!({"jsonrpc":"2.0","method":"item/created"}), 1).is_err());
        assert!(response_result(json!({"jsonrpc":"2.0","id":2,"result":{}}), 1).is_err());
        assert_eq!(
            response_result(json!({"jsonrpc":"2.0","id":1,"result":{"ok":true}}), 1).unwrap()["ok"],
            true
        );
        assert!(
            response_result(
                json!({"jsonrpc":"2.0","id":1,"result":null,"error":{"code":-1}}),
                1
            )
            .is_err()
        );
    }

    #[test]
    fn frame_reader_routes_interleaved_notifications_without_consuming_response() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, notifications) = mpsc::sync_channel(NOTIFICATION_QUEUE_CAPACITY);
        let input = concat!(
            "{\"jsonrpc\":\"2.0\",\"method\":\"thread/renamed\",\"params\":{\"threadId\":\"t1\"}}\n",
            "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"ok\":true}}\n",
            "{\"jsonrpc\":\"2.0\",\"method\":\"thread/archived\",\"params\":{\"threadId\":\"t2\"}}\n"
        );
        let reader =
            thread::spawn(move || read_frames(input.as_bytes(), sender, notification_sender));
        let response = receiver.recv().expect("response").expect("valid response");
        assert_eq!(
            response_result(response, 1).expect("matched response")["ok"],
            true
        );
        assert_eq!(
            notifications.recv().expect("notification")["method"],
            "thread/renamed"
        );
        assert_eq!(
            notifications.recv().expect("notification")["method"],
            "thread/archived"
        );
        assert!(receiver.recv().expect("EOF").is_err());
        reader.join().expect("reader thread");
    }

    #[test]
    fn frame_reader_applies_backpressure_to_bounded_notification_queue() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let (notification_sender, notifications) = mpsc::sync_channel(1);
        let input = concat!(
            "{\"jsonrpc\":\"2.0\",\"method\":\"thread/renamed\",\"params\":{}}\n",
            "{\"jsonrpc\":\"2.0\",\"method\":\"thread/archived\",\"params\":{}}\n"
        );
        let reader =
            thread::spawn(move || read_frames(input.as_bytes(), sender, notification_sender));
        assert_eq!(
            notifications.recv().expect("first notification")["method"],
            "thread/renamed"
        );
        assert_eq!(
            notifications.recv().expect("second notification")["method"],
            "thread/archived"
        );
        assert!(receiver.recv().expect("EOF").is_err());
        reader.join().expect("reader thread");
    }

    #[test]
    fn thread_read_projection_is_bounded_and_ignores_sensitive_fields() {
        let response = json!({
            "thread": {"id":"thread-1","title":"Backend role","cwd":"/private"},
            "items": [{"id":"item-1","threadId":"thread-1","kind":"userMessage","text":"hello","toolArguments":{"secret":"hidden"}}]
        });
        let detail = parse_thread_detail(&response, "thread-1").expect("valid detail");
        assert_eq!(detail.title, "Backend role");
        assert_eq!(detail.items[0].text, "hello");
        assert!(parse_thread_detail(&response, "thread-2").is_err());
        let wrong_item = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": [{"threadId":"thread-2","kind":"userMessage","text":"wrong"}]
        });
        assert!(parse_thread_detail(&wrong_item, "thread-1").is_err());
        let wrong_tail = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": [
                {"threadId":"thread-1","kind":"userMessage","text":"first"},
                {"threadId":"thread-2","kind":"userMessage","text":"wrong tail"}
            ]
        });
        assert!(parse_thread_detail(&wrong_tail, "thread-1").is_err());
        let oversized = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": [{"threadId":"thread-1","kind":"userMessage","text":"x".repeat(1024 * 1024)}]
        });
        assert!(parse_thread_detail(&oversized, "thread-1").is_err());
    }

    #[test]
    fn thread_read_projection_limits_item_count_and_text() {
        let items = (0..MAX_DETAIL_ITEMS + 1)
            .map(|index| {
                json!({
                    "threadId":"thread-1","kind":"agentMessage","text":format!("message {index}")
                })
            })
            .collect::<Vec<_>>();
        let response = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": items
        });
        let detail = parse_thread_detail(&response, "thread-1").expect("bounded detail");
        assert!(detail.truncated);
        assert_eq!(detail.items.len(), MAX_DETAIL_ITEMS);
        assert!(
            detail
                .items
                .iter()
                .all(|item| item.text.chars().count() <= MAX_DETAIL_ITEM_CHARS)
        );
        let long_item = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": [{"threadId":"thread-1","kind":"agentMessage","text":"x".repeat(MAX_DETAIL_ITEM_CHARS + 10)}]
        });
        let detail = parse_thread_detail(&long_item, "thread-1").expect("truncated detail");
        assert!(detail.truncated);
        assert_eq!(detail.items[0].text.chars().count(), MAX_DETAIL_ITEM_CHARS);
    }

    #[test]
    fn snapshot_header_requires_empty_items_and_bounded_metadata() {
        let response = json!({
            "thread": {"id":"thread-1","title":"title"},
            "items": [],
            "snapshotId":"0123456789abcdef0123456789abcdef",
            "itemCount":2
        });
        let header = parse_snapshot_header(&response, "thread-1").expect("valid snapshot header");
        assert_eq!(header.1, "0123456789abcdef0123456789abcdef");
        assert_eq!(header.2, 2);
        assert!(
            parse_snapshot_header(
                &json!({
                    "thread":{"id":"thread-1","title":"title"}, "items":[],
                    "snapshotId":"bad", "itemCount":2
                }),
                "thread-1"
            )
            .is_err()
        );
        assert!(
            parse_snapshot_header(
                &json!({
                    "thread":{"id":"thread-1","title":"title"}, "items":[{"id":"x"}],
                    "snapshotId":"0123456789abcdef0123456789abcdef", "itemCount":2
                }),
                "thread-1"
            )
            .is_err()
        );
    }

    #[test]
    fn paged_items_require_identity_and_preserve_cursor() {
        let response = json!({
            "items":[{"id":"item-1","threadId":"thread-1","kind":"userMessage","text":"hello"}],
            "nextCursor":"cursor-1"
        });
        let page = parse_thread_page(&response, "thread-1").expect("valid page");
        assert_eq!(page.items[0].id, "item-1");
        assert_eq!(page.next_cursor.as_deref(), Some("cursor-1"));
        assert!(parse_thread_page(&json!({
            "items":[{"id":"item-1","threadId":"thread-2","kind":"userMessage","text":"bad"}],
            "nextCursor":null
        }), "thread-1").is_err());
        assert!(parse_thread_page(&json!({
            "items":[{"id":"item-1","threadId":"thread-1","kind":"userMessage","text":"a"},
                      {"id":"item-1","threadId":"thread-1","kind":"userMessage","text":"b"}],
            "nextCursor":null
        }), "thread-1").is_err());
    }

    #[test]
    fn page_append_rejects_count_mismatch_and_duplicate_ids() {
        let mut detail = ThreadDetail {
            id: "thread-1".into(),
            title: "title".into(),
            provider: None,
            model: None,
            items: vec![],
            truncated: false,
            snapshot_id: "0123456789abcdef0123456789abcdef".into(),
            item_count: 2,
            loaded_item_count: 0,
            next_cursor: None,
            seen_item_ids: std::collections::HashSet::new(),
            seen_cursors: std::collections::HashSet::new(),
        };
        let page = parse_thread_page(
            &json!({
                "items":[{"id":"item-1","threadId":"thread-1","kind":"userMessage","text":"a"}],
                "nextCursor":"cursor-1"
            }),
            "thread-1",
        )
        .expect("first page");
        append_thread_page(&mut detail, page).expect("append first page");
        assert_eq!(detail.loaded_item_count, 1);
        let duplicate = ThreadPage {
            items: vec![DetailItem {
                id: "item-1".into(),
                label: "用户".into(),
                text: "a".into(),
                thinking: String::new(),
                result_ref: None,
                text_ref: None,
                thinking_ref: None,
            }],
            next_cursor: None,
            raw_count: 1,
        };
        assert!(append_thread_page(&mut detail, duplicate).is_err());
    }

    #[test]
    fn notification_parser_accepts_only_known_thread_notifications() {
        assert!(
            is_thread_notification(&json!({"jsonrpc":"2.0","method":"thread/created","params":{}}))
                .unwrap()
        );
        assert!(
            !is_thread_notification(&json!({"jsonrpc":"2.0","method":"item/created","params":{}}))
                .unwrap()
        );
        assert!(
            is_thread_notification(
                &json!({"jsonrpc":"2.0","id":1,"method":"thread/created","params":{}})
            )
            .is_err()
        );
    }

    #[test]
    fn approval_notifications_require_object_params() {
        assert!(
            is_thread_notification(&json!({
                "jsonrpc":"2.0",
                "method":"approval/requested",
                "params":{"approvalId":"a1"}
            }))
            .unwrap()
        );
        assert!(
            is_thread_notification(&json!({
                "jsonrpc":"2.0",
                "method":"approval/decided",
                "params":{"approval":{"approvalId":"a1"}}
            }))
            .unwrap()
        );
        assert!(
            !is_thread_notification(&json!({"jsonrpc":"2.0","method":"approval/requested"}))
                .unwrap()
        );
        assert!(
            !is_thread_notification(&json!({
                "jsonrpc":"2.0",
                "method":"approval/requested",
                "params":"nope"
            }))
            .unwrap()
        );
    }

    #[test]
    fn model_updated_notifications_require_object_params_and_ignore_malformed() {
        assert!(
            is_thread_notification(&json!({
                "jsonrpc":"2.0",
                "method":"thread/model/updated",
                "params":{"threadId":"t1","provider":"openai","model":"gpt-5"}
            }))
            .unwrap()
        );
        assert!(
            !is_thread_notification(&json!({"jsonrpc":"2.0","method":"thread/model/updated"}))
                .unwrap()
        );
        assert!(
            !is_thread_notification(&json!({
                "jsonrpc":"2.0",
                "method":"thread/model/updated",
                "params":"nope"
            }))
            .unwrap()
        );
        assert!(
            parse_thread_model_updated(&json!({
                "params":{"threadId":"t1","provider":"openai","model":"gpt-5"}
            })) == Some(("t1".into(), "openai".into(), "gpt-5".into()))
        );
        assert!(
            parse_thread_model_updated(&json!({
                "params":{"threadId":"t1","provider":"bad provider","model":"gpt-5"}
            }))
            .is_none()
        );
        assert!(parse_thread_model_updated(&json!({"params":{}})).is_none());
    }
}

fn task_check_display(value: &str) -> String {
    value
        .chars()
        .filter(|character| {
            !character.is_control()
                && !matches!(
                    character,
                    '\u{061c}'
                        | '\u{200e}'
                        | '\u{200f}'
                        | '\u{202a}'..='\u{202e}'
                        | '\u{2066}'..='\u{206f}'
                )
        })
        .collect()
}

fn task_check_status_label(status: &str, kind: TaskKind) -> String {
    if status == "cancelled" && kind == TaskKind::Queue {
        return "已撤回".to_owned();
    }
    let label = match status {
        "running" => "运行中",
        "completed" => "已完成",
        "interrupted" => "已中断",
        "blocked" => "已阻断",
        "error" => "已失败",
        "queued" => "排队中",
        "delivering" => "正在投递",
        "delivered" => "已投递",
        "paused" => "已暂停",
        "cancelled" => "已取消",
        "failed" => "已失败",
        "conflict" => "记录冲突",
        "unknown" => "未知",
        _ => return format!("「{}」", task_check_display(status)),
    };
    label.to_owned()
}

fn task_check_ownership_label(ownership: &str) -> &'static str {
    match ownership {
        "root" => "根任务",
        "resolved" => "已解析",
        "unassigned" => "未分配",
        "unresolved" => "未解析",
        "conflict" => "冲突",
        "independent" => "独立",
        _ => "未知",
    }
}

fn task_check_recovery_label(policy: &str) -> &'static str {
    match policy {
        "process_owned" => "当前进程持有；退出后不自动重放",
        "manual_review" => "人工复核；不自动恢复",
        "queue_pending" => "队列待投递",
        "closed" => "已关闭；无需恢复",
        _ => "未知",
    }
}

fn task_check_relation_label(relation: &str) -> &'static str {
    match relation {
        "input_queue" => "来源队列",
        "steering_input" => "转向输入",
        "queue_candidate" => "候选队列",
        "delivered_as" => "已投递为",
        "targets" => "指向",
        "turn_candidate" => "候选回合",
        "summary_child" => "摘要子任务",
        "summary_candidate" => "候选摘要",
        "owner_turn" => "归属回合",
        _ => "未知",
    }
}

fn task_check_phase_label(name: &str) -> &'static str {
    match name {
        "admission" => "准入",
        "prepare" => "准备",
        "model_request" => "模型请求",
        "tool_execution" => "工具执行",
        "finish" => "收尾",
        _ => "未知",
    }
}

fn task_check_phase_status_label(status: &str) -> &'static str {
    match status {
        "running" => "运行中",
        "completed" => "已完成",
        "interrupted" => "已中断",
        "blocked" => "已阻断",
        "error" => "已失败",
        _ => "未知",
    }
}

fn render_compaction_job_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    job_id: &mut String,
    state: &CompactionJobState,
    abort_requested: &mut bool,
) -> bool {
    ui.text("摘要任务（手动摘要可取消，取消前会二次确认）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后读取摘要任务");
        return false;
    }
    ui.text_input(job_id).placeholder("摘要任务标识");
    let valid = valid_job_id(job_id);
    if !job_id.is_empty() && !valid {
        ui.text("标识需为 1 到 128 个字母、数字、下划线或连字符。");
    }
    let busy = matches!(state, CompactionJobState::Loading);
    let mut submit = false;
    if ui
        .button("读取摘要任务")
        .loading(busy)
        .disabled(busy || !valid)
        .clicked()
        && !busy
        && valid
    {
        submit = true;
    }
    match state {
        CompactionJobState::Idle => {}
        CompactionJobState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取摘要任务…");
            });
        }
        CompactionJobState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("摘要任务读取失败");
        }
        CompactionJobState::Loaded(job) => {
            let status = match job.status {
                "running" => "运行中",
                "completed" => "已完成",
                "failed" => "失败",
                "cancelled" => "已取消",
                other => other,
            };
            ui.text(format!(
                "状态：{} · 截止回合：{}",
                status,
                task_check_display(&job.through_turn_id)
            ));
            if let Some(reason) = job.reason {
                let label = match reason {
                    "threshold" => "达到阈值",
                    "budget" => "预算",
                    "overflow" => "溢出",
                    other => other,
                };
                ui.text(format!("触发原因：{label}"));
            }
            if let Some(turn_id) = &job.turn_id {
                ui.text(format!("回合：{}", task_check_display(turn_id)));
            }
            if job.summary_model.is_some()
                || job.summary_provider.is_some()
                || job.summary_effort.is_some()
            {
                ui.text(format!(
                    "摘要模型：{} · 线路：{} · 档位：{}",
                    job.summary_model
                        .as_deref()
                        .map(task_check_display)
                        .unwrap_or_else(|| "未报告".to_owned()),
                    job.summary_provider
                        .as_deref()
                        .map(task_check_display)
                        .unwrap_or_else(|| "未报告".to_owned()),
                    job.summary_effort
                        .as_deref()
                        .map(task_check_display)
                        .unwrap_or_else(|| "未报告".to_owned()),
                ));
            }
            if job.model_request_count.is_some()
                || job.processed_characters.is_some()
                || job.total_characters.is_some()
            {
                ui.text(format!(
                    "模型请求：{} · 字符进度：{}/{}",
                    job.model_request_count
                        .map(|value| value.to_string())
                        .unwrap_or_else(|| "未报告".to_owned()),
                    job.processed_characters
                        .map(|value| value.to_string())
                        .unwrap_or_else(|| "未报告".to_owned()),
                    job.total_characters
                        .map(|value| value.to_string())
                        .unwrap_or_else(|| "未报告".to_owned()),
                ));
            }
            if job.retained_item_count.is_some() || job.estimated_retained_tokens.is_some() {
                ui.text(format!(
                    "保留条目：{} · 估算保留 token：{}",
                    job.retained_item_count
                        .map(|value| value.to_string())
                        .unwrap_or_else(|| "未报告".to_owned()),
                    job.estimated_retained_tokens
                        .map(|value| value.to_string())
                        .unwrap_or_else(|| "未报告".to_owned()),
                ));
            }
            if let Some(item_id) = &job.first_kept_item_id {
                ui.text(format!("首条保留项：{}", task_check_display(item_id)));
            }
            if job.request_rejected == Some(true) {
                ui.text("内核标记：摘要请求被拒绝");
            }
            if let Some(count) = job.abandoned_turn_count {
                ui.text(format!("被放弃回合数：{count}"));
            }
            if let Some(code) = &job.code {
                ui.text(format!("失败码：{}", task_check_display(code)));
            }
            if let Some(message) = &job.message {
                ui.alert(task_check_display(message).as_str())
                    .title("内核说明");
            }
            if job.status == "running" && job.reason.is_none() {
                if ui
                    .button("取消摘要")
                    .aria_label("取消运行中的手动摘要")
                    .danger()
                    .clicked()
                {
                    *abort_requested = true;
                }
            }
        }
    }
    submit
}

fn render_recovery_panel(
    ui: &mut Ui<'_>,
    state: &RecoveryState,
    message: Option<&str>,
    refresh: &mut bool,
    open_thread: &mut Option<String>,
) {
    let busy = matches!(state, RecoveryState::Loading);
    if ui
        .button("刷新恢复清单")
        .aria_label("刷新恢复清单")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    if let Some(message) = message {
        ui.alert(message).danger().title("无法打开会话");
    }
    match state {
        RecoveryState::Idle => {
            ui.text("读取上次退出中断的会话清单");
        }
        RecoveryState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取恢复清单…");
            });
        }
        RecoveryState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取恢复清单失败");
        }
        RecoveryState::Loaded(view) => {
            if view.unstable {
                ui.text("本次启动处于崩溃—续跑风险，请核对下列会话后再决定是否续接。");
            }
            if !view.warning.is_empty() {
                ui.text(view.warning.as_str());
            }
            let total = view.candidates.len() as u64 + view.truncated_count;
            if total == 0 {
                ui.text("没有待确认的会话");
            } else {
                ui.text(format!("有 {total} 个会话因上次退出中断"));
            }
            if view.truncated {
                ui.text(format!("仅列出前 {} 个", view.candidates.len()));
            }
            for candidate in &view.candidates {
                ui.row().gap(8).items_center().children(|ui| {
                    ui.text(candidate_display_title(candidate));
                    if let Some(code) = candidate_reason_code(candidate) {
                        ui.text(code);
                    }
                    if ui
                        .button("查看")
                        .aria_label(format!("查看会话 {}", candidate.thread_id))
                        .clicked()
                    {
                        *open_thread = Some(candidate.thread_id.clone());
                    }
                });
            }
        }
    }
}

fn render_runtime_resources_panel(
    ui: &mut Ui<'_>,
    state: &RuntimeResourcesState,
    refresh: &mut bool,
) {
    let busy = matches!(state, RuntimeResourcesState::Loading);
    if ui
        .button("刷新运行资源")
        .aria_label("刷新运行资源")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    match state {
        RuntimeResourcesState::Idle => {
            ui.text("尚未读取运行资源。");
        }
        RuntimeResourcesState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取运行资源…");
            });
        }
        RuntimeResourcesState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取运行资源失败");
        }
        RuntimeResourcesState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                ui.row().gap(16).children(|ui| {
                    ui.text(format!(
                        "并发业务回合：{} / {}",
                        view.active_turn_count, view.turn_capacity
                    ));
                    ui.text(format!(
                        "保留回合：{} / {}",
                        view.retained_turn_count, view.max_retained_turns
                    ));
                    ui.text(if view.owners_truncated {
                        format!(
                            "运行中 owner：{}（可见 {}）",
                            view.owner_count,
                            view.owners.len()
                        )
                    } else {
                        format!("运行中 owner：{}", view.owner_count)
                    });
                    ui.text(if view.waiters_truncated {
                        format!(
                            "容量等待：{}（可见 {}）",
                            view.waiter_count,
                            view.waiters.len()
                        )
                    } else {
                        format!("容量等待：{}", view.waiter_count)
                    });
                });
                ui.separator();
                if view.owners.is_empty() {
                    ui.text("当前没有运行中或收尾中的回合与摘要任务。");
                } else {
                    for owner in &view.owners {
                        ui.key(format!("{}:{}", owner.kind, owner.id), |ui| {
                            ui.text(format!(
                                "{} · {}",
                                owner_kind_label(&owner.kind),
                                short_id(&owner.id)
                            ));
                            ui.text(format!(
                                "会话 {} · {} · 已运行 {}",
                                short_id(&owner.thread_id),
                                owner_state_label(&owner.state),
                                duration_text(owner.age_seconds())
                            ));
                            let flags = [
                                owner.cancel_requested.then_some("已请求取消"),
                                owner.abort_pending.then_some("中止待完成"),
                            ]
                            .into_iter()
                            .flatten()
                            .collect::<Vec<_>>()
                            .join(" · ");
                            if !flags.is_empty() {
                                ui.text(flags);
                            }
                            let phase = [
                                owner.phase.as_deref().map(resources_phase_label),
                                owner
                                    .phase_status
                                    .as_deref()
                                    .map(resources_phase_status_label),
                            ]
                            .into_iter()
                            .flatten()
                            .collect::<Vec<_>>()
                            .join(" · ");
                            if !phase.is_empty() {
                                ui.text(phase);
                            }
                        });
                    }
                    if view.owners_truncated {
                        ui.text(format!(
                            "明细已按内核上限截断，仅显示 {} 项。",
                            view.owners.len()
                        ));
                    }
                }
                ui.separator();
                if view.waiters.is_empty() {
                    ui.text("当前没有等待业务回合容量的会话。");
                } else {
                    for waiter in &view.waiters {
                        ui.key(
                            format!("waiter:{}:{}", waiter.thread_id, waiter.position),
                            |ui| {
                                ui.text(format!(
                                    "第 {} 位 · 会话 {}",
                                    waiter.position,
                                    short_id(&waiter.thread_id)
                                ));
                                ui.text(format!(
                                    "已等待 {}",
                                    duration_text(waiter.waiting_seconds())
                                ));
                            },
                        );
                    }
                    if view.waiters_truncated {
                        ui.text(format!(
                            "等待明细已按内核上限截断，仅显示 {} 项。",
                            view.waiters.len()
                        ));
                    }
                }
            });
        }
    }
}

fn render_leaf_state_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    supported: bool,
    state: &LeafStateState,
    refresh: &mut bool,
) {
    ui.text("分支位置（只读，不切换分支位置）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后查看分支位置。");
        return;
    }
    if !supported {
        ui.text(leaf_state::LEAF_UNSUPPORTED);
        return;
    }
    let busy = matches!(state, LeafStateState::Loading);
    if ui
        .button("刷新分支位置")
        .aria_label("刷新分支位置")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    match state {
        LeafStateState::Idle => {
            ui.text("尚未读取分支位置。");
        }
        LeafStateState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取分支位置…");
            });
        }
        LeafStateState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取分支位置失败");
        }
        LeafStateState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                ui.text(if view.branched {
                    "已切换过分支位置"
                } else {
                    "未切换过分支位置"
                });
                ui.text(match &view.leaf_turn_id {
                    Some(turn_id) => format!("当前回合：{turn_id}"),
                    None => "当前回合：会话开头".to_owned(),
                });
                ui.text(if view.active_turn_ids_truncated {
                    format!(
                        "当前分支回合：{}（可见最近 {} 个）",
                        view.active_turn_count,
                        view.active_turn_ids.len()
                    )
                } else {
                    format!("当前分支回合：{}", view.active_turn_count)
                });
                for (index, turn_id) in view.active_turn_ids.iter().enumerate() {
                    let marker = if view.leaf_turn_id.as_deref() == Some(turn_id.as_str()) {
                        " · 当前位置"
                    } else {
                        ""
                    };
                    ui.key(format!("leaf-turn-{index}-{turn_id}"), |ui| {
                        ui.text(format!("{turn_id}{marker}"));
                    });
                }
                if view.active_turn_ids_truncated {
                    ui.text(format!(
                        "仅列出最近 {} 个回合，共 {} 个。",
                        view.active_turn_ids.len(),
                        view.active_turn_count
                    ));
                }
            });
        }
    }
}

fn render_branch_endpoints_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    supported: bool,
    state: &BranchEndpointsState,
    refresh: &mut bool,
) {
    ui.text("分支端点（只读，不切换分支位置）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后查看分支端点。");
        return;
    }
    if !supported {
        ui.text(branch_endpoints::BRANCHES_UNSUPPORTED);
        return;
    }
    let busy = matches!(state, BranchEndpointsState::Loading);
    if ui
        .button("刷新分支端点")
        .aria_label("刷新分支端点")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    match state {
        BranchEndpointsState::Idle => {
            ui.text("尚未读取分支端点。");
        }
        BranchEndpointsState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取分支端点…");
            });
        }
        BranchEndpointsState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取分支端点失败");
        }
        BranchEndpointsState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                ui.text(if view.branched {
                    "已切换过分支位置"
                } else {
                    "未切换过分支位置"
                });
                ui.text(match &view.leaf_turn_id {
                    Some(turn_id) => format!("当前回合：{turn_id}"),
                    None => "当前回合：会话开头".to_owned(),
                });
                ui.text(format!("回合总数：{}", view.turn_count));
                ui.text(if view.truncated {
                    format!("分支端点：{} 个（仅显示前若干页）", view.endpoints.len())
                } else {
                    format!("分支端点：{} 个", view.endpoints.len())
                });
                if view.endpoints.is_empty() {
                    ui.text("没有分支端点");
                }
                for endpoint in &view.endpoints {
                    ui.key(format!("branch-endpoint-{}", endpoint.turn_id), |ui| {
                        ui.text(format!(
                            "{} · {} · 深度 {}",
                            endpoint.turn_id,
                            branch_status_label(endpoint.status.as_deref()),
                            endpoint.depth
                        ));
                        ui.text(format!("分支起点：{}", endpoint.branch_turn_id));
                        if let Some(fork_turn_id) = &endpoint.fork_turn_id {
                            ui.text(format!("分叉自：{fork_turn_id}"));
                        }
                        if let Some(preview) = &endpoint.branch_input_preview {
                            ui.text(format!("分支起点预览：{preview}"));
                        }
                        if let Some(preview) = &endpoint.input_preview {
                            ui.text(format!("当前输入预览：{preview}"));
                        }
                        let mut markers = Vec::new();
                        if endpoint.contains_leaf {
                            markers.push("位于当前分支");
                        }
                        if endpoint.is_leaf {
                            markers.push("当前位置");
                        }
                        if endpoint.selectable {
                            markers.push("可切换");
                        }
                        if !markers.is_empty() {
                            ui.text(markers.join(" · "));
                        }
                    });
                }
            });
        }
    }
}

fn render_turn_read_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    turn_id: &mut String,
    state: &TurnReadState,
) -> bool {
    ui.text("回合读取（只读，不恢复、不重放、不编辑）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后读取回合");
        return false;
    }
    ui.text_input(turn_id).placeholder("回合标识");
    let valid = valid_turn_id(turn_id);
    if !turn_id.is_empty() && !valid {
        ui.text("回合标识需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。");
    }
    let busy = matches!(state, TurnReadState::Loading);
    let mut submit = false;
    if ui
        .button("读取回合")
        .loading(busy)
        .disabled(busy || !valid)
        .clicked()
        && !busy
        && valid
    {
        submit = true;
    }
    match state {
        TurnReadState::Idle => {}
        TurnReadState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取回合…");
            });
        }
        TurnReadState::Failed(message) => {
            ui.alert(message.as_str()).danger().title("回合读取失败");
        }
        TurnReadState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(8).children(|ui| {
                ui.text(format!("回合 {} · {}", view.turn_id, view.status));
                if let Some(model) = &view.model {
                    ui.text(format!("模型：{model}"));
                }
                let completed = view.completed_at.as_deref().unwrap_or("未完成");
                ui.text(format!(
                    "开始 {} · 更新 {} · 完成 {}",
                    view.started_at, view.updated_at, completed
                ));
                ui.text(format!("条目：{} 个", view.item_count));
                for item in &view.items {
                    ui.key(format!("turn-item-{}", item.id), |ui| {
                        ui.text(format!("{} · {}", item.label, item.id));
                        if !item.text.is_empty() {
                            let suffix = if item.text_truncated {
                                "（已截断）"
                            } else {
                                ""
                            };
                            ui.text(format!("{}{}", item.text, suffix));
                        }
                        if !item.thinking.is_empty() {
                            let suffix = if item.thinking_truncated {
                                "（已截断）"
                            } else {
                                ""
                            };
                            ui.text(format!("思考：{}{}", item.thinking, suffix));
                        }
                        if let Some(chars) = item.text_ref_chars {
                            ui.text(format!(
                                "正文引用：{chars} 字符（分段内容请用会话内容查看）"
                            ));
                        }
                        if let Some(chars) = item.thinking_ref_chars {
                            ui.text(format!("思考引用：{chars} 字符"));
                        }
                        if let Some(chars) = item.result_ref_chars {
                            ui.text(format!("结果引用：{chars} 字符"));
                        }
                    });
                }
            });
        }
    }
    submit
}

fn render_continuation_precheck_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    source_turn_id: &mut String,
    state: &ContinuationPrecheckState,
) -> bool {
    ui.text("续接预检（只读，不续接、不恢复、不重放）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后预检来源回合");
        return false;
    }
    ui.text_input(source_turn_id).placeholder("来源回合标识");
    let valid = valid_source_turn_id(source_turn_id);
    if !source_turn_id.is_empty() && !valid {
        ui.text(
            "来源回合标识需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。",
        );
    }
    let busy = matches!(state, ContinuationPrecheckState::Loading);
    let mut submit = false;
    if ui
        .button("预检续接")
        .loading(busy)
        .disabled(busy || !valid)
        .clicked()
        && !busy
        && valid
    {
        submit = true;
    }
    match state {
        ContinuationPrecheckState::Idle => {}
        ContinuationPrecheckState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在预检续接…");
            });
        }
        ContinuationPrecheckState::Failed(message) => {
            ui.alert(message.as_str()).danger().title("续接预检失败");
        }
        ContinuationPrecheckState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(8).children(|ui| {
                ui.text(format!(
                    "来源回合 {} · {}",
                    view.source_turn_id,
                    if view.eligible {
                        "可续接"
                    } else {
                        "不可续接"
                    }
                ));
                if !view.warning.is_empty() {
                    ui.text(format!("警告：{}", view.warning));
                }
                if let Some(boundary) = view.boundary {
                    ui.text(format!("检查点边界：{boundary}"));
                }
                if let Some(count) = view.completed_tool_calls {
                    ui.text(format!("已完成工具调用：{count} 次"));
                }
                if let Some(code) = &view.reason_code {
                    ui.text(format!("原因码：{code}"));
                }
                if let Some(reason) = &view.reason {
                    ui.text(format!("原因：{reason}"));
                }
            });
        }
    }
    submit
}

fn render_request_snapshots_panel(
    ui: &mut Ui<'_>,
    state: &RequestSnapshotsState,
    refresh: &mut bool,
) {
    ui.text("请求快照（只读，不清理任何文件）");
    let busy = matches!(state, RequestSnapshotsState::Loading);
    if ui
        .button("刷新请求快照")
        .aria_label("刷新请求快照")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    match state {
        RequestSnapshotsState::Idle => {
            ui.text("尚未读取请求快照。");
        }
        RequestSnapshotsState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取请求快照…");
            });
        }
        RequestSnapshotsState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取请求快照失败");
        }
        RequestSnapshotsState::Loaded(view) => {
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                ui.text(format!(
                    "容量：{} · {}",
                    snapshot_usage_label(&view.usage),
                    snapshot_usage_state_label(&view.usage)
                ));
                ui.text(format!("候选：{} 个", view.candidate_count));
                if view.candidates_truncated {
                    ui.text(format!("仅列出前 {} 个候选", view.candidates.len()));
                }
                if view.reference_scan_incomplete {
                    ui.text("会话引用扫描不完整，全部候选按受保护处理。");
                }
                if view.candidates.is_empty() {
                    ui.text("没有可清理的候选");
                }
                for candidate in &view.candidates {
                    ui.key(format!("snapshot-{}", candidate.id), |ui| {
                        ui.text(format!(
                            "{} · {} · {} 前",
                            short_snapshot_id(&candidate.id),
                            format_storage_bytes(candidate.bytes),
                            format_snapshot_age(candidate.age_seconds)
                        ));
                        ui.text(format!(
                            "引用：{} 个会话 · {} 个回合",
                            candidate.referenced_thread_count, candidate.referenced_turn_count
                        ));
                        if candidate.protected {
                            ui.text("受保护");
                        }
                    });
                }
            });
        }
    }
}

fn render_connection_check(
    ui: &mut Ui<'_>,
    title: &str,
    check: &connection_report::ConnectionCheck,
) {
    ui.key(title.to_owned(), |ui| {
        ui.text(format!(
            "{title} · {}",
            connection_state_label(&check.state)
        ));
        ui.text(check.summary.as_str());
        if let Some(checked_at) = &check.checked_at {
            ui.text(format!("检查于 {checked_at}"));
        }
        if let Some(code) = &check.code {
            ui.text(format!("错误码：{code}"));
        }
        if check.provider.is_some() || check.model.is_some() {
            let parts = [
                check.provider.as_deref(),
                check.model.as_deref().filter(|model| !model.is_empty()),
            ]
            .into_iter()
            .flatten()
            .collect::<Vec<_>>()
            .join(" · ");
            if !parts.is_empty() {
                ui.text(parts);
            }
        }
        if let Some(source) = &check.binary_source {
            ui.text(format!("二进制来源：{source}"));
        }
        if let Some(auth) = &check.auth_state {
            ui.text(format!("本地认证信息：{}", auth_state_label(auth)));
        }
        if let Some(policy) = &check.browser_source_policy {
            ui.text(format!("浏览器来源：{}", browser_source_label(policy)));
        }
        if check.request_rejected == Some(true) {
            ui.text("最近请求被拒");
        }
    });
}

fn render_connection_panel(ui: &mut Ui<'_>, state: &ConnectionReportState, refresh: &mut bool) {
    let busy = matches!(state, ConnectionReportState::Loading);
    if ui
        .button("刷新连接报告")
        .aria_label("刷新连接报告")
        .loading(busy)
        .disabled(busy)
        .clicked()
        && !busy
    {
        *refresh = true;
    }
    ui.text("仅读取当前连接状态，不触发检查、登录或写操作。");
    match state {
        ConnectionReportState::Idle => {
            ui.text("尚未读取连接报告。");
        }
        ConnectionReportState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在读取连接报告…");
            });
        }
        ConnectionReportState::Failed(message) => {
            ui.alert(message.as_str())
                .danger()
                .title("读取连接报告失败");
        }
        ConnectionReportState::Loaded(report) => {
            ui.scroll().w_fill().h_fill().gap(10).children(|ui| {
                render_connection_check(ui, "本机 CLI", &report.cli);
                ui.separator();
                render_connection_check(ui, "模型服务", &report.model);
                ui.separator();
                render_connection_check(ui, "BOSS 直聘账号", &report.platform);
            });
        }
    }
}

fn render_task_check_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    kind: &mut TaskKind,
    id: &mut String,
    state: &TaskCheckState,
) -> bool {
    ui.text("任务核对（只读，不恢复、不重放、不取消任务）");
    if selected_thread.is_none() {
        ui.text("选择一个会话后核对任务");
        return false;
    }
    ui.row().gap(8).children(|ui| {
        for (value, label) in [
            (TaskKind::Turn, "回合"),
            (TaskKind::Queue, "队列项"),
            (TaskKind::Compaction, "摘要任务"),
        ] {
            let button = ui.button(label);
            let button = if *kind == value {
                button.primary()
            } else {
                button
            };
            if button.clicked() && *kind != value {
                *kind = value;
            }
        }
    });
    ui.text_input(id).placeholder("任务标识");
    let valid = valid_task_id(id);
    if !id.is_empty() && !valid {
        ui.text("标识需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。");
    }
    let busy = matches!(state, TaskCheckState::Loading);
    let mut submit = false;
    if ui
        .button("核对任务")
        .loading(busy)
        .disabled(busy || !valid)
        .clicked()
        && !busy
        && valid
    {
        submit = true;
    }
    match state {
        TaskCheckState::Idle => {}
        TaskCheckState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在核对持久记录…");
            });
        }
        TaskCheckState::Failed(message) => {
            ui.alert(message.as_str()).danger().title("任务核对失败");
        }
        TaskCheckState::Loaded(task) => {
            ui.text(format!(
                "持久状态：{} · 归属：{}",
                task_check_status_label(&task.status, task.locator.kind),
                task_check_ownership_label(task.ownership)
            ));
            ui.text(format!(
                "执行 owner：{} · 恢复策略：{}",
                if task.runtime_owned {
                    "当前进程持有"
                } else {
                    "当前进程未持有"
                },
                task_check_recovery_label(task.recovery_policy)
            ));
            if let Some(phase) = &task.phase {
                let reason = match &phase.recovery_reason {
                    Some(reason) => format!(" · 恢复原因 {}", task_check_display(reason)),
                    None => String::new(),
                };
                let restarts = if phase.restart_limit == 0 {
                    "不自动重启".to_owned()
                } else {
                    format!("自动重启上限 {} 次", phase.restart_limit)
                };
                ui.text(format!(
                    "任务阶段：{} · {} · 第 {} 次尝试 · {}{}",
                    task_check_phase_label(phase.name),
                    task_check_phase_status_label(phase.status),
                    phase.attempt,
                    restarts,
                    reason
                ));
            }
            if task.relations.is_empty() {
                ui.text("已验证关联：无");
            } else {
                for relation in task.relations.iter().take(8) {
                    let target = match &relation.task {
                        Some(target) => format!(
                            " · {}/{}",
                            target.kind.as_str(),
                            task_check_display(&target.id)
                        ),
                        None => String::new(),
                    };
                    ui.text(format!(
                        "关联：{} · {}{}",
                        task_check_relation_label(relation.relation),
                        task_check_ownership_label(relation.ownership),
                        target
                    ));
                }
                if task.relations.len() > 8 {
                    ui.text(format!(
                        "其余 {} 项关联未展开；核对不改变任务状态。",
                        task.relations.len() - 8
                    ));
                }
            }
            if task.relations_truncated {
                ui.text("关联已由内核按上限截断，清单不完整。");
            }
            if let Some(count) = task.terminal_compactions {
                ui.text(format!(
                    "历史窗口：最近 {count} 个摘要终态；检查点关联持久化。"
                ));
            }
        }
    }
    submit
}

fn render_export_panel(
    ui: &mut Ui<'_>,
    selected_thread: Option<&str>,
    supported: bool,
    state: &mut ExportState,
    view: &mut ExportView,
    format: &mut ExportFormat,
    include_tools: &mut bool,
    confirmed: &mut bool,
    submit: &mut bool,
) {
    if !supported {
        ui.text("当前内核不支持会话导出预览");
        return;
    }
    if selected_thread.is_none() {
        ui.text("选择一个会话后生成导出预览");
        return;
    }
    let mut options_changed = false;
    ui.row().gap(8).children(|ui| {
        for (value, label) in [
            (ExportView::Log, "全部记录"),
            (ExportView::Branch, "当前分支"),
        ] {
            let button = ui.button(label);
            let button = if *view == value {
                button.primary()
            } else {
                button
            };
            if button.clicked() && *view != value {
                *view = value;
                options_changed = true;
            }
        }
    });
    ui.row().gap(8).children(|ui| {
        for (value, label) in [
            (ExportFormat::Markdown, "Markdown"),
            (ExportFormat::Json, "JSON"),
            (ExportFormat::Html, "HTML"),
        ] {
            let button = ui.button(label);
            let button = if *format == value {
                button.primary()
            } else {
                button
            };
            if button.clicked() && *format != value {
                *format = value;
                options_changed = true;
            }
        }
    });
    if ui.toggle(include_tools, "包含工具结果明文").changed() {
        options_changed = true;
        if !*include_tools {
            *confirmed = false;
        }
    }
    if *include_tools {
        ui.text("工具结果可能包含平台返回的明文信息，仅在确认需要时包含。");
        if ui.toggle(confirmed, "我确认包含工具结果明文").changed() {
            options_changed = true;
        }
    }
    if options_changed {
        *state = ExportState::Idle;
    }
    let request = ExportRequest {
        view: *view,
        format: *format,
        include_tool_results: *include_tools,
    };
    let busy = matches!(state, ExportState::Loading);
    let can_submit = export_can_submit(*confirmed, request, busy);
    if ui
        .button("生成预览")
        .loading(busy)
        .disabled(!can_submit)
        .clicked()
        && can_submit
    {
        *submit = true;
    }
    if request.include_tool_results && !*confirmed {
        ui.text("包含工具结果明文前必须勾选确认。");
    }
    match state {
        ExportState::Idle => {
            ui.text("尚未生成导出预览");
        }
        ExportState::Loading => {
            ui.row().gap(8).children(|ui| {
                ui.spinner();
                ui.text("正在生成导出预览…");
            });
        }
        ExportState::Failed(message) => {
            ui.alert(message).danger().title("生成导出预览失败");
        }
        ExportState::Loaded { preview, error } => {
            if let Some(message) = error {
                ui.alert(message).danger().title("刷新导出预览失败");
            }
            ui.row().gap(8).children(|ui| {
                ui.badge(preview.format.wire());
                ui.badge(preview.view.wire());
                if preview.tool_results_included {
                    ui.badge("含工具结果").warning();
                } else {
                    ui.badge("不含工具结果");
                }
                if preview.truncated {
                    ui.badge("已截断").warning();
                }
            });
            ui.text(format!(
                "回合 {}/{} · {} 字节 / 上限 {} 字节",
                preview.exported_turn_count, preview.turn_count, preview.bytes, preview.max_bytes
            ));
            ui.text(format!(
                "脱敏：密钥 {} · 环境 {} · 路径 {} · 个人信息 {}",
                preview.redactions.secrets,
                preview.redactions.environment,
                preview.redactions.paths,
                preview.redactions.personal_info
            ));
            ui.text(format!("建议文件名：{}", preview.suggested_file_name));
            ui.text("预览为只读，不会写入文件。");
            ui.scroll().w_fill().max_h(360).children(|ui| {
                ui.text(&preview.content).selectable();
            });
        }
    }
}
